import os
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from api.models import AnalyzeRequest, AnalyzeResponse, LexicalResult, PhaseError
from compiler.lexer import analyze_lexical_phase

app = FastAPI(
    title="Compilador DPDA - API",
    version="0.1.0",
    description="Backend para análisis léxico, sintáctico, semántico y validación DPDA",
)

# LOCAL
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
    """Endpoint de verificación para monitoreo en local y en nube."""
    return {"status": "ok", "service": "dpda-schema-compiler"}


@app.post("/api/analyze", response_model=AnalyzeResponse)
def analyze_schema(req: AnalyzeRequest):
    if req.mode == "xsd":
        return AnalyzeResponse(
            success=False,
            unlocked_tabs=["esquema"],
            error=PhaseError(
                phase="lexical",
                message="El modo XSD se conectará en una iteración posterior. Usa modo JSON.",
            ),
        )

    # === FASE 1: ANÁLISIS LÉXICO ===
    raw_lex = analyze_lexical_phase(req.schema_text, preview_limit=20)
    # Extraemos los tokens limpios que usaremos cuando conectemos la Fase 2
    _parser_tokens = raw_lex.pop("_parser_tokens", [])

    lexical_result = LexicalResult(**raw_lex)

    if not lexical_result.valid:
        primer_error = lexical_result.errors[0]
        return AnalyzeResponse(
            success=False,
            # Desbloqueamos 'lexico' para mostrar el reporte de errores en rojo,
            # pero mantenemos bloqueado 'sintactico'
            unlocked_tabs=["esquema", "lexico"],
            error=PhaseError(
                phase="lexical",
                message=f"Se encontraron {lexical_result.error_count} error(es) léxico(s).",
                fila=primer_error.fila,
                col=primer_error.col,
            ),
            lexical=lexical_result,
        )

    # Si la Fase 1 es válida, habilitamos la pestaña de Análisis Léxico (y dejamos lista Sintáctico)
    return AnalyzeResponse(
        success=True,
        unlocked_tabs=["esquema", "lexico", "sintactico"],
        lexical=lexical_result,
    )
