from functools import lru_cache

from api.models import (
    AnalyzeRequest,
    AnalyzeResponse,
    AutomatonResult,
    LexicalResult,
    PayloadValidateRequest,
    PayloadValidateResponse,
    PhaseError,
    SemanticResult,
    SyntacticResult,
)
from compiler.f4_dpda.automaton_report import build_automaton_phase, evaluate_payload_with_dpda
from compiler.f4_dpda.dpda_builder import WeightedDPDA
from compiler.f1_lexical.lexer import analyze_lexical_phase
from compiler.f3_semantic.semantic_report import analyze_semantic_phase
from compiler.f2_syntactic.syntatic_report import analyze_syntactic_phase


@lru_cache(maxsize=32)
def _compile_cached_dpda(schema_text: str) -> WeightedDPDA:
    """Compila y cachea el DPDA por texto de esquema para validaciones instantáneas."""
    lex = analyze_lexical_phase(schema_text)
    if not lex["valid"]:
        raise ValueError("El esquema contiene errores léxicos.")
    syn = analyze_syntactic_phase(lex["_parser_tokens"])
    if not syn["valid"]:
        raise ValueError("El esquema contiene errores sintácticos.")
    sem = analyze_semantic_phase(syn["_ast_root"])
    if not sem["valid"]:
        raise ValueError("El esquema contiene errores semánticos.")

    dpda_min, _ = build_automaton_phase(sem["_root_ir"])
    return dpda_min


def run_compilation_pipeline(req: AnalyzeRequest) -> AnalyzeResponse:
    if req.mode == "xsd":
        return AnalyzeResponse(
            success=False,
            unlocked_tabs=["esquema"],
            error=PhaseError(
                phase="lexical",
                message="El modo XSD se conectará en una iteración posterior. Usa modo JSON.",
            ),
        )

    # --- FASE 1: ANÁLISIS LÉXICO ---
    raw_lex = analyze_lexical_phase(req.schema_text, preview_limit=20)
    parser_tokens = raw_lex.pop("_parser_tokens", [])
    lexical_result = LexicalResult(**raw_lex)

    if not lexical_result.valid:
        primer_err = lexical_result.errors[0]
        return AnalyzeResponse(
            success=False,
            unlocked_tabs=["esquema", "lexico"],
            error=PhaseError(
                phase="lexical",
                message=f"Se encontraron {lexical_result.error_count} error(es) léxico(s).",
                fila=primer_err.fila,
                col=primer_err.col,
            ),
            lexical=lexical_result,
        )

    # --- FASE 2: ANÁLISIS SINTÁCTICO LL(1) ---
    raw_syn = analyze_syntactic_phase(parser_tokens)
    ast_root = raw_syn.pop("_ast_root", None)
    syn_err = raw_syn.pop("error", None)
    syntactic_result = SyntacticResult(**raw_syn)

    if not syntactic_result.valid:
        return AnalyzeResponse(
            success=False,
            unlocked_tabs=["esquema", "lexico", "sintactico"],
            error=PhaseError(
                phase="syntactic",
                message=syn_err["message"] if syn_err else "Error sintáctico en la estructura JSON.",
                fila=syn_err["fila"] if syn_err else None,
                col=syn_err["col"] if syn_err else None,
            ),
            lexical=lexical_result,
            syntactic=syntactic_result,
        )

    # --- FASE 3: ANÁLISIS SEMÁNTICO ---
    raw_sem = analyze_semantic_phase(ast_root)
    root_ir = raw_sem.pop("_root_ir", None)
    sem_err = raw_sem.pop("error", None)
    semantic_result = SemanticResult(**raw_sem)

    if not semantic_result.valid:
        return AnalyzeResponse(
            success=False,
            unlocked_tabs=["esquema", "lexico", "sintactico", "semantico"],
            error=PhaseError(
                phase="semantic",
                message=sem_err["message"] if sem_err else "Error semántico en el esquema.",
                fila=sem_err["fila"] if sem_err and sem_err["fila"] > 0 else None,
                col=sem_err["col"] if sem_err and sem_err["col"] > 0 else None,
            ),
            lexical=lexical_result,
            syntactic=syntactic_result,
            semantic=semantic_result,
        )

    # --- FASE 4: CONSTRUCCIÓN DEL DPDA PONDERADO ---
    _, raw_dpda = build_automaton_phase(root_ir)
    automaton_result = AutomatonResult(**raw_dpda)

    return AnalyzeResponse(
        success=True,
        unlocked_tabs=["esquema", "lexico", "sintactico", "semantico", "payload"],
        lexical=lexical_result,
        syntactic=syntactic_result,
        semantic=semantic_result,
        automaton=automaton_result,
    )


def validate_payload_pipeline(req: PayloadValidateRequest) -> PayloadValidateResponse:
    try:
        dpda_min = _compile_cached_dpda(req.schema_text)
    except ValueError as exc:
        return PayloadValidateResponse(
            accepted=False,
            tropical_weight=1,
            stage="schema",
            message=str(exc),
        )

    res = evaluate_payload_with_dpda(dpda_min, req.payload_text)
    return PayloadValidateResponse(**res)
