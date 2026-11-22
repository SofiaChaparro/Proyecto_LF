"""Fase 4 (XSD): construcción/minimización del DPDA y evaluación de payloads XML."""
from typing import Any

from compiler.f1_lexical.lexer_xsd import analyze_lexical_phase_xsd
from compiler.f3_semantic.semantic_xsd import XsdSchemaIR
from compiler.f4_dpda.automaton_report import _check_determinism, _serialize_dpda
from compiler.f4_dpda.dpda_builder_xsd import XsdDPDABuilder
from compiler.f4_dpda.dpda_model import WeightedDPDA
from compiler.f4_dpda.dpda_optimizer import minimize_dpda
from compiler.f4_dpda.dpda_simulator_xsd import simulate_dpda_xsd


def build_automaton_phase_xsd(root_ir: XsdSchemaIR) -> tuple[WeightedDPDA, dict[str, Any]]:
    """Construye y minimiza el DPDA ponderado y devuelve (dpda_min, reporte_json)."""
    dpda_raw = XsdDPDABuilder().build(root_ir)

    raw_states = len(dpda_raw.states)
    raw_transitions = len(dpda_raw.transitions)
    is_deterministic = _check_determinism(dpda_raw)

    dpda_min = minimize_dpda(dpda_raw)
    serialized = _serialize_dpda(dpda_min)

    report = {
        "valid": True,
        "deterministic": is_deterministic,
        "initial_state": dpda_min.initial_state,
        "accept_state": dpda_min.accept_state,
        "metrics": {
            "states_before_min": raw_states,
            "transitions_before_min": raw_transitions,
            "states_after_min": len(dpda_min.states),
            "transitions_after_min": len(dpda_min.transitions),
            "pattern_dfas_count": len(dpda_min.compiled_dfas),
        },
        "compiled_dfas": serialized["compiled_dfas"],
        "graph": {"nodes": serialized["nodes"], "edges": serialized["edges"]},
        "dot": serialized["dot"],
    }
    return dpda_min, report


def evaluate_payload_with_xsd(dpda: WeightedDPDA, payload_text: str) -> dict[str, Any]:
    """Tokeniza un payload XML y lo evalúa contra el DPDA ponderado."""
    lex_res = analyze_lexical_phase_xsd(payload_text, preview_limit=10)
    if not lex_res["valid"]:
        err = lex_res["errors"][0]
        return {
            "accepted": False,
            "tropical_weight": 1,
            "stage": "lexical",
            "message": f"Error léxico en payload ({err['fila']}:{err['col']}): {err['mensaje']}",
            "fila": err["fila"],
            "col": err["col"],
            "tokens_evaluated": lex_res["significant_tokens"],
        }

    # Las instrucciones de proceso (<?...?>) no llevan información de validación y pueden
    # aparecer antes, después o dentro de la raíz: se descartan antes de simular el DPDA.
    tokens = [t for t in lex_res["_parser_tokens"] if t["token"] != "PI"]
    last = tokens[-1] if tokens else {"fila": 1, "col": 1}
    tokens.append({"token": "EOF", "lexema": "", "fila": last["fila"], "col": last["col"]})

    accepted, weight, msg = simulate_dpda_xsd(dpda, tokens)

    return {
        "accepted": accepted and weight == 0,
        "tropical_weight": weight,
        "stage": "dpda",
        "message": (
            "Payload conforme con el esquema (peso tropical = 0)."
            if (accepted and weight == 0)
            else f"Payload rechazado por el DPDA (violaciones acumuladas = {weight}). | {msg}"
        ),
        "fila": None,
        "col": None,
        "tokens_evaluated": len(tokens) - 1,
    }
