from copy import copy
from dataclasses import dataclass, field
from enum import Enum
import json
from typing import Any, Optional

from compiler.regex_afd import StaticDFA, compile_regex_to_dfa
from compiler.semantic import SchemaIR, TierADirect, TierBRegisters, TierCComplex


FIRST_VALUE_TOKENS = ("LBRACE", "LBRACKET", "STRING", "NUMBER", "TRUE", "FALSE", "NULL")
MAX_BRANCHES = 8  # Límite acotado de ramas por combinador (cero asignación dinámica)


class StackOp(Enum):
    NONE = "NONE"
    PUSH = "PUSH"
    POP = "POP"
    UPDATE_MASK = "UPDATE_MASK"
    INC_AND_PUSH = "INC_AND_PUSH"


@dataclass(frozen=True)
class Predicate:
    kind: str
    operand: Any
    cost: int
    branch_idx: int = -1             # >= 0 si pertenece a la rama i de un combinador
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
    kill_branch_mask: int = 0        # Bits de ramas que murieron estructuralmente en esta transición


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
        """Serialización JSON para el visualizador web (Fase 7) y codegen (Fase 5)."""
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
                    "predicates": [
                        {"kind": p.kind, "cost": p.cost, "branch": p.branch_idx}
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
            dst = "POP" if t.stack_op == StackOp.POP else str(t.dst)
            if dst == "POP":
                continue
            lbl = t.token if t.key_match is None else f'{t.token}({t.key_match})'
            if t.stack_op != StackOp.NONE:
                lbl += f" / {t.stack_op.value}"
            if t.predicates:
                lbl += f" [{','.join(p.kind for p in t.predicates)}]"
            lines.append(f'  {t.src} -> {dst} [label="{lbl}"];')
        lines.append("}")
        return "\n".join(lines)


def _infer_token_for_python_value(val: Any) -> str:
    if val is None:
        return "NULL"
    if isinstance(val, bool):
        return "TRUE" if val else "FALSE"
    if isinstance(val, (int, float)):
        return "NUMBER"
    if isinstance(val, str):
        return "STRING"
    if isinstance(val, list):
        return "LBRACKET"
    if isinstance(val, dict):
        return "LBRACE"
    return "NULL"


class DPDABuilder:
    def __init__(self):
        self._next_id = 0
        self.states: dict[int, str] = {}
        self.transitions: list[Transition] = []
        self.compiled_entries: dict[str, int] = {}
        self.compiled_dfas: list[StaticDFA] = []
        self.accept_state = self._new_state("S_ACCEPT")
        self.skip_any_entry = self._build_skip_any_value()

    def _new_state(self, label: str) -> int:
        sid = self._next_id
        self._next_id += 1
        self.states[sid] = f"q{sid}:{label}"
        return sid

    def _register_dfa(self, pattern: str) -> int:
        for idx, existing in enumerate(self.compiled_dfas):
            if existing.pattern == pattern:
                return idx
        dfa = compile_regex_to_dfa(pattern)
        self.compiled_dfas.append(dfa)
        return len(self.compiled_dfas) - 1

    def _add_trans(
        self,
        src: int,
        token: str,
        dst: int = -1,
        *,
        key_match: Optional[str] = None,
        consume: bool = True,
        predicates: Optional[list[Predicate]] = None,
        stack_op: StackOp = StackOp.NONE,
        stack_arg: Any = None,
        base_weight: int = 0,
        kill_branch_mask: int = 0,
    ):
        preds = sorted(predicates or [], key=lambda p: p.cost)
        self.transitions.append(
            Transition(
                src=src,
                token=token,
                key_match=key_match,
                consume=consume,
                predicates=preds,
                dst=dst,
                stack_op=stack_op,
                stack_arg=stack_arg,
                base_weight=base_weight,
                kill_branch_mask=kill_branch_mask,
            )
        )

    def _build_skip_any_value(self) -> int:
        q_val = self._new_state("SKIP_VAL")
        q_obj_first = self._new_state("SKIP_OBJ_FIRST")
        q_obj_colon = self._new_state("SKIP_OBJ_COLON")
        q_obj_after = self._new_state("SKIP_OBJ_AFTER")
        q_obj_key = self._new_state("SKIP_OBJ_KEY")
        q_arr_first = self._new_state("SKIP_ARR_FIRST")
        q_arr_after = self._new_state("SKIP_ARR_AFTER")
        q_arr_next = self._new_state("SKIP_ARR_NEXT")

        for tok in ("STRING", "NUMBER", "TRUE", "FALSE", "NULL"):
            self._add_trans(q_val, tok, stack_op=StackOp.POP)

        self._add_trans(q_val, "LBRACE", q_obj_first)
        self._add_trans(q_obj_first, "RBRACE", stack_op=StackOp.POP)
        self._add_trans(q_obj_first, "STRING", q_obj_colon)
        self._add_trans(q_obj_colon, "COLON", q_val, stack_op=StackOp.PUSH, stack_arg=q_obj_after)
        self._add_trans(q_obj_after, "COMMA", q_obj_key)
        self._add_trans(q_obj_after, "RBRACE", stack_op=StackOp.POP)
        self._add_trans(q_obj_key, "STRING", q_obj_colon)

        self._add_trans(q_val, "LBRACKET", q_arr_first)
        self._add_trans(q_arr_first, "RBRACKET", stack_op=StackOp.POP)
        for tok in FIRST_VALUE_TOKENS:
            self._add_trans(
                q_arr_first, tok, q_val, consume=False, stack_op=StackOp.PUSH, stack_arg=q_arr_after
            )
        self._add_trans(q_arr_after, "COMMA", q_arr_next)
        self._add_trans(q_arr_after, "RBRACKET", stack_op=StackOp.POP)
        for tok in FIRST_VALUE_TOKENS:
            self._add_trans(
                q_arr_next, tok, q_val, consume=False, stack_op=StackOp.PUSH, stack_arg=q_arr_after
            )

        return q_val

    def build(self, root_ir: SchemaIR) -> WeightedDPDA:
        q0 = self.compile_node(root_ir)
        self._add_trans(self.accept_state, "EOF", self.accept_state)
        return WeightedDPDA(
            states=self.states,
            initial_state=q0,
            accept_state=self.accept_state,
            transitions=self.transitions,
            pointer_to_entry=dict(self.compiled_entries),
            compiled_dfas=list(self.compiled_dfas),
        )

    def compile_node(self, ir: SchemaIR) -> int:
        if ir.ref_target is not None:
            return self.compile_node(ir.ref_target)

        if ir.pointer in self.compiled_entries:
            return self.compiled_entries[ir.pointer]

        if ir.boolean_schema is True:
            self.compiled_entries[ir.pointer] = self.skip_any_entry
            return self.skip_any_entry
        if ir.boolean_schema is False:
            q_fail = self._new_state(f"{ir.pointer}:FALSE")
            self.compiled_entries[ir.pointer] = q_fail
            for tok in FIRST_VALUE_TOKENS:
                self._add_trans(q_fail, tok, self.skip_any_entry, consume=False, base_weight=1)
            return q_fail

        # Tier C: Combinadores lógicos (allOf, anyOf, oneOf) -> Producto síncrono
        if ir.tier_c.all_of or ir.tier_c.any_of or ir.tier_c.one_of:
            return self._compile_combinator(ir)

        allowed = ir.tier_a.allowed_types
        has_const, const_val = ir.tier_a.const_value
        enum_vals = ir.tier_a.enum_values

        has_obj_structure = bool(
            ir.tier_a.properties
            or ir.tier_b.required_mask_map
            or ir.tier_a.additional_properties is not True
            or ir.tier_b.min_properties is not None
            or ir.tier_b.max_properties is not None
        )
        has_arr_structure = bool(
            ir.tier_a.items is not None
            or ir.tier_b.min_items is not None
            or ir.tier_b.max_items is not None
            or ir.tier_c.unique_items
        )

        if allowed == {"object"} or (allowed is None and has_obj_structure):
            return self._compile_object(ir)
        if allowed == {"array"} or (allowed is None and has_arr_structure):
            return self._compile_array(ir)

        # Inferir tokens permitidos si hay const o enum sin "type" explícito
        inferred_tokens: Optional[set[str]] = None
        if has_const:
            inferred_tokens = {_infer_token_for_python_value(const_val)}
        elif enum_vals is not None:
            inferred_tokens = {_infer_token_for_python_value(v) for v in enum_vals}

        if allowed is not None or inferred_tokens is not None:
            return self._compile_primitive(ir, allowed, inferred_tokens)

        # Nodo con restricciones solo de pattern / límites sin 'type'
        if ir.tier_c.pattern is not None or ir.tier_a.min_length is not None or ir.tier_a.max_length is not None:
            return self._compile_primitive(ir, {"string"}, None)

        self.compiled_entries[ir.pointer] = self.skip_any_entry
        return self.skip_any_entry

    def _compile_object(self, ir: SchemaIR) -> int:
        q_open = self._new_state(f"{ir.pointer}:OBJ_OPEN")
        self.compiled_entries[ir.pointer] = q_open

        q_first_key = self._new_state(f"{ir.pointer}:OBJ_FIRST_KEY")
        q_next_key = self._new_state(f"{ir.pointer}:OBJ_NEXT_KEY")
        q_after_val = self._new_state(f"{ir.pointer}:OBJ_AFTER_VAL")

        close_preds: list[Predicate] = []
        if ir.tier_b.required_target_mask > 0:
            close_preds.append(Predicate("REQ_MASK", ir.tier_b.required_target_mask, cost=1))
        if ir.tier_b.min_properties is not None:
            close_preds.append(Predicate("MIN_PROPS", ir.tier_b.min_properties, cost=1))
        if ir.tier_b.max_properties is not None:
            close_preds.append(Predicate("MAX_PROPS", ir.tier_b.max_properties, cost=1))

        self._add_trans(q_open, "LBRACE", q_first_key)
        self._add_trans(q_first_key, "RBRACE", predicates=close_preds, stack_op=StackOp.POP)
        self._add_trans(q_after_val, "RBRACE", predicates=close_preds, stack_op=StackOp.POP)
        self._add_trans(q_after_val, "COMMA", q_next_key)

        for prop_name, prop_ir in ir.tier_a.properties.items():
            prop_entry = self.compile_node(prop_ir)
            q_colon = self._new_state(f"{ir.pointer}:COLON_{prop_name}")

            bit = ir.tier_b.required_mask_map.get(prop_name, 0)
            op = StackOp.UPDATE_MASK if bit > 0 else StackOp.NONE

            for key_state in (q_first_key, q_next_key):
                self._add_trans(
                    key_state, "STRING", q_colon, key_match=prop_name, stack_op=op, stack_arg=bit
                )

            self._add_trans(
                q_colon, "COLON", prop_entry, stack_op=StackOp.PUSH, stack_arg=q_after_val
            )

        add_props = ir.tier_a.additional_properties
        q_colon_extra = self._new_state(f"{ir.pointer}:COLON_EXTRA")
        extra_weight = 1 if add_props is False else 0
        extra_entry = (
            self.compile_node(add_props)
            if isinstance(add_props, SchemaIR)
            else self.skip_any_entry
        )

        for key_state in (q_first_key, q_next_key):
            self._add_trans(
                key_state, "STRING", q_colon_extra, key_match=None, base_weight=extra_weight
            )
        self._add_trans(
            q_colon_extra, "COLON", extra_entry, stack_op=StackOp.PUSH, stack_arg=q_after_val
        )

        return q_open

    def _compile_array(self, ir: SchemaIR) -> int:
        q_open = self._new_state(f"{ir.pointer}:ARR_OPEN")
        self.compiled_entries[ir.pointer] = q_open

        q_first_item = self._new_state(f"{ir.pointer}:ARR_FIRST")
        q_next_item = self._new_state(f"{ir.pointer}:ARR_NEXT")
        q_after_item = self._new_state(f"{ir.pointer}:ARR_AFTER")

        item_entry = (
            self.compile_node(ir.tier_a.items)
            if ir.tier_a.items is not None
            else self.skip_any_entry
        )

        close_preds: list[Predicate] = []
        if ir.tier_b.min_items is not None:
            close_preds.append(Predicate("MIN_ITEMS", ir.tier_b.min_items, cost=1))
        if ir.tier_b.max_items is not None:
            close_preds.append(Predicate("MAX_ITEMS", ir.tier_b.max_items, cost=1))
        if ir.tier_c.unique_items:
            close_preds.append(Predicate("UNIQUE_ITEMS", True, cost=50))

        self._add_trans(q_open, "LBRACKET", q_first_item)
        self._add_trans(q_first_item, "RBRACKET", predicates=close_preds, stack_op=StackOp.POP)
        self._add_trans(q_after_item, "RBRACKET", predicates=close_preds, stack_op=StackOp.POP)
        self._add_trans(q_after_item, "COMMA", q_next_item)

        for item_wait_state in (q_first_item, q_next_item):
            for tok in FIRST_VALUE_TOKENS:
                self._add_trans(
                    item_wait_state,
                    tok,
                    item_entry,
                    consume=False,
                    stack_op=StackOp.INC_AND_PUSH,
                    stack_arg=q_after_item,
                )

        return q_open

    def _compile_primitive(
        self,
        ir: SchemaIR,
        allowed: Optional[set[str]],
        inferred_tokens: Optional[set[str]],
    ) -> int:
        q_val = self._new_state(f"{ir.pointer}:VAL")
        self.compiled_entries[ir.pointer] = q_val

        has_const, const_val = ir.tier_a.const_value
        enum_vals = ir.tier_a.enum_values

        def common_value_preds(tok_name: str) -> list[Predicate]:
            res = []
            if has_const:
                res.append(Predicate("CONST", const_val, cost=3))
            if enum_vals is not None:
                matching_enum = tuple(
                    v for v in enum_vals if _infer_token_for_python_value(v) == tok_name
                )
                res.append(Predicate("ENUM", matching_enum, cost=5))
            return res

        def allow_tok(type_names: set[str], tok_name: str) -> bool:
            by_type = (allowed is None) or bool(allowed & type_names)
            by_inf = (inferred_tokens is None) or (tok_name in inferred_tokens)
            return by_type and by_inf

        if allow_tok({"string"}, "STRING"):
            preds = [Predicate("TYPE", "string", cost=1)] + common_value_preds("STRING")
            if ir.tier_a.min_length is not None:
                preds.append(Predicate("MIN_LEN", ir.tier_a.min_length, cost=2))
            if ir.tier_a.max_length is not None:
                preds.append(Predicate("MAX_LEN", ir.tier_a.max_length, cost=2))
            if ir.tier_c.pattern is not None:
                dfa_id = self._register_dfa(ir.tier_c.pattern)
                preds.append(Predicate("PATTERN", self.compiled_dfas[dfa_id], cost=20))
            self._add_trans(q_val, "STRING", predicates=preds, stack_op=StackOp.POP)

        if allow_tok({"number", "integer"}, "NUMBER"):
            num_kind = "integer" if (allowed and "integer" in allowed and "number" not in allowed) else "number"
            preds = [Predicate("TYPE", num_kind, cost=1)] + common_value_preds("NUMBER")
            if ir.tier_a.minimum is not None:
                preds.append(Predicate("MIN", ir.tier_a.minimum, cost=2))
            if ir.tier_a.maximum is not None:
                preds.append(Predicate("MAX", ir.tier_a.maximum, cost=2))
            if ir.tier_a.exclusive_minimum is not None:
                preds.append(Predicate("EX_MIN", ir.tier_a.exclusive_minimum, cost=2))
            if ir.tier_a.exclusive_maximum is not None:
                preds.append(Predicate("EX_MAX", ir.tier_a.exclusive_maximum, cost=2))
            if ir.tier_a.multiple_of is not None:
                preds.append(Predicate("MULT_OF", ir.tier_a.multiple_of, cost=4))
            self._add_trans(q_val, "NUMBER", predicates=preds, stack_op=StackOp.POP)

        if allow_tok({"boolean"}, "TRUE"):
            preds = [Predicate("TYPE", "boolean", cost=1)] + common_value_preds("TRUE")
            self._add_trans(q_val, "TRUE", predicates=preds, stack_op=StackOp.POP)

        if allow_tok({"boolean"}, "FALSE"):
            preds = [Predicate("TYPE", "boolean", cost=1)] + common_value_preds("FALSE")
            self._add_trans(q_val, "FALSE", predicates=preds, stack_op=StackOp.POP)

        if allow_tok({"null"}, "NULL"):
            preds = [Predicate("TYPE", "null", cost=1)] + common_value_preds("NULL")
            self._add_trans(q_val, "NULL", predicates=preds, stack_op=StackOp.POP)

        return q_val

    # ==========================================================================
    # PRODUCTO SÍNCRONO DE AUTÓMATAS PARA COMBINADORES (allOf, anyOf, oneOf)
    # ==========================================================================

    def _compile_combinator(self, ir: SchemaIR) -> int:
        if ir.tier_c.all_of:
            mode = "ALL_OF"
            branches = list(ir.tier_c.all_of)
        elif ir.tier_c.any_of:
            mode = "ANY_OF"
            branches = list(ir.tier_c.any_of)
        else:
            mode = "ONE_OF"
            branches = list(ir.tier_c.one_of)

        if len(branches) > MAX_BRANCHES:
            raise ValueError(f"Combinador en {ir.pointer} excede el máximo de {MAX_BRANCHES} ramas")

        # Si el nodo padre también tiene restricciones propias (ej. properties), las incluimos
        has_local_constraints = bool(
            ir.tier_a.allowed_types
            or ir.tier_a.properties
            or ir.tier_b.required_mask_map
            or ir.tier_a.items
            or ir.tier_c.pattern
        )
        if has_local_constraints:
            base_ir = SchemaIR(
                pointer=f"{ir.pointer}#base",
                tier_a=ir.tier_a,
                tier_b=ir.tier_b,
                tier_c=TierCComplex(pattern=ir.tier_c.pattern, unique_items=ir.tier_c.unique_items),
            )
            if mode == "ALL_OF":
                branches = [base_ir] + branches
            else:
                # base_ir AND combinator(branches)
                sub_comb = SchemaIR(
                    pointer=f"{ir.pointer}#subcomb",
                    tier_c=TierCComplex(
                        any_of=ir.tier_c.any_of,
                        one_of=ir.tier_c.one_of,
                    ),
                )
                mode = "ALL_OF"
                branches = [base_ir, sub_comb]

        # Compilar cada rama en un sub-builder para obtener sus transiciones locales
        sub_builders: list[DPDABuilder] = []
        sub_entries: list[int] = []
        sub_trans_map: list[dict[int, list[Transition]]] = []

        for b_ir in branches:
            sb = DPDABuilder()
            entry = sb.compile_node(b_ir)
            # Compartir DFAs compilados
            for dfa in sb.compiled_dfas:
                self._register_dfa(dfa.pattern)
            tmap: dict[int, list[Transition]] = {s: [] for s in sb.states}
            for t in sb.transitions:
                tmap[t.src].append(t)
            sub_builders.append(sb)
            sub_entries.append(entry)
            sub_trans_map.append(tmap)

        DONE = -2
        k = len(branches)
        init_tuple = tuple(sub_entries)

        prod_state_ids: dict[tuple[int, ...], int] = {}
        queue: list[tuple[int, ...]] = []

        def get_prod_state(tup: tuple[int, ...]) -> int:
            if tup not in prod_state_ids:
                lbl = f"{ir.pointer}:PROD_{mode}{tup}"
                sid = self._new_state(lbl)
                prod_state_ids[tup] = sid
                queue.append(tup)
            return prod_state_ids[tup]

        entry_sid = get_prod_state(init_tuple)
        self.compiled_entries[ir.pointer] = entry_sid

        while queue:
            curr_tup = queue.pop(0)
            curr_sid = prod_state_ids[curr_tup]

            # Recolectar todos los (token, key_match) relevantes en las ramas activas
            triggers: set[tuple[str, Optional[str]]] = set()
            for i, s_i in enumerate(curr_tup):
                if s_i == DONE:
                    continue
                for t in sub_trans_map[i].get(s_i, []):
                    triggers.add((t.token, t.key_match))

            # Asegurar evaluación sobre todos los tokens iniciales si estamos en inicio
            for tok, km in sorted(triggers, key=lambda x: (x[0], x[1] or "")):
                next_states: list[int] = []
                ret_states: list[int] = []
                comb_preds: list[Predicate] = []
                kill_mask = 0
                any_push = False
                any_pop = False
                any_consume = False
                mask_updates: dict[int, int] = {}
                inc_count = False

                for i, s_i in enumerate(curr_tup):
                    if s_i == DONE:
                        next_states.append(DONE)
                        ret_states.append(DONE)
                        continue

                    # Buscar transición exacta o wildcard en la rama i
                    chosen: Optional[Transition] = None
                    for t in sub_trans_map[i].get(s_i, []):
                        if t.token == tok and t.key_match == km:
                            chosen = t
                            break
                    if chosen is None and km is not None:
                        for t in sub_trans_map[i].get(s_i, []):
                            if t.token == tok and t.key_match is None:
                                chosen = t
                                break

                    if chosen is None:
                        # Rama i muere estructuralmente; usa SKIP_ANY_VALUE para mantener pila sincronizada
                        kill_mask |= (1 << i)
                        skip_entry = sub_builders[i].skip_any_entry
                        for st in sub_trans_map[i].get(skip_entry, []):
                            if st.token == tok:
                                chosen = st
                                break

                    if chosen is None:
                        next_states.append(DONE)
                        ret_states.append(DONE)
                        continue

                    if chosen.base_weight > 0:
                        kill_mask |= (1 << i)

                    for p in chosen.predicates:
                        comb_preds.append(
                            Predicate(
                                kind=p.kind,
                                operand=p.operand,
                                cost=p.cost,
                                branch_idx=i,
                                violation_weight=p.violation_weight,
                            )
                        )

                    if chosen.consume:
                        any_consume = True

                    if chosen.stack_op == StackOp.PUSH:
                        any_push = True
                        next_states.append(chosen.dst)
                        ret_states.append(chosen.stack_arg)
                    elif chosen.stack_op == StackOp.INC_AND_PUSH:
                        any_push = True
                        inc_count = True
                        next_states.append(chosen.dst)
                        ret_states.append(chosen.stack_arg)
                    elif chosen.stack_op == StackOp.POP:
                        any_pop = True
                        next_states.append(DONE)
                        ret_states.append(DONE)
                    elif chosen.stack_op == StackOp.UPDATE_MASK:
                        mask_updates[i] = chosen.stack_arg
                        next_states.append(chosen.dst)
                        ret_states.append(DONE)
                    else:
                        next_states.append(chosen.dst)
                        ret_states.append(DONE)

                nxt_tup = tuple(next_states)
                all_done = all(s == DONE for s in nxt_tup)

                if all_done and any_pop:
                    # Fin del valor del combinador: evaluar condición (ALL_OF / ANY_OF / ONE_OF)
                    comb_preds.append(
                        Predicate(kind=f"COMB_{mode}", operand=(k, kill_mask), cost=1)
                    )
                    self._add_trans(
                        curr_sid,
                        tok,
                        consume=any_consume,
                        predicates=comb_preds,
                        stack_op=StackOp.POP,
                        kill_branch_mask=kill_mask,
                    )
                elif any_push:
                    dst_sid = get_prod_state(nxt_tup)
                    ret_sid = get_prod_state(tuple(ret_states))
                    op = StackOp.INC_AND_PUSH if inc_count else StackOp.PUSH
                    self._add_trans(
                        curr_sid,
                        tok,
                        dst_sid,
                        key_match=km,
                        consume=any_consume,
                        predicates=comb_preds,
                        stack_op=op,
                        stack_arg=ret_sid,
                        kill_branch_mask=kill_mask,
                    )
                else:
                    dst_sid = get_prod_state(nxt_tup)
                    op = StackOp.UPDATE_MASK if mask_updates else StackOp.NONE
                    self._add_trans(
                        curr_sid,
                        tok,
                        dst_sid,
                        key_match=km,
                        consume=any_consume,
                        predicates=comb_preds,
                        stack_op=op,
                        stack_arg=mask_updates if mask_updates else None,
                        kill_branch_mask=kill_mask,
                    )

        return entry_sid


# ==============================================================================
# VERIFICACIÓN DE DETERMINISMO Y MINIMIZACIÓN DE ESTADOS
# ==============================================================================

def verify_determinism(dpda: WeightedDPDA) -> list[str]:
    errors = []
    seen: dict[tuple[int, str, Optional[str]], Transition] = {}
    for t in dpda.transitions:
        key = (t.src, t.token, t.key_match)
        if key in seen:
            prev = seen[key]
            errors.append(
                f"No determinismo en estado {t.src} con token={t.token}, key={t.key_match}: "
                f"dst {prev.dst} vs {t.dst}"
            )
        else:
            seen[key] = t
    return errors


def _make_hashable(val: Any) -> Any:
    if isinstance(val, dict):
        return tuple(sorted((k, _make_hashable(v)) for k, v in val.items()))
    if isinstance(val, (list, tuple)):
        return tuple(_make_hashable(v) for v in val)
    return val

def minimize_dpda(dpda: WeightedDPDA) -> WeightedDPDA:
    all_states = list(dpda.states.keys())
    partition: dict[int, int] = {
        s: (1 if s == dpda.accept_state else 0) for s in all_states
    }

    trans_by_src: dict[int, list[Transition]] = {s: [] for s in all_states}
    for t in dpda.transitions:
        trans_by_src[t.src].append(t)

    changed = True
    while changed:
        changed = False
        signatures: dict[tuple, int] = {}
        new_partition: dict[int, int] = {}
        next_group = 0

        for s in all_states:
            sig_items = []
            for t in sorted(trans_by_src[s], key=lambda x: (x.token, x.key_match or "")):
                dst_group = -1 if t.dst == -1 else partition[t.dst]
                arg_group = (
                    partition[t.stack_arg]
                    if t.stack_op in (StackOp.PUSH, StackOp.INC_AND_PUSH) and isinstance(t.stack_arg, int)
                    else _make_hashable(t.stack_arg)
                )
                preds_sig = tuple(
                    (p.kind, _make_hashable(p.operand), p.cost, p.branch_idx, p.violation_weight)
                    for p in t.predicates
                )
                sig_items.append((
                    t.token,
                    t.key_match,
                    t.consume,
                    preds_sig,
                    dst_group,
                    t.stack_op,
                    arg_group,
                    t.base_weight,
                    t.kill_branch_mask,
                ))
            sig = (partition[s], tuple(sig_items))
            if sig not in signatures:
                signatures[sig] = next_group
                next_group += 1
            new_partition[s] = signatures[sig]

        if len(set(new_partition.values())) != len(set(partition.values())):
            changed = True
            partition = new_partition

    new_states: dict[int, str] = {}
    for s in sorted(all_states):
        g = partition[s]
        if g not in new_states:
            new_states[g] = dpda.states[s]

    new_transitions: list[Transition] = []
    seen_edges = set()
    for t in dpda.transitions:
        src_g = partition[t.src]
        dst_g = -1 if t.dst == -1 else partition[t.dst]
        arg_g = (
            partition[t.stack_arg]
            if t.stack_op in (StackOp.PUSH, StackOp.INC_AND_PUSH) and isinstance(t.stack_arg, int)
            else t.stack_arg
        )
        edge_key = (src_g, t.token, t.key_match, dst_g, t.stack_op, str(arg_g))
        if edge_key not in seen_edges:
            seen_edges.add(edge_key)
            new_transitions.append(
                Transition(
                    src=src_g,
                    token=t.token,
                    key_match=t.key_match,
                    consume=t.consume,
                    predicates=t.predicates,
                    dst=dst_g,
                    stack_op=t.stack_op,
                    stack_arg=arg_g,
                    base_weight=t.base_weight,
                    kill_branch_mask=t.kill_branch_mask,
                )
            )

    new_ptr_map = {ptr: partition[sid] for ptr, sid in dpda.pointer_to_entry.items()}
    return WeightedDPDA(
        states=new_states,
        initial_state=partition[dpda.initial_state],
        accept_state=partition[dpda.accept_state],
        transitions=new_transitions,
        pointer_to_entry=new_ptr_map,
        compiled_dfas=dpda.compiled_dfas,
    )


# ==============================================================================
# SIMULADOR DE REFERENCIA (INCLUYE AFD DE PATTERN Y REGISTROS POR RAMA)
# ==============================================================================

@dataclass
class StackFrame:
    return_state: int
    reg_mask: int = 0
    reg_count: int = 0
    branch_masks: list[int] = field(default_factory=lambda: [0] * MAX_BRANCHES)
    alive_mask: int = (1 << MAX_BRANCHES) - 1


def _token_to_python_scalar(tok: dict) -> Any:
    t = tok["token"]
    lex = tok["lexema"]
    if t == "STRING":
        return json.loads(lex)
    if t == "NUMBER":
        return float(lex) if ("." in lex or "e" in lex.lower()) else int(lex)
    if t == "TRUE":
        return True
    if t == "FALSE":
        return False
    return None


def _eval_predicate(pred: Predicate, tok: dict, frame: Optional[StackFrame]) -> bool:
    lex = tok["lexema"]
    if pred.kind == "TYPE":
        if pred.operand == "integer":
            return tok["token"] == "NUMBER" and "." not in lex and "e" not in lex.lower()
        return True
    if pred.kind == "CONST":
        return _token_to_python_scalar(tok) == pred.operand
    if pred.kind == "ENUM":
        return _token_to_python_scalar(tok) in pred.operand
    if pred.kind == "MIN":
        return float(lex) >= pred.operand
    if pred.kind == "MAX":
        return float(lex) <= pred.operand
    if pred.kind == "EX_MIN":
        return float(lex) > pred.operand
    if pred.kind == "EX_MAX":
        return float(lex) < pred.operand
    if pred.kind == "MULT_OF":
        return (float(lex) / pred.operand).is_integer()
    if pred.kind == "MIN_LEN":
        return len(json.loads(lex)) >= pred.operand
    if pred.kind == "MAX_LEN":
        return len(json.loads(lex)) <= pred.operand
    if pred.kind == "PATTERN":
        dfa: StaticDFA = pred.operand
        return dfa.matches(json.loads(lex))
    if pred.kind == "REQ_MASK":
        if frame is None:
            return False
        mask = frame.branch_masks[pred.branch_idx] if pred.branch_idx >= 0 else frame.reg_mask
        return (mask & pred.operand) == pred.operand
    if pred.kind == "MIN_ITEMS":
        return frame is not None and frame.reg_count >= pred.operand
    if pred.kind == "MAX_ITEMS":
        return frame is not None and frame.reg_count <= pred.operand
    if pred.kind.startswith("COMB_"):
        if frame is None:
            return False
        k, last_kill = pred.operand
        full_mask = (1 << k) - 1
        alive = (frame.alive_mask & ~last_kill) & full_mask
        if pred.kind == "COMB_ALL_OF":
            return alive == full_mask
        if pred.kind == "COMB_ANY_OF":
            return alive != 0
        if pred.kind == "COMB_ONE_OF":
            return alive != 0 and (alive & (alive - 1)) == 0
    return True


def simulate_dpda(dpda: WeightedDPDA, tokens: list[dict]) -> tuple[bool, int, str]:
    stream = tokens + [{"token": "EOF", "lexema": "", "fila": -1, "col": -1}]
    state = dpda.initial_state
    stack: list[StackFrame] = [StackFrame(return_state=dpda.accept_state)]
    total_weight = 0
    violations: list[str] = []
    idx = 0

    while idx < len(stream):
        tok = stream[idx]
        tok_type = tok["token"]
        candidates = [t for t in dpda.transitions if t.src == state and t.token == tok_type]

        chosen: Optional[Transition] = None
        if tok_type == "STRING":
            raw_key = json.loads(tok["lexema"])
            for c in candidates:
                if c.key_match == raw_key:
                    chosen = c
                    break
        if chosen is None:
            for c in candidates:
                if c.key_match is None:
                    chosen = c
                    break

        if chosen is None:
            return False, total_weight, f"Error sintáctico en {tok['fila']}:{tok['col']} token inesperado {tok_type}"

        if chosen.base_weight > 0:
            total_weight += chosen.base_weight
            violations.append(
                f"[{tok['fila']}:{tok['col']}] base_weight={chosen.base_weight} en q{chosen.src}->q{chosen.dst} ({tok_type} {tok['lexema']})"
            )

        top = stack[-1] if stack else None

        if top is not None and chosen.kill_branch_mask:
            top.alive_mask &= ~chosen.kill_branch_mask

        for pred in chosen.predicates:
            if not _eval_predicate(pred, tok, top):
                if pred.branch_idx >= 0 and top is not None:
                    top.alive_mask &= ~(1 << pred.branch_idx)
                else:
                    total_weight += pred.violation_weight
                    violations.append(
                        f"[{tok['fila']}:{tok['col']}] fallo {pred.kind}({pred.operand}) en {tok['lexema']}"
                    )

        if chosen.stack_op == StackOp.UPDATE_MASK:
            if top is None:
                return False, total_weight, f"Error de pila en {tok['fila']}:{tok['col']}"
            if isinstance(chosen.stack_arg, dict):
                current_key = chosen.key_match
                if current_key is None and tok_type == "STRING":
                    current_key = json.loads(tok["lexema"])

                for b_idx, bit in chosen.stack_arg.items():
                    if isinstance(bit, dict):
                        bit = bit.get(current_key, bit.get("bit", bit.get("mask", 0)))
                    top.branch_masks[b_idx] |= int(bit)  # <-- SIEMPRE fuera del if
            else:
                top.reg_mask |= chosen.stack_arg
            state = chosen.dst
        elif chosen.stack_op == StackOp.PUSH:
            inherited_alive = top.alive_mask if top else ((1 << MAX_BRANCHES) - 1)
            stack.append(StackFrame(return_state=chosen.stack_arg, alive_mask=inherited_alive))
            state = chosen.dst
        elif chosen.stack_op == StackOp.INC_AND_PUSH:
            if top is None:
                return False, total_weight, f"Error de pila en {tok['fila']}:{tok['col']}"
            top.reg_count += 1
            inherited_alive = top.alive_mask
            stack.append(StackFrame(return_state=chosen.stack_arg, alive_mask=inherited_alive))
            state = chosen.dst
        elif chosen.stack_op == StackOp.POP:
            if not stack:
                return False, total_weight, f"Cierre inesperado en {tok['fila']}:{tok['col']}"
            popped = stack.pop()
            if stack:
                stack[-1].alive_mask &= popped.alive_mask
            state = popped.return_state
        else:
            state = chosen.dst

        if chosen.consume:
            idx += 1

    ok = (state == dpda.accept_state and total_weight == 0)
    detalle = "OK (conforme)" if ok else f"Violaciones ({total_weight}): " + " | ".join(violations)
    return ok, total_weight, detalle
