"""Baseline DOM (json + jsonschema) y comparación honesta de rendimiento."""

from __future__ import annotations

import json
import time
import tracemalloc
from dataclasses import dataclass, field
from typing import Any, Optional

try:
    import jsonschema
    from jsonschema import Draft202012Validator
except Exception:  # pragma: no cover
    jsonschema = None
    Draft202012Validator = None  # type: ignore


@dataclass
class BaselineResult:
    accepted: bool
    stage: str
    message: str
    errors: list[dict[str, Any]] = field(default_factory=list)
    elapsed_ns: int = 0
    bytes: int = 0
    peak_memory_bytes: Optional[int] = None
    ns_per_byte: Optional[float] = None
    mb_per_s: Optional[float] = None
    validator_version: str = ""
    measurement_kind: str = "measured"

    def to_dict(self) -> dict[str, Any]:
        return {
            "accepted": self.accepted,
            "stage": self.stage,
            "message": self.message,
            "errors": self.errors,
            "metrics": {
                "elapsed_ns": self.elapsed_ns,
                "bytes": self.bytes,
                "ns_per_byte": self.ns_per_byte,
                "mb_per_s": self.mb_per_s,
                "peak_memory_bytes": self.peak_memory_bytes,
                "allocations": None,
            },
            "validator": {
                "name": "jsonschema.Draft202012Validator + json.loads",
                "version": getattr(jsonschema, "__version__", "desconocida") if jsonschema else "no instalado",
            },
            "measurement_kind": self.measurement_kind,
        }


def validate_with_jsonschema(schema: dict[str, Any], payload_text: str) -> BaselineResult:
    """Baseline DOM estándar: parseo completo + validador genérico JSON Schema."""
    if Draft202012Validator is None:
        return BaselineResult(
            accepted=False,
            stage="unavailable",
            message="jsonschema no está instalado; baseline DOM no disponible",
            measurement_kind="unavailable",
        )
    raw = payload_text.encode("utf-8")
    tracemalloc.start()
    start = time.perf_counter_ns()
    try:
        try:
            document = json.loads(payload_text)
        except (json.JSONDecodeError, UnicodeDecodeError) as exc:
            elapsed = time.perf_counter_ns() - start
            _current, peak = tracemalloc.get_traced_memory()
            return BaselineResult(
                accepted=False,
                stage="lexical",
                message=f"JSON malformado: {exc}",
                errors=[{"message": str(exc)}],
                elapsed_ns=elapsed,
                bytes=len(raw),
                peak_memory_bytes=peak,
                ns_per_byte=(elapsed / len(raw)) if raw else None,
                mb_per_s=((len(raw) / 1_000_000.0) / (elapsed / 1_000_000_000.0)) if elapsed and raw else None,
                validator_version=getattr(jsonschema, "__version__", "desconocida"),
            )
        validator = Draft202012Validator(schema)
        errors = sorted(validator.iter_errors(document), key=lambda e: list(e.path))
    finally:
        elapsed = time.perf_counter_ns() - start
        _current, peak = tracemalloc.get_traced_memory()
        tracemalloc.stop()
    error_dicts = [
        {
            "message": e.message,
            "path": "/".join(str(p) for p in e.path),
            "schema_path": "/".join(str(p) for p in e.schema_path),
            "validator": e.validator,
        }
        for e in errors
    ]
    return BaselineResult(
        accepted=len(errors) == 0,
        stage="dpda",
        message="Payload conforme (baseline DOM)" if not errors else f"{len(errors)} violación(es) en baseline DOM",
        errors=error_dicts,
        elapsed_ns=elapsed,
        bytes=len(raw),
        peak_memory_bytes=peak,
        ns_per_byte=(elapsed / len(raw)) if raw else None,
        mb_per_s=((len(raw) / 1_000_000.0) / (elapsed / 1_000_000_000.0)) if elapsed and raw else None,
        validator_version=getattr(jsonschema, "__version__", "desconocida"),
    )


def compare_native_vs_dom(
    native: dict[str, Any],
    baseline: BaselineResult,
    *,
    table_bytes: Optional[int] = None,
    source_bytes: Optional[int] = None,
) -> dict[str, Any]:
    native_metrics = native.get("metrics", native)
    native_elapsed = int(native_metrics.get("elapsed_ns") or 0)
    baseline_elapsed = int(baseline.elapsed_ns or 0)
    native_bytes = int(native_metrics.get("bytes") or native.get("bytes") or 0)
    speedup = (baseline_elapsed / native_elapsed) if native_elapsed > 0 else None
    throughput_ratio = (
        (baseline.mb_per_s / native_metrics["mb_per_s"])
        if baseline.mb_per_s and native_metrics.get("mb_per_s")
        else None
    )
    memory_ratio = (
        (baseline.peak_memory_bytes / native_metrics["peak_memory_bytes"])
        if baseline.peak_memory_bytes and native_metrics.get("peak_memory_bytes")
        else None
    )
    same_payload = native_bytes == baseline.bytes
    return {
        "same_payload_bytes": same_payload,
        "native": {
            "accepted": native.get("accepted"),
            "elapsed_ns": native_elapsed,
            "ns_per_byte": native_metrics.get("ns_per_byte"),
            "mb_per_s": native_metrics.get("mb_per_s"),
            "peak_memory_bytes": native_metrics.get("peak_memory_bytes"),
            "allocations": native_metrics.get("allocations"),
            "tokens": native_metrics.get("tokens"),
            "transitions": native_metrics.get("transitions"),
            "max_stack": native_metrics.get("max_stack"),
        },
        "baseline": baseline.to_dict(),
        "ratios": {
            "speedup_baseline_over_native": speedup,
            "throughput_baseline_over_native": throughput_ratio,
            "memory_baseline_over_native": memory_ratio,
        },
        "sizes": {
            "payload_bytes": baseline.bytes,
            "native_source_bytes": source_bytes,
            "native_static_table_bytes": table_bytes,
            "same_payload": same_payload,
        },
        "comparability": {
            "same_payload": same_payload,
            "native_subset": "DPDA determinista generado desde el subconjunto soportado",
            "baseline_scope": "JSON Schema Draft 2020-12 genérico (puede aceptar/rechazar constructos fuera del DPDA)",
            "note": "No se equiparan subconjuntos distintos: si el esquema usa anyOf/oneOf/pattern/uniqueItems fuera del DPDA, el resultado del baseline no es directamente comparable.",
        },
        "measurement_kind": {
            "time": "measured",
            "throughput": "measured",
            "native_memory": "not_available_c_backend",
            "baseline_memory": "measured_tracemalloc",
            "allocations": "native_zero_by_design; baseline_not_measured",
        },
    }


__all__ = ["BaselineResult", "compare_native_vs_dom", "validate_with_jsonschema"]
