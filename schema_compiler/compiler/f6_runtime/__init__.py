"""Fase 6: validación streaming, métricas, baseline y generación de payloads."""

from compiler.f6_runtime.baseline import (
    BaselineResult,
    compare_native_vs_dom,
    validate_with_jsonschema,
)
from compiler.f6_runtime.payload_generator import (
    GeneratedPayload,
    PayloadGenerator,
    generate_payloads,
)
from compiler.f6_runtime.streaming_validator import (
    IncrementalDPDA,
    StreamingValidationResult,
    StreamingValidator,
    ValidationIssue,
)

__all__ = [
    "BaselineResult",
    "GeneratedPayload",
    "IncrementalDPDA",
    "PayloadGenerator",
    "StreamingValidationResult",
    "StreamingValidator",
    "ValidationIssue",
    "compare_native_vs_dom",
    "generate_payloads",
    "validate_with_jsonschema",
]
