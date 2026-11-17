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
