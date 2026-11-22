"""Compilación y carga del backend C99 mediante ctypes.

La compilación ocurre una vez por autómata (cache por hash del fuente) y los
errores reales de GCC/Clang se propagan con stderr. La validación se ejecuta
en streaming por bloques; el contexto nativo no asigna memoria dinámica.
"""

from __future__ import annotations

import ctypes
import hashlib
import os
import shutil
import subprocess
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Optional

from compiler.f4_dpda.dpda_lowering import LoweredDPDA
from compiler.f5_emitter.c_emitter import emit_c_source

_CACHE_DIR = Path(os.environ.get("DPDA_C_CACHE_DIR", "/tmp/opencode/dpda_c_cache"))
_CC = os.environ.get("CC", "gcc")
_COMPILE_FLAGS = ["-std=c99", "-O2", "-fPIC", "-shared", "-D_POSIX_C_SOURCE=200809L"]
_ABI_VERSION = 1
_DLL_DIR_HANDLE = None


def _registrar_directorio_dll_windows() -> None:
    """En Windows, Python no busca las DLL dependientes en PATH (3.8+).

    El .so generado por MinGW/MSYS2 depende de DLL del propio toolchain (p. ej.
    libwinpthread-1.dll), así que se registra la carpeta del compilador antes de
    cargarlo. En Linux/macOS no hace nada.
    """
    global _DLL_DIR_HANDLE
    if os.name != "nt" or _DLL_DIR_HANDLE is not None:
        return
    cc_path = shutil.which(_CC)
    if cc_path:
        _DLL_DIR_HANDLE = os.add_dll_directory(str(Path(cc_path).resolve().parent))


class CCompilationError(RuntimeError):
    """Error real de compilación nativa (incluye stderr del compilador)."""

    def __init__(self, message: str, *, source_path: Path, stderr: str):
        super().__init__(message)
        self.source_path = source_path
        self.stderr = stderr


class _CResult(ctypes.Structure):
    _fields_ = [
        ("accepted", ctypes.c_int32),
        ("code", ctypes.c_int32),
        ("stage", ctypes.c_int32),
        ("weight", ctypes.c_int32),
        ("bytes_consumed", ctypes.c_uint64),
        ("token_count", ctypes.c_uint64),
        ("transition_count", ctypes.c_uint64),
        ("max_stack", ctypes.c_uint64),
        ("states_visited", ctypes.c_uint64),
        ("error_offset", ctypes.c_uint64),
        ("error_line", ctypes.c_uint32),
        ("error_col", ctypes.c_uint32),
        ("message", ctypes.c_char * 512),
        ("pointer", ctypes.c_char * 256),
        ("token", ctypes.c_char * 64),
    ]


_STAGE_NAMES = {
    0: "lexical",
    1: "syntax",
    2: "dpda",
    3: "resource",
}


@dataclass(frozen=True)
class CValidationResult:
    accepted: bool
    tropical_weight: int
    stage: str
    code: int
    message: str
    fila: Optional[int] = None
    col: Optional[int] = None
    byte_offset: int = 0
    pointer: str = ""
    token: str = ""
    tokens_evaluated: int = 0
    transitions: int = 0
    max_stack: int = 0
    states_visited: int = 0
    elapsed_ns: int = 0
    bytes: int = 0
    ns_per_byte: Optional[float] = None
    mb_per_s: Optional[float] = None
    source_path: str = ""
    so_path: str = ""

    def to_dict(self) -> dict:
        return {
            "accepted": self.accepted,
            "tropical_weight": self.tropical_weight,
            "stage": self.stage,
            "code": self.code,
            "message": self.message,
            "fila": self.fila,
            "col": self.col,
            "byte_offset": self.byte_offset,
            "json_pointer": self.pointer,
            "token": self.token,
            "tokens_evaluated": self.tokens_evaluated,
            "transitions": self.transitions,
            "max_stack": self.max_stack,
            "states_visited": self.states_visited,
            "backend": "c",
            "metrics": {
                "elapsed_ns": self.elapsed_ns,
                "bytes": self.bytes,
                "ns_per_byte": self.ns_per_byte,
                "mb_per_s": self.mb_per_s,
                "tokens": self.tokens_evaluated,
                "transitions": self.transitions,
                "max_stack": self.max_stack,
                "states_visited": self.states_visited,
                "allocations": 0,
                "peak_memory_bytes": None,
            },
            "artifacts": {"source": self.source_path, "shared_object": self.so_path},
        }


