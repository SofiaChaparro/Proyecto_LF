from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Optional

from compiler.f4_dpda.regex_afd import StaticDFA

FIRST_VALUE_TOKENS = ("LBRACE", "LBRACKET", "STRING", "NUMBER", "TRUE", "FALSE", "NULL")

# Límites de seguridad contra explosión de estados y desbordamiento de pila
MAX_BRANCHES = 8
MAX_COMBINATOR_DEPTH = 8
MAX_DPDA_STATES = 4096
MAX_RUNTIME_STACK_DEPTH = 512


class DPDACompilationError(ValueError):
    """Error controlado durante la construcción composicional o producto del DPDA."""


class StackOp(Enum):
    NONE = "NONE"
    PUSH = "PUSH"
    POP = "POP"
    UPDATE_MASK = "UPDATE_MASK"
    INC_AND_PUSH = "INC_AND_PUSH"
    RECORD_KEY = "RECORD_KEY"


@dataclass(frozen=True)
class Predicate:
    kind: str
    operand: Any
    cost: int
    comb_id: int = -1                # ID único de la instancia de combinador (>= 0 si pertenece a uno)
    branch_idx: int = -1             # Índice de rama dentro de comb_id
    parent_comb_id: int = -1         # Combinador padre al que propaga su veredicto (si está anidado)
    parent_branch_idx: int = -1      # Rama del combinador padre
    violation_weight: int = 1


@dataclass
class Transition:
    src: int
    token: str
    key_match: Optional[str] = None
    consume: bool = True
    predicates: list[Predicate] = field(default_factory=list)
    dst: int = -1
    stack_op: StackOp = StackOp.NONE
    stack_arg: Any = None
    base_weight: int = 0
    kill_by_comb: dict[int, int] = field(default_factory=dict)  # {comb_id: bitmask_ramas_muertas}


@dataclass
class WeightedDPDA:
    states: dict[int, str]
    initial_state: int
    accept_state: int
    transitions: list[Transition]
    pointer_to_entry: dict[str, int] = field(default_factory=dict)
    compiled_dfas: list[StaticDFA] = field(default_factory=list)

    def summary(self) -> str:
        return (
            f"WeightedDPDA(estados={len(self.states)}, "
            f"transiciones={len(self.transitions)}, "
            f"afds_pattern={len(self.compiled_dfas)}, "
            f"q0={self.initial_state}, F={{{self.accept_state}}})"
        )

    def to_dict(self) -> dict:
        """Serialización JSON para el visualizador web y generación de código (Fase 5)."""
        return {
            "initial_state": self.initial_state,
            "accept_state": self.accept_state,
            "states": [{"id": sid, "label": lbl} for sid, lbl in sorted(self.states.items())],
            "transitions": [
                {
                    "src": t.src,
                    "token": t.token,
                    "key_match": t.key_match,
                    "consume": t.consume,
                    "dst": t.dst,
                    "stack_op": t.stack_op.value,
                    "stack_arg": t.stack_arg,
                    "base_weight": t.base_weight,
                    "kill_by_comb": {str(k): v for k, v in t.kill_by_comb.items()},
                    "predicates": [
                        {
                            "kind": p.kind,
                            "cost": p.cost,
                            "comb_id": p.comb_id,
                            "branch": p.branch_idx,
                        }
                        for p in t.predicates
                    ],
                }
                for t in self.transitions
            ],
        }

    def to_dot(self) -> str:
        """Exporta el autómata en formato Graphviz DOT."""
        lines = [
            "digraph WeightedDPDA {",
            "  rankdir=LR;",
            '  node [shape=circle, fontname="monospace", fontsize=10];',
            f'  {self.accept_state} [shape=doublecircle, color=green4, label="{self.states[self.accept_state]}"];',
            f'  __start [shape=point]; __start -> {self.initial_state};',
        ]
        for sid, lbl in sorted(self.states.items()):
            if sid != self.accept_state:
                lines.append(f'  {sid} [label="{lbl}"];')

        for t in self.transitions:
            if t.stack_op == StackOp.POP:
                continue
            lbl = t.token if t.key_match is None else f"{t.token}({t.key_match})"
            if t.stack_op != StackOp.NONE:
                lbl += f" / {t.stack_op.value}"
            if t.predicates:
                lbl += f" [{','.join(p.kind for p in t.predicates)}]"
            lines.append(f'  {t.src} -> {t.dst} [label="{lbl}"];')
        lines.append("}")
        return "\n".join(lines)
