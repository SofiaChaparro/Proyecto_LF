import os
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from api.models import (
    AnalyzeRequest,
    AnalyzeResponse,
    PayloadValidateRequest,
    PayloadValidateResponse,
)
from api.services.pipeline import run_compilation_pipeline, validate_payload_pipeline

app = FastAPI(
    title="Compilador DPDA - API",
    version="0.3.0",
    description="Backend modular para análisis léxico, sintáctico, semántico y validación DPDA",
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
    return {"status": "ok", "service": "dpda-schema-compiler"}


@app.post("/api/analyze", response_model=AnalyzeResponse)
def analyze_schema(req: AnalyzeRequest):
    return run_compilation_pipeline(req)

@app.post("/api/validate-payload", response_model=PayloadValidateResponse)
def validate_payload(req: PayloadValidateRequest):
    return validate_payload_pipeline(req)
