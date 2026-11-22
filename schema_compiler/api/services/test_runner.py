"""Ejecutor de pruebas A-F con comparación, métricas y persistencia.

Cada ejecución:
  1. recupera el caso y el esquema desde MongoDB,
  2. compila el DPDA (cacheado por texto de esquema),
  3. valida con el backend solicitado (C nativo, Rust o Python streaming),
  4. compara ``expected_valid`` contra el resultado real,
  5. persiste el registro con métricas reales y marca explícita de las no
     disponibles,
  6. devuelve un resumen agregado.

No se alteran expectativas para hacer pasar una prueba: una discrepancia se
registra como ``failed`` y el motivo queda en ``message``.
"""

from __future__ import annotations

import json
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Callable, Optional
from uuid import uuid4

from api.repositories.case_repo import (
    RunRecordIn,
    TestCaseIn,
    get_case,
    get_schema,
    list_cases,
    persist_run,
    summarize_runs,
    upsert_case,
)
from api.services.compiler import (
    CompiledSchema,
    SchemaCompilationError,
    compile_schema,
    compile_schema_text,
    compile_summary,
    validate_baseline,
    validate_native,
    validate_stream,
)
from compiler.f5_emitter.c_abi_runner import CCompilationError

ProgressCallback = Callable[[dict[str, Any]], None]

# Códigos del runtime C/Rust (ver c_prefix.h): el 12 (clave duplicada) es un
# rechazo léxico del payload, no un límite de recursos.
_RESOURCE_CODES = {
    6: "stack_overflow",
    7: "size_limit",
    8: "timeout",
    9: "token_limit",
    10: "unique_limit",
    13: "resource_limit",
}


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _compile(schema_text: str, mode: str = "json"):
    return compile_schema(schema_text, mode)


def _schema_text_for(schema_slug: str) -> tuple[str, dict[str, Any]]:
    doc = get_schema(schema_slug)
    if not doc:
        raise LookupError(f"Esquema no encontrado: {schema_slug}")
    return doc["schema_text"], doc


def _backend_actual(
    compiled: CompiledSchema,
    payload_text: str,
    *,
    backend: str,
    chunk_size: int,
    max_stack: int,
    max_bytes: int,
    max_micros: int,
) -> dict[str, Any]:
    return validate_native(
        compiled,
        payload_text,
        backend=backend,
        chunk_size=chunk_size,
        max_stack=max_stack,
        max_bytes=max_bytes,
        max_micros=max_micros,
    )


def _classify(
    *,
    expected_valid: bool,
    actual: dict[str, Any],
    expected_stage: str,
    backend: str,
) -> tuple[str, bool, bool]:
    """Devuelve (status, validity_match, stage_match)."""
    code = actual.get("code")
    if backend == "rust" and code == "rust_unavailable":
        return "unsupported", False, False
    if isinstance(code, int) and code in _RESOURCE_CODES:
        return "resource-limit", False, False
    accepted = bool(actual.get("accepted"))
    validity_match = accepted == expected_valid
    actual_stage = str(actual.get("stage", ""))
    expected_norm = {"lexer": "lexical", "parser": "syntax"}.get(
        expected_stage, expected_stage
    )
    stage_match = actual_stage == expected_norm
    if expected_stage == "unsupported":
        return "unsupported", validity_match, False
    return ("passed" if validity_match else "failed"), validity_match, stage_match


def _metrics_of(actual: dict[str, Any], duration_ns: int, compile_elapsed_ns: int = 0) -> dict[str, Any]:
    metrics = dict(actual.get("metrics") or {})
    metrics.setdefault("elapsed_ns", duration_ns)
    metrics["compile_elapsed_ns"] = compile_elapsed_ns
    metrics.setdefault("bytes", actual.get("bytes"))
    metrics.setdefault("tokens", actual.get("tokens_evaluated"))
    metrics.setdefault("transitions", actual.get("transitions"))
    metrics.setdefault("max_stack", actual.get("max_stack"))
    metrics.setdefault("states_visited", actual.get("states_visited"))
    metrics.setdefault("peak_memory_bytes", None)
    metrics.setdefault("allocations", 0 if actual.get("backend") == "c" else None)
    metrics["measurement_kind"] = {
        "elapsed": "measured",
        "throughput": "measured" if metrics.get("mb_per_s") is not None else "not_available",
        "peak_memory": (
            "measured_tracemalloc"
            if metrics.get("peak_memory_bytes") is not None
            else "not_available"
        ),
        "allocations": "zero_by_design_c" if actual.get("backend") == "c" else "not_measured",
        "cycles": "not_available",
    }
    return metrics


