"""Pruebas de la fase 6: streaming, generador, baseline y ejecutor de suites."""

from __future__ import annotations

import json
import unittest

from api.services.compiler import compile_schema_text, validate_stream
from api.services.test_runner import run_many, run_pump
from compiler.f6_runtime.baseline import validate_with_jsonschema
from compiler.f6_runtime.payload_generator import generate_payloads


SCHEMA = {
    "$schema": "https://json-schema.org/draft/2020-12/schema",
    "type": "object",
    "additionalProperties": False,
    "required": ["codigo", "monto"],
    "properties": {
        "codigo": {"type": "string", "pattern": "^[A-Z]{2,4}-[0-9]{3,5}$"},
        "monto": {"type": "number", "minimum": 0, "multipleOf": 0.25},
    },
}


class TestF6Runtime(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.compiled = compile_schema_text(json.dumps(SCHEMA))

    def test_streaming_parity_across_chunk_sizes(self) -> None:
        payload = '{"codigo":"AB-123","monto":12.75}'
        for chunk_size in (1, 2, 5, 7, 100):
            with self.subTest(chunk_size=chunk_size):
                result = validate_stream(self.compiled, payload, chunk_size=chunk_size)
                self.assertTrue(result.accepted)
                self.assertEqual(result.tropical_weight, 0)
                self.assertEqual(result.tokens_evaluated, 10)

    def test_streaming_rejects_malformed_and_duplicate(self) -> None:
        bad_number = '{"codigo":"AB-123","monto":12.7,}'
        result = validate_stream(self.compiled, bad_number, chunk_size=4)
        self.assertFalse(result.accepted)
        self.assertEqual(result.stage, "dpda")

        dup = '{"a":1,"a":2}'
        schema = {"type": "object", "additionalProperties": True}
        compiled = compile_schema_text(json.dumps(schema))
        result_dup = validate_stream(compiled, dup, chunk_size=3)
        self.assertFalse(result_dup.accepted)
        self.assertEqual(result_dup.stage, "lexical")

    def test_payload_generator_reproducible(self) -> None:
        first = generate_payloads(SCHEMA, count=4, seed=11, mode="mixed")
        second = generate_payloads(SCHEMA, count=4, seed=11, mode="mixed")
        self.assertEqual(
            [p.payload_text for p in first],
            [p.payload_text for p in second],
        )
        self.assertTrue(any(p.expected_valid for p in first))
        self.assertTrue(any(not p.expected_valid for p in first))

    def test_baseline_dom(self) -> None:
        payload = '{"codigo":"AB-123","monto":12.75}'
        result = validate_with_jsonschema(SCHEMA, payload)
        self.assertTrue(result.accepted)
        self.assertGreaterEqual(result.elapsed_ns, 0)
        self.assertEqual(result.bytes, len(payload.encode("utf-8")))

        bad = '{"codigo":"AB-123","monto":12.7}'
        result_bad = validate_with_jsonschema(SCHEMA, bad)
        self.assertFalse(result_bad.accepted)

    def test_test_runner_filters(self) -> None:
        summary = run_many(schema_slug="ast-recursivo-integrador", category="A", backend="c", limit=5)
        self.assertGreaterEqual(summary["total"], 1)
        self.assertEqual(summary["errors"], 0)
        self.assertIn("passed", summary)

    def test_pump(self) -> None:
        result = run_pump(k=4, backend="c", persist_case=False)
        self.assertTrue(result["actual_accepted"])
        self.assertEqual(result["status"], "passed")


if __name__ == "__main__":
    unittest.main(verbosity=2)