from datetime import datetime, timezone
from typing import Any, Literal, Optional

from pydantic import BaseModel, Field
from pymongo import ASCENDING

from api.db import get_database


class SchemaDocumentIn(BaseModel):
    slug: str = Field(..., min_length=2, max_length=100)
    name: str = Field(..., min_length=2, max_length=150)
    format: Literal["json", "xsd"] = "json"
    description: str = ""
    tags: list[str] = Field(default_factory=list)
    schema_text: str = Field(..., min_length=1)


class PayloadDocumentIn(BaseModel):
    slug: str = Field(..., min_length=2, max_length=100)
    schema_slug: str = Field(..., min_length=2, max_length=100)
    name: str = Field(..., min_length=2, max_length=150)
    kind: Literal["valid", "invalid"]
    expected_valid: bool
    expected_stage: Literal["lexer", "parser", "semantic", "dpda"] = "dpda"
    notes: str = ""
    payload_text: str = Field(..., min_length=1)


def ensure_test_suite_indexes() -> None:
    db = get_database()
    db["schemas"].create_index([("slug", ASCENDING)], unique=True, name="idx_schemas_slug_unique")
    db["test_payloads"].create_index(
        [("schema_slug", ASCENDING), ("slug", ASCENDING)],
        unique=True,
        name="idx_payloads_schema_slug_unique",
    )


def upsert_schema(doc: SchemaDocumentIn) -> dict[str, Any]:
    db = get_database()
    now = datetime.now(timezone.utc)
    payload = doc.model_dump()
    payload["updated_at"] = now

    db["schemas"].update_one(
        {"slug": doc.slug},
        {"$set": payload, "$setOnInsert": {"created_at": now}},
        upsert=True,
    )
    saved = db["schemas"].find_one({"slug": doc.slug}, {"_id": 0})
    return saved or payload


def upsert_payload(doc: PayloadDocumentIn) -> dict[str, Any]:
    db = get_database()
    schema_exists = db["schemas"].find_one({"slug": doc.schema_slug}, {"_id": 1})
    if not schema_exists:
        raise ValueError(f"El esquema padre '{doc.schema_slug}' no existe en la colección 'schemas'")

    now = datetime.now(timezone.utc)
    payload = doc.model_dump()
    payload["updated_at"] = now

    db["test_payloads"].update_one(
        {"schema_slug": doc.schema_slug, "slug": doc.slug},
        {"$set": payload, "$setOnInsert": {"created_at": now}},
        upsert=True,
    )
    saved = db["test_payloads"].find_one(
        {"schema_slug": doc.schema_slug, "slug": doc.slug},
        {"_id": 0},
    )
    return saved or payload


def list_test_suites(fmt: Optional[str] = None) -> list[dict[str, Any]]:
    """Retorna todos los esquemas con sus payloads válidos e inválidos ya enlazados."""
    db = get_database()
    query: dict[str, Any] = {}
    if fmt in ("json", "xsd"):
        query["format"] = fmt

    schemas = list(db["schemas"].find(query, {"_id": 0}).sort("name", ASCENDING))
    all_payloads = list(
        db["test_payloads"].find({}, {"_id": 0}).sort([("kind", -1), ("name", ASCENDING)])
    )

    by_schema: dict[str, list[dict[str, Any]]] = {}
    for p in all_payloads:
        by_schema.setdefault(p["schema_slug"], []).append(p)

    for s in schemas:
        s["payloads"] = by_schema.get(s["slug"], [])

    return schemas