def run_case(
    case: dict[str, Any],
    *,
    backend: Optional[str] = None,
    chunk_size: int = 8192,
    max_stack: int = 512,
    max_bytes: int = 64 * 1024 * 1024,
    max_micros: int = 30_000_000,
    progress: Optional[ProgressCallback] = None,
) -> dict[str, Any]:
    """Ejecuta un caso persistido y devuelve el registro de ejecución."""
    chosen_backend = backend or case.get("backend", "c")
    started = _now()
    started_ns = time.perf_counter_ns()
    run_id = uuid4().hex
    if progress:
        progress(
            {
                "event": "case_start",
                "run_id": run_id,
                "case_slug": case.get("slug"),
                "schema_slug": case.get("schema_slug"),
                "category": case.get("category"),
                "backend": chosen_backend,
            }
        )
    try:
        schema_text, schema_doc = _schema_text_for(case["schema_slug"])
    except LookupError as exc:
        return _persist_error(
            case,
            chosen_backend,
            run_id,
            started,
            str(exc),
            stage="semantic",
            progress=progress,
        )
    schema_format = schema_doc.get("format", "json")
    if case.get("expected_stage") == "unsupported":
        return _persist_unsupported(
            case,
            chosen_backend,
            run_id,
            started,
            case.get("notes") or "Caso marcado fuera del subconjunto DPDA.",
            progress=progress,
        )
    try:
        compiled = _compile(schema_text, schema_format)
    except SchemaCompilationError as exc:
        return _persist_error(
            case,
            chosen_backend,
            run_id,
            started,
            f"Compilación {exc.phase}: {exc}",
            stage="schema",
            progress=progress,
        )
    compile_started_ns = time.perf_counter_ns()
    try:
        if chosen_backend in ("c", "all"):
            compiled.c_handle()
        elif chosen_backend == "rust":
            compiled.rust_handle()
    except Exception as exc:  # CCompilationError / RustCompilationError
        return _persist_error(
            case,
            chosen_backend,
            run_id,
            started,
            f"Compilación nativa {chosen_backend}: {exc}",
            stage="resource",
            progress=progress,
        )
    compile_elapsed_ns = time.perf_counter_ns() - compile_started_ns
    if progress:
        progress(
            {
                "event": "compiled",
                "run_id": run_id,
                "case_slug": case.get("slug"),
                "states": compiled.ldpda.num_states,
                "transitions": len(compiled.ldpda.transitions),
                "static_table_bytes": compiled.table_bytes,
                "compile_elapsed_ns": compiled.compile_elapsed_ns,
            }
        )
    validation_started_ns = time.perf_counter_ns()
    try:
        actual = _backend_actual(
            compiled,
            case["payload_text"],
            backend=chosen_backend,
            chunk_size=chunk_size,
            max_stack=max_stack,
            max_bytes=max_bytes,
            max_micros=max_micros,
        )
    except (CCompilationError, ValueError, RuntimeError) as exc:
        return _persist_error(
            case,
            chosen_backend,
            run_id,
            started,
            f"Backend {chosen_backend}: {exc}",
            stage="resource",
            progress=progress,
        )
    duration_ns = time.perf_counter_ns() - validation_started_ns
    status, validity_match, stage_match = _classify(
        expected_valid=bool(case["expected_valid"]),
        actual=actual,
        expected_stage=case.get("expected_stage", "dpda"),
        backend=chosen_backend,
    )
    record = RunRecordIn(
        run_id=run_id,
        case_slug=case["slug"],
        schema_slug=case["schema_slug"],
        name=case.get("name", ""),
        category=case["category"],
        format=case.get("format", "json"),
        backend=chosen_backend,
        status=status,
        expected_valid=bool(case["expected_valid"]),
        actual_accepted=bool(actual.get("accepted")),
        expected_stage=case.get("expected_stage", "dpda"),
        actual_stage=str(actual.get("stage", "")),
        seed=int(case.get("seed", 42)),
        k=int(case.get("k", 1)),
        payload_bytes=len(case["payload_text"].encode("utf-8")),
        message=str(actual.get("message", ""))[:2000],
        expected={
            "valid": bool(case["expected_valid"]),
            "stage": case.get("expected_stage", "dpda"),
            "notes": case.get("notes", ""),
        },
        actual={
            "accepted": bool(actual.get("accepted")),
            "stage": actual.get("stage"),
            "code": actual.get("code"),
            "tropical_weight": actual.get("tropical_weight"),
            "fila": actual.get("fila"),
            "col": actual.get("col"),
            "byte_offset": actual.get("byte_offset"),
            "json_pointer": actual.get("json_pointer") or actual.get("pointer"),
            "token": actual.get("token"),
            "validity_match": validity_match,
            "stage_match": stage_match,
            "compiler_stderr": actual.get("compiler_stderr"),
        },
        metrics=_metrics_of(actual, duration_ns, compile_elapsed_ns),
        duration_ns=duration_ns,
        started_at=started,
        finished_at=_now(),
    )
    saved = persist_run(record)
    if progress:
        progress(
            {
                "event": "case_done",
                "run_id": run_id,
                "case_slug": case["slug"],
                "status": status,
                "accepted": bool(actual.get("accepted")),
                "expected_valid": bool(case["expected_valid"]),
                "elapsed_ns": duration_ns,
            }
        )
    return saved