def _cc_version() -> str:
    try:
        proc = subprocess.run(
            [_CC, "--version"],
            capture_output=True,
            text=True,
            timeout=10,
            check=False,
        )
        return (proc.stdout or proc.stderr).splitlines()[0] if (proc.stdout or proc.stderr) else _CC
    except (OSError, subprocess.SubprocessError):
        return _CC


_CC_VERSION = _cc_version()


def _ensure_cache_dir() -> None:
    _CACHE_DIR.mkdir(parents=True, exist_ok=True, mode=0o700)


def _check_zero_heap(source: str) -> None:
    forbidden = ("malloc(", "calloc(", "realloc(", "free(")
    found = [name for name in forbidden if name in source]
    if found:
        raise ValueError(
            "verify_zero_heap=True pero el fuente contiene asignación dinámica: "
            + ", ".join(found)
        )


def _compile_source(source: str, *, verify_zero_heap: bool) -> tuple[Path, Path, str]:
    _ensure_cache_dir()
    if verify_zero_heap:
        _check_zero_heap(source)
    key_material = (
        source
        + "\n/*CC*/"
        + _CC_VERSION
        + "\n/*FLAGS*/"
        + " ".join(_COMPILE_FLAGS)
        + f"\n/*ABI*/{_ABI_VERSION}"
    )
    digest = hashlib.sha256(key_material.encode("utf-8")).hexdigest()[:24]
    src_path = _CACHE_DIR / f"dpda_{digest}.c"
    so_path = _CACHE_DIR / f"dpda_{digest}.so"
    if not so_path.exists():
        src_path.write_text(source, encoding="utf-8")
        tmp_so = _CACHE_DIR / f".{so_path.name}.{os.getpid()}.tmp"
        cmd = [_CC, *_COMPILE_FLAGS, "-o", str(tmp_so), str(src_path), "-lm"]
        try:
            proc = subprocess.run(
                cmd,
                capture_output=True,
                text=True,
                timeout=120,
                check=False,
            )
        except subprocess.TimeoutExpired as exc:
            raise CCompilationError(
                f"La compilación C excedió 120 s: {' '.join(cmd)}",
                source_path=src_path,
                stderr=str(exc),
            ) from exc
        if proc.returncode != 0 or not tmp_so.exists():
            stderr = (proc.stderr or "") + (proc.stdout or "")
            raise CCompilationError(
                f"GCC/Clang rechazó el fuente generado (exit={proc.returncode}): {stderr[-4000:]}",
                source_path=src_path,
                stderr=stderr,
            )
        os.replace(tmp_so, so_path)
    return src_path, so_path, _CC_VERSION


def compile_c_source(
    source: str,
    *,
    verify_zero_heap: bool = True,
) -> tuple[Path, Path]:
    """Compila un fuente C y devuelve (ruta .c, ruta .so) desde la cache."""
    src, so, _ = _compile_source(source, verify_zero_heap=verify_zero_heap)
    return src, so


