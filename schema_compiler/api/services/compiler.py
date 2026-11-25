"""Servicio central de compilación y ejecución de las fases 4-6."""

from __future__ import annotations

import json
import threading
import time
from dataclasses import dataclass, field
from functools import lru_cache
from typing import Any, Optional

from compiler.f4_dpda.automaton_report import build_automaton_phase
from compiler.f4_dpda.dpda_lowering import LoweredDPDA, lower_dpda
from compiler.f4_dpda.dpda_optimizer import minimize_dpda
from compiler.f4_dpda.dpda_simulator import simulate_dpda
from compiler.f1_lexical.lexer import analyze_lexical_phase
from compiler.f1_lexical.json_validation import find_duplicate_key
from compiler.f3_semantic.semantic_report import analyze_semantic_phase
from compiler.f2_syntactic.syntatic_report import analyze_syntactic_phase
from compiler.f5_emitter.c_abi_runner import (
    CCompilationError,
    CValidationHandle,
    compile_lowered_dpda_to_c,
)
from compiler.f5_emitter.c_emitter import emit_c_source
from compiler.f5_emitter.rust_abi_runner import RustCompilationError, compile_lowered_dpda_to_rust
from compiler.f6_runtime.baseline import BaselineResult, validate_with_jsonschema
from compiler.f6_runtime.payload_generator import GeneratedPayload, generate_payloads
from compiler.f6_runtime.streaming_validator import StreamingValidationResult, StreamingValidator


class SchemaCompilationError(ValueError):
    def __init__(self, phase: str, message: str, *, detail: Optional[dict[str, Any]] = None):
        super().__init__(message)
        self.phase = phase
        self.detail = detail or {}


@dataclass
class CompiledSchema:
    schema_text: str
    schema_dict: dict[str, Any]
    dpda: Any
    ldpda: LoweredDPDA
    report: dict[str, Any]
    compile_elapsed_ns: int
    _c_handle: Optional[CValidationHandle] = field(default=None, repr=False)
    _c_lock: threading.Lock = field(default_factory=threading.Lock, repr=False)
    _rust_handle: Any = field(default=None, repr=False)
    _rust_lock: threading.Lock = field(default_factory=threading.Lock, repr=False)

    @property
    def table_bytes(self) -> int:
        return self.ldpda.static_table_bytes()

    def c_handle(self) -> CValidationHandle:
        with self._c_lock:
            if self._c_handle is None:
                self._c_handle = compile_lowered_dpda_to_c(
                    self.ldpda, dispatch_mode="table", verify_zero_heap=True
                )
            return self._c_handle

    def c_source(self) -> str:
        return emit_c_source(self.ldpda, dispatch_mode="table")

    def rust_handle(self):
        with self._rust_lock:
            if self._rust_handle is None:
                self._rust_handle = compile_lowered_dpda_to_rust(self.ldpda)
            return self._rust_handle


def _parse_schema_text(schema_text: str) -> dict[str, Any]:
    try:
        value = json.loads(schema_text)
    except json.JSONDecodeError as exc:
        raise SchemaCompilationError("lexical", f"Esquema JSON malformado: {exc}") from exc
    if not isinstance(value, dict):
        raise SchemaCompilationError("semantic", "La raíz del esquema debe ser un objeto JSON")
    return value


@lru_cache(maxsize=64)
def compile_schema_text(schema_text: str) -> CompiledSchema:
    start = time.perf_counter_ns()
    schema_dict = _parse_schema_text(schema_text)
    lex = analyze_lexical_phase(schema_text, preview_limit=20)
    if not lex.get("valid"):
        first = (lex.get("errors") or [{}])[0]
        raise SchemaCompilationError(
            "lexical",
            f"Esquema con error léxico en {first.get('fila')}:{first.get('col')}: {first.get('mensaje')}",
            detail=first,
        )
    syn = analyze_syntactic_phase(lex["_parser_tokens"])
    if not syn.get("valid"):
        err = syn.get("error") or {}
        raise SchemaCompilationError(
            "syntactic",
            f"Esquema con error sintáctico: {err.get('message', 'estructura inválida')}",
            detail=err,
        )
    sem = analyze_semantic_phase(syn["_ast_root"])
    if not sem.get("valid"):
        err = sem.get("error") or {}
        raise SchemaCompilationError(
            "semantic",
            f"Esquema con error semántico: {err.get('message', 'referencia o ciclo inválido')}",
            detail=err,
        )
    root_ir = sem.get("_root_ir")
    if root_ir is None:
        raise SchemaCompilationError("semantic", "La fase semántica no produjo una IR")
    try:
        dpda, report = build_automaton_phase(root_ir)
        dpda = minimize_dpda(dpda)
        ldpda = lower_dpda(dpda)
    except Exception as exc:
        raise SchemaCompilationError("automaton", f"No se pudo construir el DPDA: {exc}") from exc
    elapsed = time.perf_counter_ns() - start
    return CompiledSchema(
        schema_text=schema_text,
        schema_dict=schema_dict,
        dpda=dpda,
        ldpda=ldpda,
        report=report,
        compile_elapsed_ns=elapsed,
    )


def compile_schema_dict(schema_dict: dict[str, Any]) -> CompiledSchema:
    return compile_schema_text(json.dumps(schema_dict, ensure_ascii=False))


def compile_schema(schema_text: str, mode: str = "json"):
    """Compila un esquema según su formato: ``json`` (JSON Schema) o ``xsd`` (XML Schema)."""
    if mode == "xsd":
        from api.services.compiler_xsd import compile_xsd_schema_text

        return compile_xsd_schema_text(schema_text)
    return compile_schema_text(schema_text)