def _persist_unsupported(
    case: dict[str, Any],
    backend: str,
    run_id: str,
    started: datetime,
    message: str,
    *,
    progress: Optional[ProgressCallback],
) -> dict[str, Any]:
    record = RunRecordIn(
        run_id=run_id,
        case_slug=case["slug"],
        schema_slug=case["schema_slug"],
        name=case.get("name", ""),
        category=case["category"],
        format=case.get("format", "json"),
        backend=backend,
        status="unsupported",
        expected_valid=bool(case["expected_valid"]),
        actual_accepted=False,
        expected_stage=case.get("expected_stage", "dpda"),
        actual_stage="unsupported",
        seed=int(case.get("seed", 42)),
        k=int(case.get("k", 1)),
        payload_bytes=len(case["payload_text"].encode("utf-8")),
        message=message,
        expected={"valid": bool(case["expected_valid"]), "stage": case.get("expected_stage")},
        actual={"accepted": None, "stage": "unsupported", "validity_match": None, "stage_match": None},
        metrics={"measurement_kind": {"elapsed": "not_measured", "throughput": "not_available"}},
        duration_ns=0,
        started_at=started,
        finished_at=_now(),
    )
    saved = persist_run(record)
    if progress:
        progress(
            {
                "event": "case_done",
                "run_id": run_id,
                "case_slug": case["slug"],
                "status": "unsupported",
                "message": message,
            }
        )
    return saved


def _persist_error(
    case: dict[str, Any],
    backend: str,
    run_id: str,
    started: datetime,
    message: str,
    *,
    stage: str,
    progress: Optional[ProgressCallback],
) -> dict[str, Any]:
    record = RunRecordIn(
        run_id=run_id,
        case_slug=case["slug"],
        schema_slug=case["schema_slug"],
        name=case.get("name", ""),
        category=case["category"],
        format=case.get("format", "json"),
        backend=backend,
        status="error",
        expected_valid=bool(case["expected_valid"]),
        actual_accepted=False,
        expected_stage=case.get("expected_stage", "dpda"),
        actual_stage=stage,
        seed=int(case.get("seed", 42)),
        k=int(case.get("k", 1)),
        payload_bytes=len(case["payload_text"].encode("utf-8")),
        message=message[:2000],
        expected={"valid": bool(case["expected_valid"]), "stage": case.get("expected_stage")},
        actual={"accepted": None, "stage": stage, "error": message[:500]},
        metrics={"measurement_kind": {"elapsed": "not_measured"}},
        duration_ns=0,
        started_at=started,
        finished_at=_now(),
    )
    saved = persist_run(record)
    if progress:
        progress(
            {
                "event": "case_done",
                "run_id": run_id,
                "case_slug": case["slug"],
                "status": "error",
                "message": message[:500],
            }
        )
    return saved


