from contextlib import asynccontextmanager
import os
from typing import Optional

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware

from api.db import close_mongo_client, ping_database
from api.models import (
    AnalyzeRequest,
    AnalyzeResponse,
    PayloadValidateRequest,
    PayloadValidateResponse,
)
from api.repositories.test_suite_repo import (
    PayloadDocumentIn,
    SchemaDocumentIn,
    ensure_test_suite_indexes,
    list_test_suites,
    upsert_payload,
    upsert_schema,
)
from api.services.pipeline import run_compilation_pipeline, validate_payload_pipeline


@asynccontextmanager
async def lifespan(app: FastAPI):
    ok, detail = ping_database()
    print(f"[MongoDB Atlas] {'OK' if ok else 'WARN'}: {detail}")
    if ok:
        ensure_test_suite_indexes()
    yield
    close_mongo_client()

app = FastAPI(
    title="Compilador DPDA - API",
    version="0.5.0",
    description="Backend modular para análisis léxico, sintáctico, semántico y validación por DPDA",
    lifespan=lifespan,
)

allowed_origins = os.getenv("CORS_ORIGINS", "*").split(",")

app.add_middleware(
    CORSMiddleware,
    allow_origins=allowed_origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

@app.get("/api/health")
def health_check():
    db_ok, db_msg = ping_database()
    return {
        "status": "ok",
        "service": "dpda-schema-compiler",
        "database": {"connected": db_ok, "detail": db_msg},
    }


@app.post("/api/analyze", response_model=AnalyzeResponse)
def analyze_schema(req: AnalyzeRequest):
    return run_compilation_pipeline(req)


@app.post("/api/validate-payload", response_model=PayloadValidateResponse)
def validate_payload(req: PayloadValidateRequest):
    return validate_payload_pipeline(req)

@app.get("/api/test-suites")
def get_test_suites(format: Optional[str] = None):
    return {"suites": list_test_suites(fmt=format)}


@app.post("/api/test-suites/schemas")
def create_or_update_schema(doc: SchemaDocumentIn):
    return upsert_schema(doc)


@app.post("/api/test-suites/payloads")
def create_or_update_payload(doc: PayloadDocumentIn):
    try:
        return upsert_payload(doc)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
