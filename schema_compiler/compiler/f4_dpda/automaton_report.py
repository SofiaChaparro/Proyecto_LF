from typing import Any

from compiler.f4_dpda.dpda_simulator import simulate_dpda
from compiler.f4_dpda.dpda_builder import DPDABuilder, WeightedDPDA
from compiler.f4_dpda.dpda_optimizer import minimize_dpda
from compiler.f1_lexical.lexer import analyze_lexical_phase
from compiler.f1_lexical.json_validation import find_duplicate_key
from compiler.f3_semantic.semantic import SchemaIR


def _check_determinism(dpda: WeightedDPDA) -> bool:
    """Verifica que no existan dos transiciones con el mismo (estado, token, key_match)."""
    seen: set[tuple[int, str, str | None]] = set()
    for t in dpda.transitions:
        sig = (t.src, t.token, t.key_match)
        if sig in seen:
            return False
        seen.add(sig)
    return True


def _serialize_dpda(dpda: WeightedDPDA) -> dict[str, Any]:
    """Convierte estados, transiciones y AFDs internos a estructuras JSON limpias."""
    nodes = [
        {
            "id": sid,
            "label": label,
            "is_initial": sid == dpda.initial_state,
            "is_accept": sid == dpda.accept_state,
        }
        for sid, label in sorted(dpda.states.items())
    ]

    edges = []
    dot_lines = [
        "digraph WeightedDPDA {",
        "  rankdir=LR;",
        '  node [shape=circle, fontname="monospace", fontsize=10];',
        f"  {dpda.accept_state} [shape=doublecircle];",
    ]

    for t in dpda.transitions:
        preds_str = [f"{p.kind}({p.operand})" for p in t.predicates]
        stack_op_name = t.stack_op.value if hasattr(t.stack_op, "value") else str(t.stack_op)

        edges.append({
            "src": t.src,
            "dst": t.dst,
            "token": t.token,
            "key_match": t.key_match,
            "consume": t.consume,
            "stack_op": stack_op_name,
            "stack_arg": str(t.stack_arg) if t.stack_arg is not None else None,
            "predicates": preds_str,
            "base_weight": t.base_weight,
        })

        lbl = f"{t.token}" + (f"[{t.key_match}]" if t.key_match else "")
        if stack_op_name != "NONE":
            lbl += f" / {stack_op_name}"
        dot_lines.append(f'  {t.src} -> {t.dst} [label="{lbl}"];')

    dot_lines.append("}")

    compiled_dfas = [
        {
            "id": idx,
            "pattern": dfa.pattern,
            "states": dfa.num_states,
            "alphabet_classes": dfa.num_classes,
        }
        for idx, dfa in enumerate(dpda.compiled_dfas)
    ]

    return {
        "nodes": nodes,
        "edges": edges,
        "compiled_dfas": compiled_dfas,
        "dot": "\n".join(dot_lines),
    }


def build_automaton_phase(root_ir: SchemaIR) -> tuple[WeightedDPDA, dict[str, Any]]:
    """Construye y minimiza el DPDA ponderado y devuelve (dpda_min, reporte_json)."""
    builder = DPDABuilder()
    dpda_raw = builder.build(root_ir)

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
        "graph": {
            "nodes": serialized["nodes"],
            "edges": serialized["edges"],
        },
        "dot": serialized["dot"],
    }
    return dpda_min, report


def _run_dpda_simulation(dpda: WeightedDPDA, tokens: list[dict]) -> tuple[bool, int, str]:
    """Ejecuta el simulador DPDA independientemente de si es función o método."""
    res = simulate_dpda(dpda, tokens)

    return bool(res[0]), int(res[1]), str(res[2])

def evaluate_payload_with_dpda(dpda: WeightedDPDA, payload_text: str) -> dict[str, Any]:
    """Tokeniza un payload JSON y lo evalúa contra el DPDA ponderado."""
    lex_res = analyze_lexical_phase(payload_text, preview_limit=10)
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

    tokens = list(lex_res["_parser_tokens"])

    # Política estricta del compilador: clave duplicada en un objeto se rechaza
    # en etapa léxica, igual que hacen los runtimes C/Rust y el validador F6.
    duplicada = find_duplicate_key(tokens)
    if duplicada is not None:
        return {
            "accepted": False,
            "tropical_weight": 1,
            "stage": "lexical",
            "message": f"Clave duplicada {duplicada['lexema']} en objeto JSON",
            "fila": duplicada.get("fila"),
            "col": duplicada.get("col"),
            "tokens_evaluated": len(tokens),
        }

    last = tokens[-1] if tokens else {"fila": 1, "col": 1}
    tokens.append({"token": "EOF", "lexema": "", "fila": last["fila"], "col": last["col"]})

    accepted, weight, msg = _run_dpda_simulation(dpda, tokens)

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
