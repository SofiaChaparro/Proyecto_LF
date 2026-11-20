"""Persistencia NoSQL de casos, ejecuciones y métricas (MongoDB Atlas).

Colecciones:
  - schemas       (existente) esquema fuente
  - test_payloads (existente) payloads enlazados del catálogo previo
  - test_cases    casos A-F con expectativa, backend, semilla y k
  - test_runs     resultado obtenido + métricas reales/estimadas/no disponibles
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Literal, Optional
from uuid import uuid4

from pydantic import BaseModel, Field
from pymongo import ASCENDING, DESCENDING

from api.db import get_database

Category = Literal["A", "B", "C", "D", "E", "F"]
CaseKind = Literal["valid", "invalid", "malformed", "unsupported", "pump", "extreme"]
Backend = Literal["c", "rust", "python", "all"]
RunStatus = Literal["passed", "failed", "unsupported", "resource-limit", "error"]


class TestCaseIn(BaseModel):
    slug: str = Field(..., min_length=2, max_length=120)
    schema_slug: str = Field(..., min_length=2, max_length=120)
    name: str = Field(..., min_length=2, max_length=200)
    category: Category
    format: Literal["json", "xsd"] = "json"
    backend: Backend = "c"
    kind: CaseKind = "valid"
    expected_valid: bool
    expected_stage: Literal["lexer", "parser", "semantic", "dpda", "unsupported", "resource"] = "dpda"
    payload_text: str = Field(..., min_length=1)
    seed: int = 42
    k: int = 1
    tags: list[str] = Field(default_factory=list)
    notes: str = ""


class TestCaseOut(TestCaseIn):
    created_at: Optional[datetime] = None
    updated_at: Optional[datetime] = None


class RunRecordIn(BaseModel):
    run_id: str = Field(default_factory=lambda: uuid4().hex)
    case_slug: str
    schema_slug: str
    name: str = ""
    category: Category
    format: Literal["json", "xsd"] = "json"
    backend: Backend
    status: RunStatus
    expected_valid: bool
    actual_accepted: bool
    expected_stage: str = "dpda"
    actual_stage: str = ""
    seed: int = 42
    k: int = 1
    payload_bytes: int = 0
    message: str = ""
    expected: dict[str, Any] = Field(default_factory=dict)
    actual: dict[str, Any] = Field(default_factory=dict)
    metrics: dict[str, Any] = Field(default_factory=dict)
    duration_ns: int = 0
    started_at: Optional[datetime] = None
    finished_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))


def ensure_case_indexes() -> None:
    db = get_database()
    db["test_cases"].create_index(
        [("schema_slug", ASCENDING), ("slug", ASCENDING)],
        unique=True,
        name="idx_test_cases_schema_slug_unique",
    )
    db["test_cases"].create_index(
        [("category", ASCENDING), ("format", ASCENDING), ("backend", ASCENDING)],
        name="idx_test_cases_filters",
    )
    db["test_runs"].create_index([("run_id", ASCENDING)], unique=True, name="idx_test_runs_run_id")
    db["test_runs"].create_index(
        [("schema_slug", ASCENDING), ("case_slug", ASCENDING), ("finished_at", DESCENDING)],
        name="idx_test_runs_case_time",
    )
    db["test_runs"].create_index(
        [("category", ASCENDING), ("status", ASCENDING), ("finished_at", DESCENDING)],
        name="idx_test_runs_summary",
    )


def upsert_case(doc: TestCaseIn) -> dict[str, Any]:
    db = get_database()
    now = datetime.now(timezone.utc)
    payload = doc.model_dump()
    payload["updated_at"] = now
    db["test_cases"].update_one(
        {"schema_slug": doc.schema_slug, "slug": doc.slug},
        {"$set": payload, "$setOnInsert": {"created_at": now}},
        upsert=True,
    )
    saved = db["test_cases"].find_one(
        {"schema_slug": doc.schema_slug, "slug": doc.slug}, {"_id": 0}
    )
    return saved or payload


def get_case(schema_slug: str, slug: str) -> Optional[dict[str, Any]]:
    return get_database()["test_cases"].find_one(
        {"schema_slug": schema_slug, "slug": slug}, {"_id": 0}
    )


def list_cases(
    *,
    schema_slug: Optional[str] = None,
    category: Optional[str] = None,
    format: Optional[str] = None,
    backend: Optional[str] = None,
    limit: int = 500,
) -> list[dict[str, Any]]:
    query: dict[str, Any] = {}
    if schema_slug:
        query["schema_slug"] = schema_slug
    if category:
        query["category"] = category
    if format in ("json", "xsd"):
        query["format"] = format
    if backend:
        query["backend"] = backend
    cursor = (
        get_database()["test_cases"]
        .find(query, {"_id": 0})
        .sort([("category", ASCENDING), ("name", ASCENDING)])
        .limit(max(1, min(limit, 5000)))
    )
    return list(cursor)


def delete_case(schema_slug: str, slug: str) -> bool:
    result = get_database()["test_cases"].delete_one({"schema_slug": schema_slug, "slug": slug})
    return bool(result.deleted_count)


def persist_run(record: RunRecordIn | dict[str, Any]) -> dict[str, Any]:
    db = get_database()
    payload = record.model_dump() if isinstance(record, RunRecordIn) else dict(record)
    payload.setdefault("run_id", uuid4().hex)
    payload.setdefault("finished_at", datetime.now(timezone.utc))
    db["test_runs"].insert_one(payload)
    saved = db["test_runs"].find_one({"run_id": payload["run_id"]}, {"_id": 0})
    return saved or payload


def list_runs(
    *,
    schema_slug: Optional[str] = None,
    case_slug: Optional[str] = None,
    category: Optional[str] = None,
    status: Optional[str] = None,
    backend: Optional[str] = None,
    limit: int = 100,
) -> list[dict[str, Any]]:
    query: dict[str, Any] = {}
    if schema_slug:
        query["schema_slug"] = schema_slug
    if case_slug:
        query["case_slug"] = case_slug
    if category:
        query["category"] = category
    if status:
        query["status"] = status
    if backend:
        query["backend"] = backend
    cursor = (
        get_database()["test_runs"]
        .find(query, {"_id": 0})
        .sort("finished_at", DESCENDING)
        .limit(max(1, min(limit, 5000)))
    )
    return list(cursor)


def summarize_runs(*, schema_slug: Optional[str] = None) -> dict[str, Any]:
    query: dict[str, Any] = {}
    if schema_slug:
        query["schema_slug"] = schema_slug
    pipeline = [
        {"$match": query},
        {
            "$group": {
                "_id": {"category": "$category", "status": "$status", "backend": "$backend"},
                "count": {"$sum": 1},
                "avg_elapsed_ns": {"$avg": "$metrics.elapsed_ns"},
                "avg_ns_per_byte": {"$avg": "$metrics.ns_per_byte"},
                "max_stack": {"$max": "$metrics.max_stack"},
            }
        },
        {"$sort": {"_id.category": 1, "_id.status": 1}},
    ]
    rows = list(get_database()["test_runs"].aggregate(pipeline))
    total = sum(int(r.get("count", 0)) for r in rows)
    by_status: dict[str, int] = {}
    by_category: dict[str, int] = {}
    by_backend: dict[str, int] = {}
    for row in rows:
        key = row.get("_id", {})
        count = int(row.get("count", 0))
        by_status[key.get("status", "unknown")] = by_status.get(key.get("status", "unknown"), 0) + count
        by_category[key.get("category", "?" )] = by_category.get(key.get("category", "?"), 0) + count
        by_backend[key.get("backend", "?")] = by_backend.get(key.get("backend", "?"), 0) + count
    return {
        "total": total,
        "by_status": by_status,
        "by_category": by_category,
        "by_backend": by_backend,
        "rows": rows,
    }


def get_schema(slug: str) -> Optional[dict[str, Any]]:
    return get_database()["schemas"].find_one({"slug": slug}, {"_id": 0})


def list_schemas(format: Optional[str] = None) -> list[dict[str, Any]]:
    query: dict[str, Any] = {}
    if format in ("json", "xsd"):
        query["format"] = format
    return list(get_database()["schemas"].find(query, {"_id": 0}).sort("name", ASCENDING))


__all__ = [
    "Backend",
    "Category",
    "RunRecordIn",
    "TestCaseIn",
    "TestCaseOut",
    "delete_case",
    "ensure_case_indexes",
    "get_case",
    "get_schema",
    "list_cases",
    "list_runs",
    "list_schemas",
    "persist_run",
    "summarize_runs",
    "upsert_case",
]