def run_many(
    *,
    schema_slug: Optional[str] = None,
    case_slug: Optional[str] = None,
    category: Optional[str] = None,
    format: Optional[str] = None,
    backend: Optional[str] = None,
    limit: int = 500,
    chunk_size: int = 8192,
    max_stack: int = 512,
    max_bytes: int = 64 * 1024 * 1024,
    max_micros: int = 30_000_000,
    progress: Optional[ProgressCallback] = None,
) -> dict[str, Any]:
    """Ejecuta un caso, una categoría o la batería filtrada completa."""
    cases = list_cases(
        schema_slug=schema_slug,
        category=category,
        format=format,
        backend=None,
        limit=limit,
    )
    if case_slug:
        cases = [c for c in cases if c.get("slug") == case_slug]
        if not cases:
            single = (
                get_case(schema_slug, case_slug) if schema_slug else None
            )
            if single:
                cases = [single]
    if not cases:
        raise LookupError("No hay casos que coincidan con los filtros solicitados")
    run_id = uuid4().hex
    started = time.perf_counter_ns()
    if progress:
        progress(
            {
                "event": "suite_start",
                "suite_run_id": run_id,
                "total": len(cases),
                "filters": {
                    "schema_slug": schema_slug,
                    "case_slug": case_slug,
                    "category": category,
                    "format": format,
                    "backend": backend,
                },
            }
        )
    results: list[dict[str, Any]] = []
    for index, case in enumerate(cases, start=1):
        if progress:
            progress(
                {
                    "event": "suite_progress",
                    "suite_run_id": run_id,
                    "index": index,
                    "total": len(cases),
                    "case_slug": case.get("slug"),
                }
            )
        results.append(
            run_case(
                case,
                backend=backend,
                chunk_size=chunk_size,
                max_stack=max_stack,
                max_bytes=max_bytes,
                max_micros=max_micros,
                progress=progress,
            )
        )
    duration_ns = time.perf_counter_ns() - started
    summary = _summarize_results(results)
    summary.update(
        {
            "suite_run_id": run_id,
            "filters": {
                "schema_slug": schema_slug,
                "case_slug": case_slug,
                "category": category,
                "format": format,
                "backend": backend,
            },
            "duration_ns": duration_ns,
        }
    )
    if progress:
        progress({"event": "suite_done", "suite_run_id": run_id, "summary": summary})
    return summary


def _summarize_results(results: list[dict[str, Any]]) -> dict[str, Any]:
    by_status: dict[str, int] = {}
    by_category: dict[str, int] = {}
    for row in results:
        status = str(row.get("status", "error"))
        by_status[status] = by_status.get(status, 0) + 1
        category = str(row.get("category", "?"))
        by_category[category] = by_category.get(category, 0) + 1
    elapsed = [int((r.get("metrics") or {}).get("elapsed_ns") or 0) for r in results]
    elapsed = [e for e in elapsed if e > 0]
    return {
        "total": len(results),
        "passed": by_status.get("passed", 0),
        "failed": by_status.get("failed", 0),
        "unsupported": by_status.get("unsupported", 0),
        "resource_limit": by_status.get("resource-limit", 0),
        "errors": by_status.get("error", 0),
        "by_status": by_status,
        "by_category": by_category,
        "avg_elapsed_ns": (sum(elapsed) / len(elapsed)) if elapsed else None,
        "results": results,
    }