class CValidationHandle:
    """Handle cargado por ctypes para un autómata compilado."""

    def __init__(
        self,
        source: str,
        *,
        dispatch_mode: str,
        verify_zero_heap: bool,
    ) -> None:
        self.source = source
        self.dispatch_mode = dispatch_mode
        self.source_path, self.so_path, self.compiler = _compile_source(
            source, verify_zero_heap=verify_zero_heap
        )
        self._lock = threading.Lock()
        _registrar_directorio_dll_windows()
        self._lib = ctypes.CDLL(str(self.so_path))
        self._lib.dpda_abi_version.argtypes = []
        self._lib.dpda_abi_version.restype = ctypes.c_uint32
        abi = int(self._lib.dpda_abi_version())
        if abi != _ABI_VERSION:
            raise CCompilationError(
                f"ABI C inesperada: {abi} != {_ABI_VERSION}",
                source_path=self.source_path,
                stderr="",
            )
        self._lib.dpda_create.argtypes = [
            ctypes.c_uint32,
            ctypes.c_uint64,
            ctypes.c_uint64,
            ctypes.c_uint64,
        ]
        self._lib.dpda_create.restype = ctypes.c_void_p
        self._lib.dpda_feed.argtypes = [
            ctypes.c_void_p,
            ctypes.POINTER(ctypes.c_uint8),
            ctypes.c_uint32,
        ]
        self._lib.dpda_feed.restype = ctypes.c_int
        self._lib.dpda_finish.argtypes = [ctypes.c_void_p]
        self._lib.dpda_finish.restype = ctypes.c_int
        self._lib.dpda_get_result.argtypes = [ctypes.c_void_p, ctypes.POINTER(_CResult)]
        self._lib.dpda_get_result.restype = None
        self._lib.dpda_destroy.argtypes = [ctypes.c_void_p]
        self._lib.dpda_destroy.restype = None

    def validate_bytes(
        self,
        data: bytes | bytearray | memoryview | str,
        *,
        chunk_size: int = 8192,
        max_stack: int = 512,
        max_bytes: int = 64 * 1024 * 1024,
        max_tokens: int = 10_000_000,
        max_micros: int = 30_000_000,
        on_progress: Optional[Callable[[int, int], None]] = None,
    ) -> CValidationResult:
        if isinstance(data, str):
            raw = data.encode("utf-8")
        else:
            raw = bytes(data)
        if chunk_size <= 0:
            raise ValueError("chunk_size debe ser > 0")
        if max_stack <= 0 or max_stack > 512:
            raise ValueError("max_stack debe estar en 1..512 (cota del backend C)")
        if len(raw) > max_bytes:
            return CValidationResult(
                accepted=False,
                tropical_weight=1,
                stage="resource",
                code=7,
                message="Tamaño de payload excedido antes de entrar al backend C",
                bytes=len(raw),
                source_path=str(self.source_path),
                so_path=str(self.so_path),
            )
        with self._lock:
            ctx = self._lib.dpda_create(
                ctypes.c_uint32(max_stack),
                ctypes.c_uint64(max_bytes),
                ctypes.c_uint64(max_tokens),
                ctypes.c_uint64(max_micros),
            )
            if not ctx:
                raise RuntimeError("dpda_create devolvió NULL")
            start = time.perf_counter_ns()
            for offset in range(0, len(raw), chunk_size):
                block = raw[offset : offset + chunk_size]
                buf = (ctypes.c_uint8 * len(block)).from_buffer_copy(block)
                rc = int(self._lib.dpda_feed(ctx, buf, len(block)))
                if on_progress is not None:
                    on_progress(min(offset + len(block), len(raw)), len(raw))
                if rc != 0:
                    break
            self._lib.dpda_finish(ctx)
            elapsed = time.perf_counter_ns() - start
            result = _CResult()
            self._lib.dpda_get_result(ctx, ctypes.byref(result))
            self._lib.dpda_destroy(ctx)
        stage = _STAGE_NAMES.get(int(result.stage), "dpda")
        ns_per_byte = (elapsed / len(raw)) if raw else None
        mb_per_s = (
            (len(raw) / 1_000_000.0) / (elapsed / 1_000_000_000.0)
            if elapsed > 0 and raw
            else None
        )
        return CValidationResult(
            accepted=bool(result.accepted),
            tropical_weight=int(result.weight),
            stage=stage,
            code=int(result.code),
            message=result.message.decode("utf-8", "replace"),
            fila=int(result.error_line) if int(result.error_line) > 0 else None,
            col=int(result.error_col) if int(result.error_col) > 0 else None,
            byte_offset=int(result.error_offset),
            pointer=result.pointer.decode("utf-8", "replace"),
            token=result.token.decode("utf-8", "replace"),
            tokens_evaluated=int(result.token_count),
            transitions=int(result.transition_count),
            max_stack=int(result.max_stack),
            states_visited=int(result.states_visited),
            elapsed_ns=elapsed,
            bytes=len(raw),
            ns_per_byte=ns_per_byte,
            mb_per_s=mb_per_s,
            source_path=str(self.source_path),
            so_path=str(self.so_path),
        )


def compile_lowered_dpda_to_c(
    ldpda: LoweredDPDA,
    *,
    dispatch_mode: str = "table",
    verify_zero_heap: bool = True,
) -> CValidationHandle:
    """Genera, compila y carga el validador C para una IR plana."""
    source = emit_c_source(ldpda, dispatch_mode=dispatch_mode)
    return CValidationHandle(
        source,
        dispatch_mode=dispatch_mode,
        verify_zero_heap=verify_zero_heap,
    )


__all__ = [
    "CCompilationError",
    "CValidationHandle",
    "CValidationResult",
    "compile_c_source",
    "compile_lowered_dpda_to_c",
]
