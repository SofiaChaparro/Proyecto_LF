"""Pruebas del backend Rust secundario y su paridad con C/Python."""

from __future__ import annotations

import json
import shutil
import unittest

from api.services.compiler import compile_schema_text, validate_native, validate_stream
from compiler.f5_emitter.rust_abi_runner import rustc_version

RUST_AVAILABLE = rustc_version() != "no instalado"

SCHEMA = {
    "$schema": "https://json-schema.org/draft/2020-12/schema",
    "type": "object",
    "additionalProperties": False,
    "required": ["codigo", "monto", "etiquetas"],
    "properties": {
        "codigo": {"type": "string", "pattern": "^[A-Z]{2,4}-[0-9]{3,5}$"},
        "monto": {"type": "number", "minimum": 0, "multipleOf": 0.25},
        "etiquetas": {
            "type": "array",
            "minItems": 1,
            "uniqueItems": True,
            "items": {"type": "string"},
        },
    },
}

CASES = [
    ('{"codigo":"AB-123","monto":12.75,"etiquetas":["x","y"]}', True),
    ('{"codigo":"ab-12","monto":12.75,"etiquetas":["x"]}', False),
    ('{"codigo":"AB-123","monto":12.7,"etiquetas":["x"]}', False),
    ('{"codigo":"AB-123","monto":12.75,"etiquetas":["x","x"]}', False),
    ('{"codigo":"AB-123","monto":-1,"etiquetas":["x"]}', False),
    ('{"codigo":"AB-123","monto":12.75,"etiquetas":[]}', False),
    ('{"codigo":"AB-123","monto":12.75,}', False),
]


@unittest.skipUnless(RUST_AVAILABLE, "rustc no está instalado")
class TestRustBackend(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.compiled = compile_schema_text(json.dumps(SCHEMA))

    def test_rust_compiles_and_matches_c(self) -> None:
        for payload, expected in CASES:
            with self.subTest(payload=payload):
                rust = validate_native(self.compiled, payload, backend="rust")
                c = validate_native(self.compiled, payload, backend="c")
                stream = validate_stream(self.compiled, payload, chunk_size=3)
                self.assertEqual(rust["accepted"], expected)
                self.assertEqual(
                    (rust["accepted"], rust["tropical_weight"]),
                    (c["accepted"], c["tropical_weight"]),
                )
                self.assertEqual(rust["accepted"], stream.accepted)

    def test_rust_structured_error(self) -> None:
        result = validate_native(
            self.compiled,
            '{"codigo":"ab-12","monto":12.75,"etiquetas":["x"]}',
            backend="rust",
        )
        self.assertFalse(result["accepted"])
        self.assertEqual(result["json_pointer"], "#/codigo")
        self.assertIsNotNone(result["fila"])
        self.assertIn("patrón", result["message"])

    def test_rust_code_is_generated(self) -> None:
        from compiler.f5_emitter.rust_emitter import emit_rust_source

        source = emit_rust_source(self.compiled.ldpda)
        self.assertIn("dpda_validate", source)
        self.assertIn("static TRANSITIONS", source)
        self.assertNotIn("malloc", source)


if __name__ == "__main__":
    unittest.main()
