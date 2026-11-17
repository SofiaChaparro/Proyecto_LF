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


class AnalyzeResponse(BaseModel):
    success: bool
    unlocked_tabs: list[str] = Field(default_factory=lambda: ["esquema"])
    error: Optional[PhaseError] = None
    lexical: Optional[LexicalResult] = None
    syntactic: Optional[SyntacticResult] = None
    semantic: Optional[dict[str, Any]] = None
    automaton: Optional[dict[str, Any]] = None
