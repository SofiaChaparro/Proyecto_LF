"""Semilla de las fases 5-7: caso integrador recursivo, categorías A-F y bombeo."""

from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parents[1]
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from api.repositories.case_repo import (
    TestCaseIn,
    ensure_case_indexes,
    upsert_case,
)
from api.repositories.test_suite_repo import (
    SchemaDocumentIn,
    ensure_test_suite_indexes,
    upsert_schema,
)

INTEGRATOR_SLUG = "ast-recursivo-integrador"

INTEGRATOR_PAYLOAD = (
    '{"debug_libre":{"cualquier":[1,true,{"anidado":"ok"}]},'
    '"raiz_ast":{"op":"ADD","izq":{"valor":42},"der":{"valor":'
    '{"op":"MUL","izq":{"valor":"CONST_PI"},"der":{"valor":'
    '{"op":"SUB","izq":{"valor":1},"der":{"valor":null}}}}}}}'
)

NODE_INLINE = {
    "type": "object",
    "additionalProperties": False,
    "required": ["op", "izq", "der"],
    "properties": {
        "op": {"type": "string", "enum": ["ADD", "SUB", "MUL"]},
        "izq": {"$ref": "#/$defs/Valor"},
        "der": {"$ref": "#/$defs/Valor"},
    },
}

INTEGRATOR_SCHEMA = {
    "$schema": "https://json-schema.org/draft/2020-12/schema",
    "title": "AST recursivo integrador",
    "description": "Caso obligatorio: $ref recursivo, anyOf, enum, required y additionalProperties.",
    "type": "object",
    "additionalProperties": False,
    "required": ["debug_libre", "raiz_ast"],
    "properties": {
        "debug_libre": {"type": "object", "additionalProperties": True},
        "raiz_ast": {"$ref": "#/$defs/NodoAst"},
    },
    "$defs": {
        "NodoAst": NODE_INLINE,
        "Valor": {
            "type": "object",
            "additionalProperties": False,
            "required": ["valor"],
            "properties": {
                "valor": {
                    "anyOf": [
                        {"type": "number"},
                        {"type": "string"},
                        {"type": "null"},
                        NODE_INLINE,
                    ]
                }
            },
        },
    },
}

SIMPLE_SCHEMA = {
    "$schema": "https://json-schema.org/draft/2020-12/schema",
    "title": "Objeto simple con rangos y longitudes",
    "type": "object",
    "additionalProperties": False,
    "required": ["nombre", "edad", "score"],
    "properties": {
        "nombre": {"type": "string", "minLength": 3, "maxLength": 8},
        "edad": {"type": "integer", "minimum": 18, "maximum": 99},
        "score": {"type": "number", "minimum": 0, "maximum": 1, "multipleOf": 0.1},
    },
}

PUMP_SCHEMA = {
    "$schema": "https://json-schema.org/draft/2020-12/schema",
    "title": "Bombeo u-v^k-x-y^k-z",
    "type": "object",
    "additionalProperties": False,
    "required": ["u", "v", "x", "y", "z"],
    "properties": {
        "u": {"type": "string"},
        "v": {"type": "array", "items": {"type": "integer"}},
        "x": {"type": "string"},
        "y": {"type": "array", "items": {"type": "integer"}},
        "z": {"type": "string"},
    },
}

OUTSIDE_SCHEMA = {
    "$schema": "https://json-schema.org/draft/2020-12/schema",
    "title": "Constructos fuera del DPDA",
    "type": "object",
    "if": {"properties": {"kind": {"const": "a"}}},
    "then": {"required": ["a_value"]},
    "else": {"required": ["b_value"]},
    "properties": {
        "kind": {"type": "string"},
        "a_value": {"type": "string"},
        "b_value": {"type": "string"},
    },
}


def _pump_payload(k: int) -> str:
    return json.dumps(
        {
            "u": "inicio",
            "v": list(range(k)),
            "x": "medio",
            "y": list(range(k)),
            "z": "fin",
        },
        separators=(",", ":"),
    )


