"""Fase 5: emisión de código y ejecución nativa (C99/Rust)."""

from compiler.f5_emitter.c_abi_runner import (
    CCompilationError,
    CValidationHandle,
    CValidationResult,
    compile_c_source,
    compile_lowered_dpda_to_c,
)
from compiler.f5_emitter.c_emitter import emit_c_source
from compiler.f5_emitter.rust_abi_runner import (
    RustCompilationError,
    RustValidationHandle,
    RustValidationResult,
    compile_lowered_dpda_to_rust,
    compile_rust_source,
    rustc_version,
)
from compiler.f5_emitter.rust_emitter import emit_rust_source

__all__ = [
    "CCompilationError",
    "CValidationHandle",
    "CValidationResult",
    "RustCompilationError",
    "RustValidationHandle",
    "RustValidationResult",
    "compile_c_source",
    "compile_lowered_dpda_to_c",
    "compile_lowered_dpda_to_rust",
    "compile_rust_source",
    "emit_c_source",
    "emit_rust_source",
    "rustc_version",
]
