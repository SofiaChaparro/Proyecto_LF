"""Servicio de compilación y ejecución para el modo XSD (fases 4 a 6).

Expone ``CompiledXsdSchema``, con la misma interfaz que ``CompiledSchema`` (JSON): así los
endpoints de compilación, validación, comparación y pruebas funcionan igual para los dos modos.
"""

from __future__ import annotations

import threading
import time
from dataclasses import dataclass, field
from functools import lru_cache
from typing import Any, Optional

from compiler.f4_dpda.automaton_report_xsd import build_automaton_phase_xsd, evaluate_payload_with_xsd
from compiler.f1_lexical.lexer_xsd import analyze_lexical_phase_xsd
from compiler.f2_syntactic.syntatic_report_xsd import analyze_syntactic_phase_xsd
from compiler.f3_semantic.semantic_report_xsd import analyze_semantic_phase_xsd
from compiler.f4_dpda.dpda_lowering_xsd import LoweredXsd, lower_xsd_dpda
from compiler.f4_dpda.dpda_model import DPDACompilationError
from compiler.f4_dpda.regex_afd import RegexCompilationError
from compiler.f5_emitter.c_abi_runner import CCompilationError, CValidationHandle
from compiler.f5_emitter.c_emitter_xsd import emit_c_source_xsd
from compiler.f6_runtime.streaming_validator_xsd import XsdStreamingValidator


@dataclass
class CompiledXsdSchema:
    schema_text: str
    ir: Any
    dpda: Any
    lowered: LoweredXsd
    report: dict[str, Any]
    compile_elapsed_ns: int
    kind: str = "xsd"
    schema_dict: Optional[dict[str, Any]] = None
    _c_handle: Optional[CValidationHandle] = field(default=None, repr=False)
    _c_lock: threading.Lock = field(default_factory=threading.Lock, repr=False)
    _rust_handle: Any = field(default=None, repr=False)
    _rust_lock: threading.Lock = field(default_factory=threading.Lock, repr=False)

    @property
    def ldpda(self) -> LoweredXsd:
        """Misma propiedad que ``CompiledSchema.ldpda`` (estados, transiciones, DFA, tamaño)."""
        return self.lowered

    @property
    def table_bytes(self) -> int:
        return self.lowered.static_table_bytes()

    def c_handle(self) -> CValidationHandle:
        with self._c_lock:
            if self._c_handle is None:
                self._c_handle = CValidationHandle(
                    emit_c_source_xsd(self.lowered), dispatch_mode="table", verify_zero_heap=True
                )
            return self._c_handle

    def c_source(self) -> str:
        return emit_c_source_xsd(self.lowered)

    def rust_source(self) -> str:
        from compiler.f5_emitter.rust_emitter_xsd import emit_rust_source_xsd

        return emit_rust_source_xsd(self.lowered)

    def rust_handle(self):
        from compiler.f5_emitter.rust_abi_runner import RustValidationHandle

        with self._rust_lock:
            if self._rust_handle is None:
                self._rust_handle = RustValidationHandle(self.rust_source())
            return self._rust_handle


@lru_cache(maxsize=64)
def compile_xsd_schema_text(schema_text: str) -> CompiledXsdSchema:
    from api.services.compiler import SchemaCompilationError

    start = time.perf_counter_ns()
    lex = analyze_lexical_phase_xsd(schema_text, preview_limit=20)
    if not lex.get("valid"):
        first = (lex.get("errors") or [{}])[0]
        raise SchemaCompilationError(
            "lexical",
            f"Esquema con error léxico en {first.get('fila')}:{first.get('col')}: {first.get('mensaje')}",
            detail=first,
        )
    syn = analyze_syntactic_phase_xsd(lex["_parser_tokens"])
    if not syn.get("valid"):
        err = syn.get("error") or {}
        raise SchemaCompilationError(
            "syntactic",
            f"Esquema con error sintáctico: {err.get('message', 'estructura inválida')}",
            detail=err,
        )
    sem = analyze_semantic_phase_xsd(syn["_ast_root"])
    if not sem.get("valid"):
        err = sem.get("error") or {}
        raise SchemaCompilationError(
            "semantic",
            f"Esquema con error semántico: {err.get('message', 'esquema inválido')}",
            detail=err,
        )
    try:
        dpda, report = build_automaton_phase_xsd(sem["_root_ir"])
        lowered = lower_xsd_dpda(dpda)
    except (DPDACompilationError, RegexCompilationError) as exc:
        raise SchemaCompilationError("automaton", f"No se pudo construir el DPDA: {exc}") from exc
    return CompiledXsdSchema(
        schema_text=schema_text,
        ir=sem["_root_ir"],
        dpda=dpda,
        lowered=lowered,
        report=report,
        compile_elapsed_ns=time.perf_counter_ns() - start,
    )


