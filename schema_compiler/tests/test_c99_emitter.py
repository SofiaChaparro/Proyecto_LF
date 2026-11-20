import json
import unittest

from compiler.f1_lexical.lexer import analyze_lexical_phase
from compiler.f2_syntactic.ast_builder import cst_to_ast
from compiler.f2_syntactic.parser_ll1 import parse_ll1
from compiler.f4_dpda.automaton_report import build_automaton_phase
from compiler.f4_dpda.dpda_lowering import lower_dpda
from compiler.f4_dpda.dpda_optimizer import minimize_dpda
from compiler.f4_dpda.dpda_simulator import simulate_dpda
from compiler.f3_semantic.semantic import SymbolTable, compile_schema_ast
from compiler.f5_emitter.c_abi_runner import compile_lowered_dpda_to_c


def _compile_full_pipeline(schema_dict: dict):
    schema_text = json.dumps(schema_dict)
    lex = analyze_lexical_phase(schema_text)
    assert lex["valid"], lex["errors"]
    cst, _ = parse_ll1(lex["_parser_tokens"])
    ast = cst_to_ast(cst)
    symtab = SymbolTable()
    ir = compile_schema_ast(ast, "#", symtab)
    symtab.resolve_all_refs()
    dpda = minimize_dpda(build_automaton_phase(ir)[0])
    ldpda = lower_dpda(dpda)
    return dpda, ldpda


class TestC99Emitter(unittest.TestCase):
    SCHEMA = {
        "$schema": "https://json-schema.org/draft/2020-12/schema",
        "type": "object",
        "required": ["codigo", "monto", "etiquetas"],
        "additionalProperties": False,
        "properties": {
            "codigo": {"type": "string", "pattern": "^([A-Z]{2,4}-[0-9]{3,5}){1,2}\\$$"},
            "monto": {"type": "number", "minimum": 0, "multipleOf": 0.25},
            "etiquetas": {"type": "array", "minItems": 1, "uniqueItems": True, "items": {"type": "string"}},
        },
    }

    def test_c99_compilation_zero_heap_and_parity(self) -> None:
        dpda, ldpda = _compile_full_pipeline(self.SCHEMA)

        valid_payload = json.dumps({
            "codigo": "AB-123$",
            "monto": 12.75,
            "etiquetas": ["urgente", "auditado"],
        })
        invalid_dup = json.dumps({
            "codigo": "AB-123$",
            "monto": 12.75,
            "etiquetas": ["urgente", "urgente"],
        })
        invalid_regex = json.dumps({
            "codigo": "ab-12",
            "monto": 12.75,
            "etiquetas": ["ok"],
        })

        for mode in ("table", "direct"):
            with self.subTest(dispatch_mode=mode):
                c_val = compile_lowered_dpda_to_c(ldpda, dispatch_mode=mode, verify_zero_heap=True)

                for payload_str, expected_ok in (
                    (valid_payload, True),
                    (invalid_dup, False),
                    (invalid_regex, False),
                ):
                    lex_p = analyze_lexical_phase(payload_str)
                    py_ok, py_w, _ = simulate_dpda(dpda, lex_p["_parser_tokens"])

                    # Probar en streaming con chunks pequeños de 7 bytes
                    c_out = c_val.validate_bytes(payload_str.encode("utf-8"), chunk_size=7)

                    self.assertEqual(py_ok, expected_ok)
                    self.assertEqual(c_out.accepted, py_ok)
                    if expected_ok:
                        self.assertEqual(c_out.tropical_weight, 0)
                    else:
                        self.assertGreaterEqual(c_out.tropical_weight, 1)


if __name__ == "__main__":
    unittest.main(verbosity=2)
