import json
import sys
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parents[1]
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from api.repositories.test_suite_repo import (
    PayloadDocumentIn,
    SchemaDocumentIn,
    ensure_test_suite_indexes,
    upsert_payload,
    upsert_schema,
)

CONTRATO_EMPRESARIAL_SCHEMA = {
    "$schema": "https://json-schema.org/draft/2020-12/schema",
    "title": "Contrato Empresarial Estres",
    "type": "object",
    "additionalProperties": False,
    "required": ["org_id", "entorno", "raiz", "auditoria"],
    "properties": {
        "org_id": {"type": "string", "pattern": "^ORG-[0-9]{4}-[A-Z]{2}$"},
        "entorno": {"type": "string", "enum": ["prod", "staging", "dev"]},
        "raiz": {"$ref": "#/$defs/NodoOrganizacion"},
        "auditoria": {
            "type": "array",
            "minItems": 2,
            "maxItems": 100,
            "uniqueItems": True,
            "items": {"type": "string", "pattern": "^EVT-[0-9]{6}$"},
        },
    },
    "$defs": {
        "NodoOrganizacion": {
            "type": "object",
            "additionalProperties": False,
            "required": ["codigo", "presupuesto", "responsable", "subunidades"],
            "properties": {
                "codigo": {"type": "string", "pattern": "^DEP-[0-9]{3}$"},
                "presupuesto": {"type": "number", "minimum": 1000, "maximum": 5000000},
                "responsable": {
                    "type": "object",
                    "oneOf": [
                        {
                            "required": ["id_interno", "nivel"],
                            "properties": {
                                "id_interno": {"type": "string", "pattern": "^EMP-[0-9]{5}$"},
                                "nivel": {"type": "integer", "minimum": 1, "maximum": 10},
                            },
                        },
                        {
                            "required": ["id_interno", "agencia"],
                            "properties": {
                                "id_interno": {"type": "string", "pattern": "^EMP-[0-9]{5}$"},
                                "agencia": {"type": "string", "minLength": 3},
                            },
                        },
                    ],
                },
                "subunidades": {
                    "type": "array",
                    "items": {"$ref": "#/$defs/NodoOrganizacion"},
                },
            },
        }
    },
}

CONTRATO_PAYLOAD_VALIDO = {
    "org_id": "ORG-2026-CO",
    "entorno": "prod",
    "auditoria": ["EVT-000001", "EVT-000002"],
    "raiz": {
        "codigo": "DEP-100",
        "presupuesto": 250000,
        "responsable": {"id_interno": "EMP-12345", "nivel": 5},
        "subunidades": [
            {
                "codigo": "DEP-101",
                "presupuesto": 50000,
                "responsable": {"id_interno": "EMP-98765", "agencia": "AndesTech"},
                "subunidades": [],
            }
        ],
    },
}

CONTRATO_PAYLOAD_INVALIDO = {
    "org_id": "ORG-26-COL",
    "entorno": "qa",
    "auditoria": ["EVT-000001"],
    "raiz": {
        "codigo": "DEP-100",
        "presupuesto": 500,
        "responsable": {"id_interno": "EMP-12345", "nivel": 5, "agencia": "AndesTech"},
        "subunidades": [],
    },
}

ONEOF_AISLADO_SCHEMA = {
    "$schema": "https://json-schema.org/draft/2020-12/schema",
    "title": "Aislado oneOf con type object",
    "type": "object",
    "oneOf": [
        {
            "required": ["id_interno", "nivel"],
            "properties": {
                "id_interno": {"type": "string", "pattern": "^EMP-[0-9]{5}$"},
                "nivel": {"type": "integer", "minimum": 1, "maximum": 10},
            },
        },
        {
            "required": ["id_interno", "agencia"],
            "properties": {
                "id_interno": {"type": "string", "pattern": "^EMP-[0-9]{5}$"},
                "agencia": {"type": "string", "minLength": 3},
            },
        },
    ],
}


def seed() -> None:
    ensure_test_suite_indexes()

    upsert_schema(
        SchemaDocumentIn(
            slug="contrato-empresarial-estres",
            name="Contrato Empresarial Estrés",
            format="json",
            description="Esquema recursivo con $defs, $ref, regex y oneOf anidado en type:object.",
            tags=["recursion", "oneOf", "regex", "tier-c", "estres"],
            schema_text=json.dumps(CONTRATO_EMPRESARIAL_SCHEMA, indent=2, ensure_ascii=False),
        )
    )
    upsert_payload(
        PayloadDocumentIn(
            slug="valido-jerarquia-dos-niveles",
            schema_slug="contrato-empresarial-estres",
            name="Válido — Jerarquía 2 niveles (ambas ramas oneOf)",
            kind="valid",
            expected_valid=True,
            expected_stage="dpda",
            notes="Raíz usa rama 'nivel' y subunidad usa rama 'agencia'.",
            payload_text=json.dumps(CONTRATO_PAYLOAD_VALIDO, indent=2, ensure_ascii=False),
        )
    )
    upsert_payload(
        PayloadDocumentIn(
            slug="invalido-multi-violacion",
            schema_slug="contrato-empresarial-estres",
            name="Inválido — Múltiples violaciones (regex, enum, minItems, min, oneOf)",
            kind="invalid",
            expected_valid=False,
            expected_stage="dpda",
            notes="Cumple ambas ramas del oneOf simultáneamente además de fallar regex y rangos.",
            payload_text=json.dumps(CONTRATO_PAYLOAD_INVALIDO, indent=2, ensure_ascii=False),
        )
    )

    upsert_schema(
        SchemaDocumentIn(
            slug="aislado-oneof-object",
            name="Aislado — oneOf + type:object (sin recursión)",
            format="json",
            description="Caso mínimo para aislar el producto síncrono ALL_OF + ONE_OF.",
            tags=["oneOf", "debug", "tier-c"],
            schema_text=json.dumps(ONEOF_AISLADO_SCHEMA, indent=2, ensure_ascii=False),
        )
    )
    upsert_payload(
        PayloadDocumentIn(
            slug="valido-rama-interno",
            schema_slug="aislado-oneof-object",
            name="Válido — Empleado interno (id_interno + nivel)",
            kind="valid",
            expected_valid=True,
            expected_stage="dpda",
            payload_text=json.dumps({"id_interno": "EMP-12345", "nivel": 5}, indent=2),
        )
    )
    upsert_payload(
        PayloadDocumentIn(
            slug="valido-rama-externo",
            schema_slug="aislado-oneof-object",
            name="Válido — Contratista externo (id_interno + agencia)",
            kind="valid",
            expected_valid=True,
            expected_stage="dpda",
            payload_text=json.dumps({"id_interno": "EMP-98765", "agencia": "AndesTech"}, indent=2),
        )
    )
    upsert_payload(
        PayloadDocumentIn(
            slug="invalido-ambas-ramas",
            schema_slug="aislado-oneof-object",
            name="Inválido — Cumple ambas ramas (viola exclusividad oneOf)",
            kind="invalid",
            expected_valid=False,
            expected_stage="dpda",
            payload_text=json.dumps(
                {"id_interno": "EMP-12345", "nivel": 5, "agencia": "AndesTech"}, indent=2
            ),
        )
    )

    print("Semilla cargada correctamente en MongoDB Atlas.")


if __name__ == "__main__":
    seed()