def _is_xsd(compiled: Any) -> bool:
    return getattr(compiled, "kind", "json") == "xsd"


def compile_summary(compiled: CompiledSchema) -> dict[str, Any]:
    if _is_xsd(compiled):
        from api.services.compiler_xsd import compile_summary_xsd

        return compile_summary_xsd(compiled)
    return {
        "schema_slug": None,
        "states": compiled.ldpda.num_states,
        "transitions": len(compiled.ldpda.transitions),
        "predicates": len(compiled.ldpda.predicates),
        "compiled_dfas": len(compiled.ldpda.dfas),
        "static_table_bytes": compiled.table_bytes,
        "compile_elapsed_ns": compiled.compile_elapsed_ns,
        "cached": True,
        "dpda_summary": compiled.dpda.summary(),
        "automaton": compiled.report,
    }


def validate_native(
    compiled: CompiledSchema,
    payload_text: str | bytes,
    *,
    backend: str = "c",
    chunk_size: int = 8192,
    max_stack: int = 512,
    max_bytes: int = 64 * 1024 * 1024,
    max_tokens: int = 10_000_000,
    max_micros: int = 30_000_000,
) -> dict[str, Any]:
    if _is_xsd(compiled):
        from api.services.compiler_xsd import validate_native_xsd

        return validate_native_xsd(
            compiled,
            payload_text,
            backend=backend,
            chunk_size=chunk_size,
            max_stack=max_stack,
            max_bytes=max_bytes,
            max_tokens=max_tokens,
            max_micros=max_micros,
        )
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
        validator = StreamingValidator(compiled.dpda, max_stack=max_stack)
        result = validator.validate_text(raw, chunk_size=chunk_size)
        data = result.to_dict()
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


def validate_python_batch(compiled: CompiledSchema, payload_text: str) -> dict[str, Any]:
    if _is_xsd(compiled):
        from api.services.compiler_xsd import validate_python_xsd

        return validate_python_xsd(compiled, payload_text)
    lex = analyze_lexical_phase(payload_text)
    if not lex.get("valid"):
        err = (lex.get("errors") or [{}])[0]
        return {
            "accepted": False,
            "tropical_weight": 1,
            "stage": "lexical",
            "message": f"Error léxico: {err.get('mensaje')}",
            "fila": err.get("fila"),
            "col": err.get("col"),
            "tokens_evaluated": lex.get("significant_tokens", 0),
            "backend": "python-batch",
        }
    tokens = list(lex["_parser_tokens"])

    duplicada = find_duplicate_key(tokens)
    if duplicada is not None:
        return {
            "accepted": False,
            "tropical_weight": 1,
            "stage": "lexical",
            "message": f"Clave duplicada {duplicada['lexema']} en objeto JSON",
            "fila": duplicada.get("fila"),
            "col": duplicada.get("col"),
            "tokens_evaluated": len(tokens),
            "backend": "python-batch",
        }

    last = tokens[-1] if tokens else {"fila": 1, "col": 1}
    tokens.append({"token": "EOF", "lexema": "", "fila": last["fila"], "col": last["col"]})
    accepted, weight, message = simulate_dpda(compiled.dpda, tokens)
    return {
        "accepted": accepted and weight == 0,
        "tropical_weight": weight,
        "stage": "dpda",
        "message": message,
        "fila": None,
        "col": None,
        "tokens_evaluated": len(tokens) - 1,
        "backend": "python-batch",
    }


def validate_stream(
    compiled: CompiledSchema,
    payload_text: str | bytes,
    *,
    chunk_size: int = 4096,
    max_stack: int = 512,
) -> StreamingValidationResult:
    if _is_xsd(compiled):
        from api.services.compiler_xsd import validate_stream_xsd

        return validate_stream_xsd(compiled, payload_text, chunk_size=chunk_size, max_stack=max_stack)
    validator = StreamingValidator(compiled.dpda, max_stack=max_stack)
    return validator.validate_text(payload_text, chunk_size=chunk_size)


def validate_baseline(compiled: CompiledSchema, payload_text: str) -> BaselineResult:
    if _is_xsd(compiled):
        from api.services.compiler_xsd import validate_baseline_xsd

        return validate_baseline_xsd(compiled, payload_text)
    return validate_with_jsonschema(compiled.schema_dict, payload_text)


def generate_for_schema(
    compiled: CompiledSchema,
    *,
    count: int = 10,
    seed: int = 42,
    mode: str = "mixed",
    max_depth: int = 6,
) -> list[GeneratedPayload]:
    if _is_xsd(compiled):
        from api.services.compiler_xsd import generate_for_schema_xsd

        return generate_for_schema_xsd(compiled, count=count, seed=seed, mode=mode, max_depth=max_depth)
    return generate_payloads(
        compiled.schema_dict,
        count=count,
        seed=seed,
        mode=mode,
        max_depth=max_depth,
    )


def clear_compile_cache() -> None:
    compile_schema_text.cache_clear()
    from api.services.compiler_xsd import compile_xsd_schema_text

    compile_xsd_schema_text.cache_clear()


__all__ = [
    "CompiledSchema",
    "SchemaCompilationError",
    "clear_compile_cache",
    "compile_schema",
    "compile_schema_dict",
    "compile_schema_text",
    "compile_summary",
    "generate_for_schema",
    "validate_baseline",
    "validate_native",
    "validate_python_batch",
    "validate_stream",
]
