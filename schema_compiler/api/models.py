from typing import Any, Literal, Optional
from pydantic import BaseModel, Field


class AnalyzeRequest(BaseModel):
    mode: Literal["json", "xsd"] = "json"
    schema_text: str = Field(..., min_length=1, description="Texto crudo del esquema")


class PhaseError(BaseModel):
    phase: Literal["lexical", "syntactic", "semantic", "automaton"]
    message: str
    fila: Optional[int] = None
    col: Optional[int] = None


class LexicalErrorItem(BaseModel):
    lexema: str
    fila: int
    col: int
    longitud: int
    mensaje: str


class TokenPreviewItem(BaseModel):
    token: str
    lexema: str
    fila: int
    col: int
    repeticiones: int = 1


class LexicalResult(BaseModel):
    valid: bool
    total_tokens: int
    significant_tokens: int
    error_count: int
    errors: list[LexicalErrorItem]
    preview_tokens: list[TokenPreviewItem]

class SyntacticResult(BaseModel):
    valid: bool
    trace_steps: int
    trace: list[Any] = Field(default_factory=list)
    cst: Optional[dict[str, Any]] = None
    ast: Optional[dict[str, Any]] = None

class SemanticResult(BaseModel):
    valid: bool
    meta_schema: Optional[dict[str, Any]] = None
    symbol_table: list[dict[str, Any]] = Field(default_factory=list)
    references_and_cycles: Optional[dict[str, Any]] = None
    tier_classification: Optional[dict[str, Any]] = None
    register_map: list[dict[str, Any]] = Field(default_factory=list)

class AutomatonResult(BaseModel):
    valid: bool
    deterministic: bool
    initial_state: int
    accept_state: int
    metrics: dict[str, int]
    compiled_dfas: list[dict[str, Any]] = Field(default_factory=list)
    graph: dict[str, list[dict[str, Any]]]
    dot: str

class PayloadValidateRequest(BaseModel):
    mode: Literal["json", "xsd"] = "json"
    schema_text: str = Field(..., min_length=1)
    payload_text: str = Field(..., min_length=1)


class PayloadValidateResponse(BaseModel):
    accepted: bool
    tropical_weight: int
    stage: Literal["schema", "lexical", "dpda"]
    message: str
    fila: Optional[int] = None
    col: Optional[int] = None
    tokens_evaluated: int = 0

class AnalyzeResponse(BaseModel):
    success: bool
    unlocked_tabs: list[str] = Field(default_factory=lambda: ["esquema"])
    error: Optional[PhaseError] = None
    lexical: Optional[LexicalResult] = None
    syntactic: Optional[SyntacticResult] = None
    semantic: Optional[SemanticResult] = None
    automaton: Optional[AutomatonResult] = None


# --- Fases 5-7: compilación nativa, pruebas y comparación ---


class CompileRequest(BaseModel):
    mode: Literal["json", "xsd"] = "json"
    schema_text: Optional[str] = Field(default=None, min_length=1)
    schema_slug: Optional[str] = Field(default=None, min_length=2)
    backend: Literal["c", "rust", "python", "all"] = "c"


class NativeValidateRequest(BaseModel):
    mode: Literal["json", "xsd"] = "json"
    schema_text: Optional[str] = Field(default=None, min_length=1)
    schema_slug: Optional[str] = Field(default=None, min_length=2)
    payload_text: str = Field(..., min_length=1)
    backend: Literal["c", "rust", "python", "all"] = "c"
    chunk_size: int = Field(default=8192, ge=1, le=16 * 1024 * 1024)
    max_stack: int = Field(default=512, ge=1, le=512)
    max_bytes: int = Field(default=64 * 1024 * 1024, ge=1)
    max_micros: int = Field(default=30_000_000, ge=1)


class StreamValidateRequest(BaseModel):
    mode: Literal["json", "xsd"] = "json"
    schema_text: Optional[str] = Field(default=None, min_length=1)
    schema_slug: Optional[str] = Field(default=None, min_length=2)
    payload_text: str = Field(..., min_length=1)
    chunk_size: int = Field(default=4096, ge=1, le=16 * 1024 * 1024)
    max_stack: int = Field(default=512, ge=1, le=512)


class GenerateCodeRequest(BaseModel):
    mode: Literal["json", "xsd"] = "json"
    schema_text: Optional[str] = Field(default=None, min_length=1)
    schema_slug: Optional[str] = Field(default=None, min_length=2)
    target: Literal["c", "rust"] = "c"
    compile: bool = False


class GeneratePayloadsRequest(BaseModel):
    # `mode` ya significa modo de generación (valid|invalid|mixed); el formato del esquema va aparte.
    schema_format: Literal["json", "xsd"] = "json"
    schema_text: Optional[str] = Field(default=None, min_length=1)
    schema_slug: Optional[str] = Field(default=None, min_length=2)
    count: int = Field(default=10, ge=1, le=200)
    seed: int = 42
    mode: Literal["valid", "invalid", "mixed"] = "mixed"
    max_depth: int = Field(default=6, ge=1, le=64)


class AutomatonRequest(BaseModel):
    mode: Literal["json", "xsd"] = "json"
    schema_text: Optional[str] = Field(default=None, min_length=1)
    schema_slug: Optional[str] = Field(default=None, min_length=2)
    include_lowered_tables: bool = False


class RunTestsRequest(BaseModel):
    schema_slug: Optional[str] = None
    case_slug: Optional[str] = None
    category: Optional[Literal["A", "B", "C", "D", "E", "F"]] = None
    format: Optional[Literal["json", "xsd"]] = None
    backend: Optional[Literal["c", "rust", "python", "all"]] = None
    limit: int = Field(default=500, ge=1, le=5000)
    chunk_size: int = Field(default=8192, ge=1, le=16 * 1024 * 1024)
    max_stack: int = Field(default=512, ge=1, le=512)
    max_bytes: int = Field(default=64 * 1024 * 1024, ge=1)
    max_micros: int = Field(default=30_000_000, ge=1)


class PumpRequest(BaseModel):
    schema_slug: str = "bombeo-u-v-k-x-y-k-z"
    k: int = Field(default=16, ge=0, le=2_000_000)
    backend: Literal["c", "rust", "python", "all"] = "c"
    chunk_size: int = Field(default=8192, ge=1, le=16 * 1024 * 1024)
    max_stack: int = Field(default=512, ge=1, le=512)
    max_micros: int = Field(default=60_000_000, ge=1)
    persist_case: bool = True


class CompareRequest(BaseModel):
    mode: Literal["json", "xsd"] = "json"
    schema_text: Optional[str] = Field(default=None, min_length=1)
    schema_slug: Optional[str] = Field(default=None, min_length=2)
    payload_text: str = Field(..., min_length=1)
    chunk_size: int = Field(default=8192, ge=1, le=16 * 1024 * 1024)
    max_stack: int = Field(default=512, ge=1, le=512)