def _case(
    slug: str,
    schema_slug: str,
    name: str,
    category: str,
    kind: str,
    payload: str,
    expected_valid: bool,
    *,
    expected_stage: str = "dpda",
    backend: str = "c",
    seed: int = 42,
    k: int = 1,
    tags: list[str] | None = None,
    notes: str = "",
) -> TestCaseIn:
    return TestCaseIn(
        slug=slug,
        schema_slug=schema_slug,
        name=name,
        category=category,  # type: ignore[arg-type]
        format="json",
        backend=backend,  # type: ignore[arg-type]
        kind=kind,  # type: ignore[arg-type]
        expected_valid=expected_valid,
        expected_stage=expected_stage,  # type: ignore[arg-type]
        payload_text=payload,
        seed=seed,
        k=k,
        tags=tags or [],
        notes=notes,
    )


def seed() -> None:
    ensure_test_suite_indexes()
    ensure_case_indexes()

    for slug, name, schema, description, tags in (
        (
            INTEGRATOR_SLUG,
            "AST recursivo integrador",
            INTEGRATOR_SCHEMA,
            "Caso obligatorio con $ref recursivo, anyOf, enum, required y additionalProperties.",
            ["recursion", "integrador", "anyOf", "$ref"],
        ),
        (
            "simple-rangos",
            "Objeto simple con rangos y longitudes",
            SIMPLE_SCHEMA,
            "Esquema de apoyo para categorías B y F.",
            ["rangos", "longitudes", "multipleOf"],
        ),
        (
            "bombeo-u-v-k-x-y-k-z",
            "Bombeo u-v^k-x-y^k-z",
            PUMP_SCHEMA,
            "Esquema para pruebas de bombeo y carga sostenida.",
            ["bombeo", "rendimiento"],
        ),
        (
            "fuera-dpda",
            "Constructos fuera del DPDA",
            OUTSIDE_SCHEMA,
            "if/then/else no forma parte del subconjunto DPDA; se reporta unsupported.",
            ["unsupported", "if-then-else"],
        ),
    ):
        upsert_schema(
            SchemaDocumentIn(
                slug=slug,
                name=name,
                format="json",
                description=description,
                tags=tags,
                schema_text=json.dumps(schema, indent=2, ensure_ascii=False),
            )
        )

    cases: list[TestCaseIn] = []

    # Categoría A: válidos
    cases.append(
        _case(
            "integrator-valid-mandatory",
            INTEGRATOR_SLUG,
            "Integrador obligatorio — árbol recursivo mixto",
            "A",
            "valid",
            INTEGRATOR_PAYLOAD,
            True,
            tags=["obligatorio", "recursion", "anyOf"],
            notes="Payload exacto del enunciado; no debe alterarse.",
        )
    )
    cases.append(
        _case(
            "integrator-valid-shallow",
            INTEGRATOR_SLUG,
            "Integrador válido — un nivel",
            "A",
            "valid",
            json.dumps(
                {
                    "debug_libre": {},
                    "raiz_ast": {"op": "ADD", "izq": {"valor": 1}, "der": {"valor": None}},
                },
                separators=(",", ":"),
            ),
            True,
            tags=["recursion", "simple"],
        )
    )
    cases.append(
        _case(
            "simple-valid",
            "simple-rangos",
            "Simple válido",
            "A",
            "valid",
            json.dumps({"nombre": "Ana", "edad": 30, "score": 0.7}, separators=(",", ":")),
            True,
        )
    )

    # Categoría B: inválidos
    cases.extend(
        [
            _case(
                "integrator-invalid-enum",
                INTEGRATOR_SLUG,
                "Inválido — op fuera de enum",
                "B",
                "invalid",
                json.dumps(
                    {
                        "debug_libre": {},
                        "raiz_ast": {"op": "DIV", "izq": {"valor": 1}, "der": {"valor": None}},
                    },
                    separators=(",", ":"),
                ),
                False,
                tags=["enum"],
            ),
            _case(
                "integrator-invalid-required",
                INTEGRATOR_SLUG,
                "Inválido — falta required der",
                "B",
                "invalid",
                json.dumps(
                    {"debug_libre": {}, "raiz_ast": {"op": "ADD", "izq": {"valor": 1}}},
                    separators=(",", ":"),
                ),
                False,
                tags=["required"],
            ),
            _case(
                "integrator-invalid-additional",
                INTEGRATOR_SLUG,
                "Inválido — additionalProperties",
                "B",
                "invalid",
                json.dumps(
                    {
                        "debug_libre": {},
                        "raiz_ast": {
                            "op": "ADD",
                            "izq": {"valor": 1},
                            "der": {"valor": None},
                            "extra": 1,
                        },
                    },
                    separators=(",", ":"),
                ),
                False,
                tags=["additionalProperties"],
            ),
            _case(
                "simple-invalid-type",
                "simple-rangos",
                "Inválido — tipo de nombre",
                "B",
                "invalid",
                json.dumps({"nombre": 123, "edad": 30, "score": 0.7}, separators=(",", ":")),
                False,
                tags=["type"],
            ),
            _case(
                "simple-invalid-min",
                "simple-rangos",
                "Inválido — edad menor al mínimo",
                "B",
                "invalid",
                json.dumps({"nombre": "Ana", "edad": 10, "score": 0.7}, separators=(",", ":")),
                False,
                tags=["minimum"],
            ),
            _case(
                "simple-invalid-max",
                "simple-rangos",
                "Inválido — score mayor al máximo",
                "B",
                "invalid",
                json.dumps({"nombre": "Ana", "edad": 30, "score": 1.5}, separators=(",", ":")),
                False,
                tags=["maximum"],
            ),
            _case(
                "simple-invalid-length",
                "simple-rangos",
                "Inválido — nombre demasiado corto",
                "B",
                "invalid",
                json.dumps({"nombre": "Al", "edad": 30, "score": 0.7}, separators=(",", ":")),
                False,
                tags=["minLength"],
            ),
            _case(
                "simple-invalid-multiple",
                "simple-rangos",
                "Inválido — multipleOf",
                "B",
                "invalid",
                json.dumps({"nombre": "Ana", "edad": 30, "score": 0.73}, separators=(",", ":")),
                False,
                tags=["multipleOf"],
            ),
        ]
    )

    # Categoría C: malformados
    cases.extend(
        [
            _case(
                "malformed-trailing-comma",
                INTEGRATOR_SLUG,
                "Malformado — coma final",
                "C",
                "malformed",
                '{"debug_libre":{},"raiz_ast":{"op":"ADD","izq":{"valor":1},"der":{"valor":null}},}',
                False,
                expected_stage="lexer",
                tags=["syntax"],
            ),
            _case(
                "malformed-escape",
                INTEGRATOR_SLUG,
                "Malformado — escape inválido",
                "C",
                "malformed",
                '{"debug_libre":{"x":"\\q"},"raiz_ast":{"op":"ADD","izq":{"valor":1},"der":{"valor":null}}}',
                False,
                expected_stage="lexer",
                tags=["escape"],
            ),
            _case(
                "malformed-surrogate",
                INTEGRATOR_SLUG,
                "Malformado — surrogate incompleto",
                "C",
                "malformed",
                '{"debug_libre":{"x":"\\uD800"},"raiz_ast":{"op":"ADD","izq":{"valor":1},"der":{"valor":null}}}',
                False,
                expected_stage="lexer",
                tags=["unicode", "escape"],
            ),
            _case(
                "malformed-duplicate-key",
                INTEGRATOR_SLUG,
                "Malformado — clave duplicada",
                "C",
                "malformed",
                '{"debug_libre":{},"debug_libre":{},"raiz_ast":{"op":"ADD","izq":{"valor":1},"der":{"valor":null}}}',
                False,
                expected_stage="lexer",
                tags=["duplicate-key"],
            ),
            _case(
                "malformed-number",
                INTEGRATOR_SLUG,
                "Malformado — número inválido",
                "C",
                "malformed",
                '{"debug_libre":{},"raiz_ast":{"op":"ADD","izq":{"valor":01},"der":{"valor":null}}}',
                False,
                expected_stage="lexer",
                tags=["number"],
            ),
            _case(
                "malformed-xml",
                INTEGRATOR_SLUG,
                "Malformado — XML fuera del backend JSON",
                "C",
                "malformed",
                "<raiz><op>ADD</op></raiz>",
                False,
                expected_stage="unsupported",
                tags=["xml", "unsupported"],
                notes="El DPDA actual es JSON; XML se documenta como no soportado en este MVP.",
            ),
        ]
    )

    # Categoría D: fuera del DPDA / soporte declarado
    cases.extend(
        [
            _case(
                "outside-if-then-else",
                "fuera-dpda",
                "Fuera del DPDA — if/then/else",
                "D",
                "unsupported",
                '{"kind":"a","a_value":"x"}',
                True,
                expected_stage="unsupported",
                tags=["if", "then", "else"],
                notes="Se espera unsupported; no se fuerza un resultado del DPDA.",
            ),
            _case(
                "supported-anyof-oneof",
                INTEGRATOR_SLUG,
                "Soportado — anyOf en valor recursivo",
                "D",
                "valid",
                INTEGRATOR_PAYLOAD,
                True,
                tags=["anyOf", "oneOf", "soportado"],
            ),
            _case(
                "supported-pattern",
                "simple-rangos",
                "Soportado — pattern no aplica a este esquema",
                "D",
                "valid",
                json.dumps({"nombre": "Ana", "edad": 30, "score": 0.7}, separators=(",", ":")),
                True,
                tags=["pattern", "declarado"],
                notes="El patrón se prueba en el esquema de contrato empresarial.",
            ),
        ]
    )

    # Categoría E: bombeo
    for k in (1, 4, 16, 64, 256):
        cases.append(
            _case(
                f"pump-k-{k}",
                "bombeo-u-v-k-x-y-k-z",
                f"Bombeo u-v^{k}-x-y^{k}-z",
                "E",
                "pump",
                _pump_payload(k),
                True,
                seed=1000 + k,
                k=k,
                tags=["pump", "rendimiento"],
            )
        )

    # Categoría F: extremos
    cases.extend(
        [
            _case(
                "extreme-large-array",
                "bombeo-u-v-k-x-y-k-z",
                "Extremo — arreglo grande",
                "F",
                "extreme",
                _pump_payload(5000),
                True,
                tags=["size", "array"],
            ),
            _case(
                "extreme-long-string",
                "simple-rangos",
                "Extremo — cadena larga inválida por maxLength",
                "F",
                "extreme",
                json.dumps(
                    {"nombre": "x" * 20000, "edad": 30, "score": 0.7},
                    separators=(",", ":"),
                ),
                False,
                tags=["string", "maxLength"],
            ),
            _case(
                "extreme-large-number",
                "simple-rangos",
                "Extremo — número grande fuera de rango",
                "F",
                "extreme",
                json.dumps(
                    {"nombre": "Ana", "edad": 10**30, "score": 0.7},
                    separators=(",", ":"),
                ),
                False,
                tags=["number", "range"],
            ),
            _case(
                "extreme-deep-recursion",
                INTEGRATOR_SLUG,
                "Extremo — recursión profunda",
                "F",
                "extreme",
                _deep_integrator(40),
                True,
                tags=["depth", "recursion"],
            ),
        ]
    )

    for case in cases:
        upsert_case(case)
    print(f"Semilla fases 5-7 cargada: {len(cases)} casos en MongoDB Atlas.")


def _deep_integrator(depth: int) -> str:
    value: dict | None = None
    for i in range(depth):
        value = {
            "op": "ADD" if i % 2 == 0 else "MUL",
            "izq": {"valor": i},
            "der": {"valor": value},
        }
    return json.dumps(
        {"debug_libre": {}, "raiz_ast": value},
        separators=(",", ":"),
    )


if __name__ == "__main__":
    seed()