def compile_summary_xsd(compiled: CompiledXsdSchema) -> dict[str, Any]:
    return {
        "schema_slug": None,
        "format": "xsd",
        "states": compiled.lowered.num_states,
        "transitions": len(compiled.lowered.transitions),
        "predicates": len(compiled.lowered.predicates),
        "compiled_dfas": len(compiled.lowered.dfas),
        "static_table_bytes": compiled.table_bytes,
        "compile_elapsed_ns": compiled.compile_elapsed_ns,
        "cached": True,
        "dpda_summary": compiled.dpda.summary(),
        "automaton": compiled.report,
    }


def validate_python_xsd(compiled: CompiledXsdSchema, payload_text: str) -> dict[str, Any]:
    """Validación por lotes con el simulador de referencia (lexer completo + DPDA)."""
    start = time.perf_counter_ns()
    res = evaluate_payload_with_xsd(compiled.dpda, payload_text)
    elapsed = time.perf_counter_ns() - start
    raw_len = len(payload_text.encode("utf-8"))
    res.update(
        {
            "code": 0 if res["accepted"] else (1 if res["stage"] == "lexical" else 5),
            "backend": "python-batch",
            "metrics": {
                "elapsed_ns": elapsed,
                "bytes": raw_len,
                "ns_per_byte": (elapsed / raw_len) if raw_len else None,
                "mb_per_s": (
                    (raw_len / 1_000_000.0) / (elapsed / 1_000_000_000.0) if elapsed > 0 and raw_len else None
                ),
                "tokens": res.get("tokens_evaluated"),
                "allocations": None,
                "peak_memory_bytes": None,
            },
        }
    )
    return res


def validate_native_xsd(
    compiled: CompiledXsdSchema,
    payload_text: str | bytes,
    *,
    backend: str = "c",
    chunk_size: int = 8192,
    max_stack: int = 512,
    max_bytes: int = 64 * 1024 * 1024,
    max_tokens: int = 10_000_000,
    max_micros: int = 30_000_000,
) -> dict[str, Any]:
    from compiler.f5_emitter.rust_abi_runner import RustCompilationError

    if backend in ("c", "all"):
        try:
            result = compiled.c_handle().validate_bytes(
                payload_text,
                chunk_size=chunk_size,
                max_stack=max_stack,
                max_bytes=max_bytes,
                max_tokens=max_tokens,
                max_micros=max_micros,
            )
            data = result.to_dict()
            data["backend"] = "c"
            return data
        except CCompilationError as exc:
            return {
                "accepted": False,
                "tropical_weight": 1,
                "stage": "resource",
                "code": "c_compile_error",
                "message": str(exc),
                "backend": "c",
                "compiler_stderr": exc.stderr[-4000:],
                "artifacts": {"source": str(exc.source_path)},
            }
    if backend == "python":
        raw = payload_text.encode("utf-8") if isinstance(payload_text, str) else bytes(payload_text)
        data = XsdStreamingValidator(compiled.dpda, max_stack=max_stack).validate_text(raw, chunk_size=chunk_size).to_dict()
        data["backend"] = "python-stream"
        return data
    if backend == "rust":
        try:
            result = compiled.rust_handle().validate_bytes(
                payload_text,
                max_stack=max_stack,
                max_bytes=max_bytes,
                max_tokens=max_tokens,
                max_micros=max_micros,
            )
            data = result.to_dict()
            data["backend"] = "rust"
            return data
        except RustCompilationError as exc:
            return {
                "accepted": False,
                "tropical_weight": 1,
                "stage": "resource",
                "code": "rust_unavailable",
                "message": str(exc),
                "backend": "rust",
                "compiler_stderr": exc.stderr[-4000:],
                "artifacts": {"source": str(exc.source_path) if exc.source_path else None},
            }
    raise ValueError(f"Backend desconocido: {backend}")


def validate_stream_xsd(
    compiled: CompiledXsdSchema,
    payload_text: str | bytes,
    *,
    chunk_size: int = 4096,
    max_stack: int = 512,
):
    return XsdStreamingValidator(compiled.dpda, max_stack=max_stack).validate_text(payload_text, chunk_size=chunk_size)


def validate_baseline_xsd(compiled: CompiledXsdSchema, payload_text: str):
    from compiler.f6_runtime.baseline_xsd import validate_with_xmlschema

    return validate_with_xmlschema(compiled.schema_text, payload_text)


def generate_for_schema_xsd(
    compiled: CompiledXsdSchema,
    *,
    count: int = 10,
    seed: int = 42,
    mode: str = "mixed",
    max_depth: int = 6,
):
    from compiler.f6_runtime.payload_generator_xsd import generate_payloads_xsd

    def oracle(text: str) -> bool:
        return bool(evaluate_payload_with_xsd(compiled.dpda, text)["accepted"])

    return generate_payloads_xsd(
        compiled.ir, compiled.dpda, count=count, seed=seed, mode=mode, max_depth=max_depth, oracle=oracle
    )


__all__ = [
    "CompiledXsdSchema",
    "compile_summary_xsd",
    "compile_xsd_schema_text",
    "generate_for_schema_xsd",
    "validate_baseline_xsd",
    "validate_native_xsd",
    "validate_python_xsd",
    "validate_stream_xsd",
]
