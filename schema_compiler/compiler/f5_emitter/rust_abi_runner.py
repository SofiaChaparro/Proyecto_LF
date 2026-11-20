"""Compilación y carga del backend Rust mediante rustc + ctypes.

El fuente Rust se compila una vez por autómata (cache por hash) como
``cdylib``. Los errores reales de ``rustc`` se propagan con stderr. Si el
compilador no está instalado, se lanza ``RustCompilationError`` con una
instrucción de instalación; el llamador decide marcar el backend como
``unsupported``.
"""

from __future__ import annotations

import ctypes
import hashlib
import os
import shutil
import subprocess
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

from compiler.f4_dpda.dpda_lowering import LoweredDPDA
from compiler.f5_emitter.rust_emitter import emit_rust_source

_CACHE_DIR = Path(os.environ.get("DPDA_RUST_CACHE_DIR", "/tmp/opencode/dpda_rust_cache"))
_RUSTC = os.environ.get("RUSTC", "")
_ABI_VERSION = 1


def _find_rustc() -> Optional[str]:
    if _RUSTC:
        return _RUSTC if Path(_RUSTC).exists() or shutil.which(_RUSTC) else None
    found = shutil.which("rustc")
    if found:
        return found
    fallback = Path.home() / ".cargo" / "bin" / "rustc"
    if fallback.exists():
        return str(fallback)
    return None


class RustCompilationError(RuntimeError):
    def __init__(self, message: str, *, source_path: Optional[Path], stderr: str):
        super().__init__(message)
        self.source_path = source_path
        self.stderr = stderr


class _RustResult(ctypes.Structure):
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


_STAGE_NAMES = {0: "lexical", 1: "syntax", 2: "dpda", 3: "resource"}


@dataclass(frozen=True)
class RustValidationResult:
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
            "backend": "rust",
            "metrics": {
                "elapsed_ns": self.elapsed_ns,
                "bytes": self.bytes,
                "ns_per_byte": self.ns_per_byte,
                "mb_per_s": self.mb_per_s,
                "tokens": self.tokens_evaluated,
                "transitions": self.transitions,
                "max_stack": self.max_stack,
                "states_visited": self.states_visited,
                "allocations": None,
                "peak_memory_bytes": None,
            },
            "artifacts": {"source": self.source_path, "shared_object": self.so_path},
        }


def rustc_version() -> str:
    rustc = _find_rustc()
    if not rustc:
        return "no instalado"
    try:
        proc = subprocess.run(
            [rustc, "--version"], capture_output=True, text=True, timeout=10, check=False
        )
        return (proc.stdout or proc.stderr).strip() or rustc
    except (OSError, subprocess.SubprocessError):
        return rustc


def _ensure_cache_dir() -> None:
    _CACHE_DIR.mkdir(parents=True, exist_ok=True, mode=0o700)


def _compile_source(source: str) -> tuple[Path, Path, str]:
    rustc = _find_rustc()
    if not rustc:
        raise RustCompilationError(
            "rustc no está instalado. Instala con 'rustup' o 'apt install rustc cargo' "
            "y vuelve a ejecutar; el backend Rust queda marcado como no disponible.",
            source_path=None,
            stderr="",
        )
    _ensure_cache_dir()
    version = rustc_version()
    digest = hashlib.sha256(
        (source + "\n/*RUSTC*/" + version + f"\n/*ABI*/{_ABI_VERSION}").encode("utf-8")
    ).hexdigest()[:24]
    src_path = _CACHE_DIR / f"dpda_{digest}.rs"
    so_path = _CACHE_DIR / f"dpda_{digest}.so"
    if not so_path.exists():
        src_path.write_text(source, encoding="utf-8")
        tmp_so = _CACHE_DIR / f".{so_path.name}.{os.getpid()}.tmp"
        cmd = [
            rustc,
            "--edition",
            "2021",
            "--crate-type",
            "cdylib",
            "-O",
            "-A",
            "warnings",
            "-o",
            str(tmp_so),
            str(src_path),
        ]
        try:
            proc = subprocess.run(cmd, capture_output=True, text=True, timeout=180, check=False)
        except subprocess.TimeoutExpired as exc:
            raise RustCompilationError(
                f"La compilación Rust excedió 180 s: {' '.join(cmd)}",
                source_path=src_path,
                stderr=str(exc),
            ) from exc
        if proc.returncode != 0 or not tmp_so.exists():
            stderr = (proc.stderr or "") + (proc.stdout or "")
            raise RustCompilationError(
                f"rustc rechazó el fuente generado (exit={proc.returncode}): {stderr[-6000:]}",
                source_path=src_path,
                stderr=stderr,
            )
        os.replace(tmp_so, so_path)
    return src_path, so_path, version