def run_pump(
    *,
    schema_slug: str = "bombeo-u-v-k-x-y-k-z",
    k: int,
    backend: str = "c",
    chunk_size: int = 8192,
    max_stack: int = 512,
    max_micros: int = 60_000_000,
    persist_case: bool = True,
    progress: Optional[ProgressCallback] = None,
) -> dict[str, Any]:
    """Ejecuta el bombeo ``u-v^k-x-y^k-z`` con la k solicitada."""
    if k < 0 or k > 2_000_000:
        raise ValueError("k debe estar en 0..2_000_000")
    payload = json.dumps(
        {
            "u": "inicio",
            "v": list(range(k)),
            "x": "medio",
            "y": list(range(k)),
            "z": "fin",
        },
        separators=(",", ":"),
    )
    case = TestCaseIn(
        slug=f"pump-live-k-{k}",
        schema_slug=schema_slug,
        name=f"Bombeo en vivo u-v^{k}-x-y^{k}-z",
        category="E",
        format="json",
        backend=backend,  # type: ignore[arg-type]
        kind="pump",
        expected_valid=True,
        expected_stage="dpda",
        payload_text=payload,
        seed=1000 + k,
        k=k,
        tags=["pump", "live"],
        notes="Generado por /api/tests/pump; semilla reproducible.",
    )
    if persist_case:
        upsert_case(case)
    stored = get_case(schema_slug, case.slug)
    if not stored:
        stored = case.model_dump()
    return run_case(
        stored,
        backend=backend,
        chunk_size=chunk_size,
        max_stack=max_stack,
        max_micros=max_micros,
        progress=progress,
    )


def compare_backends(
    *,
    schema_text: str,
    payload_text: str,
    chunk_size: int = 8192,
    max_stack: int = 512,
    mode: str = "json",
) -> dict[str, Any]:
    """Compara C, Rust, Python streaming y baseline DOM sobre el mismo payload."""
    compiled = _compile(schema_text, mode)
    same_payload = payload_text.encode("utf-8")
    native_c = validate_native(
        compiled,
        payload_text,
        backend="c",
        chunk_size=chunk_size,
        max_stack=max_stack,
    )
    rust = validate_native(
        compiled,
        payload_text,
        backend="rust",
        chunk_size=chunk_size,
        max_stack=max_stack,
    )
    stream = validate_stream(
        compiled, payload_text, chunk_size=chunk_size, max_stack=max_stack
    )
    baseline = validate_baseline(compiled, payload_text)
    from api.services.compiler import validate_python_batch

    python_batch = validate_python_batch(compiled, payload_text)
    from compiler.f6_runtime.baseline import compare_native_vs_dom

    comparison = compare_native_vs_dom(
        native_c,
        baseline,
        table_bytes=compiled.table_bytes,
        source_bytes=len(compiled.c_source().encode("utf-8")),
    )
    return {
        "schema": compile_summary(compiled),
        "payload_bytes": len(same_payload),
        "same_payload": True,
        "backends": {
            "c": native_c,
            "rust": rust,
            "python_stream": stream.to_dict(),
            "python_batch": python_batch,
            "dom_baseline": baseline.to_dict(),
        },
        "comparison": comparison,
        "honesty": {
            "same_payload_bytes": len(same_payload),
            "dpda_subset": (
                "El DPDA cubre el subconjunto de XSD declarado; el baseline DOM (xmlschema) valida XML Schema completo."
                if mode == "xsd"
                else "El DPDA cubre el subconjunto declarado; el baseline DOM valida JSON Schema completo."
            ),
            **(
                {
                    "namespaces": (
                        "El DPDA compara nombres locales; el baseline xmlschema respeta el targetNamespace, "
                        "así que un esquema con targetNamespace rechaza payloads sin espacio de nombres."
                    ),
                    "baseline_scope": "Se mide parsear el XML y validarlo; la compilación del esquema XSD no se incluye.",
                }
                if mode == "xsd"
                else {}
            ),
            "unsupported_constructs": (
                "extension, simpleContent, mixed, union, list, group, attributeGroup, xs:any y xs:unique/key no están soportados."
                if mode == "xsd"
                else "anyOf/oneOf/pattern/uniqueItems tienen soporte parcial declarado en el DPDA."
            ),
            "native_memory": "El backend C no asigna memoria dinámica; no se reporta RSS pico como si fuera medido.",
            "rust": "Si rustc no está disponible, el resultado se marca unsupported.",
        },
    }


def get_summary(schema_slug: Optional[str] = None) -> dict[str, Any]:
    return summarize_runs(schema_slug=schema_slug)


__all__ = [
    "compare_backends",
    "get_summary",
    "run_case",
    "run_many",
    "run_pump",
]