class RustValidationHandle:
    def __init__(self, source: str) -> None:
        self.source = source
        self.source_path, self.so_path, self.compiler = _compile_source(source)
        self._lib = ctypes.CDLL(str(self.so_path))
        self._lib.dpda_abi_version.argtypes = []
        self._lib.dpda_abi_version.restype = ctypes.c_uint32
        abi = int(self._lib.dpda_abi_version())
        if abi != _ABI_VERSION:
            raise RustCompilationError(
                f"ABI Rust inesperada: {abi} != {_ABI_VERSION}",
                source_path=self.source_path,
                stderr="",
            )
        self._lib.dpda_validate.argtypes = [
            ctypes.POINTER(ctypes.c_uint8),
            ctypes.c_size_t,
            ctypes.c_uint32,
            ctypes.c_uint64,
            ctypes.c_uint64,
            ctypes.c_uint64,
            ctypes.POINTER(_RustResult),
        ]
        self._lib.dpda_validate.restype = ctypes.c_int

    def validate_bytes(
        self,
        data: bytes | bytearray | memoryview | str,
        *,
        max_stack: int = 512,
        max_bytes: int = 64 * 1024 * 1024,
        max_tokens: int = 10_000_000,
        max_micros: int = 30_000_000,
    ) -> RustValidationResult:
        if isinstance(data, str):
            raw = data.encode("utf-8")
        else:
            raw = bytes(data)
        if max_stack <= 0 or max_stack > 512:
            raise ValueError("max_stack debe estar en 1..512 (cota del backend Rust)")
        if len(raw) > max_bytes:
            return RustValidationResult(
                accepted=False,
                tropical_weight=1,
                stage="resource",
                code=7,
                message="Tamaño de payload excedido antes de entrar al backend Rust",
                bytes=len(raw),
                source_path=str(self.source_path),
                so_path=str(self.so_path),
            )
        buf = (ctypes.c_uint8 * len(raw)).from_buffer_copy(raw) if raw else (ctypes.c_uint8 * 1)()
        out = _RustResult()
        start = time.perf_counter_ns()
        rc = int(
            self._lib.dpda_validate(
                buf,
                len(raw),
                max_stack,
                max_bytes,
                max_tokens,
                max_micros,
                ctypes.byref(out),
            )
        )
        elapsed = time.perf_counter_ns() - start
        ns_per_byte = (elapsed / len(raw)) if raw else None
        mb_per_s = (
            (len(raw) / 1_000_000.0) / (elapsed / 1_000_000_000.0)
            if elapsed > 0 and raw
            else None
        )
        return RustValidationResult(
            accepted=bool(out.accepted),
            tropical_weight=int(out.weight),
            stage=_STAGE_NAMES.get(int(out.stage), "dpda"),
            code=int(out.code) if int(out.code) != 0 else rc,
            message=out.message.decode("utf-8", "replace"),
            fila=int(out.error_line) if int(out.error_line) > 0 else None,
            col=int(out.error_col) if int(out.error_col) > 0 else None,
            byte_offset=int(out.error_offset),
            pointer=out.pointer.decode("utf-8", "replace"),
            token=out.token.decode("utf-8", "replace"),
            tokens_evaluated=int(out.token_count),
            transitions=int(out.transition_count),
            max_stack=int(out.max_stack),
            states_visited=int(out.states_visited),
            elapsed_ns=elapsed,
            bytes=len(raw),
            ns_per_byte=ns_per_byte,
            mb_per_s=mb_per_s,
            source_path=str(self.source_path),
            so_path=str(self.so_path),
        )


def compile_rust_source(source: str) -> RustValidationHandle:
    return RustValidationHandle(source)


def compile_lowered_dpda_to_rust(ldpda: LoweredDPDA) -> RustValidationHandle:
    return RustValidationHandle(emit_rust_source(ldpda))


__all__ = [
    "RustCompilationError",
    "RustValidationHandle",
    "RustValidationResult",
    "compile_lowered_dpda_to_rust",
    "compile_rust_source",
    "rustc_version",
]
