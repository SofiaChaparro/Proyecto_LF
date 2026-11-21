from typing import Any, Optional

from compiler.f3_semantic.semantic import SchemaIR, TierCComplex
from compiler.f4_dpda.dpda_model import (
    DPDACompilationError,
    FIRST_VALUE_TOKENS,
    MAX_BRANCHES,
    MAX_COMBINATOR_DEPTH,
    MAX_DPDA_STATES,
    Predicate,
    StackOp,
    Transition,
    WeightedDPDA,
)
from compiler.f4_dpda.regex_afd import StaticDFA, compile_regex_to_dfa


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
        self._comb_counter = 0
        self._comb_depth = 0
        self.states: dict[int, str] = {}
        self.transitions: list[Transition] = []
        self.compiled_entries: dict[str, int] = {}
        self.compiled_dfas: list[StaticDFA] = []
        self.accept_state = self._new_state("S_ACCEPT")
        self.skip_any_entry = self._build_skip_any_value()

    def _next_comb_id(self) -> int:
        cid = self._comb_counter
        self._comb_counter += 1
        return cid

    def _new_state(self, label: str) -> int:
        if len(self.states) >= MAX_DPDA_STATES:
            raise DPDACompilationError(
                f"El autómata producto excede el límite de {MAX_DPDA_STATES} estados (mitigación de recursos)"
            )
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
        kill_by_comb: Optional[dict[int, int]] = None,
    ) -> None:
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
                kill_by_comb=dict(kill_by_comb) if kill_by_comb else {},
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

        self.skip_obj_first = q_obj_first
        self.skip_arr_first = q_arr_first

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

    def _compile_child_frame(self, child_ir: SchemaIR) -> int:
        """Compila un sub-esquema aislado por PUSH/INC_AND_PUSH reiniciando profundidad de combinadores."""
        saved_depth = self._comb_depth
        self._comb_depth = 0
        try:
            return self.compile_node(child_ir)
        finally:
            self._comb_depth = saved_depth

    def _prune_unreachable(self, q0: int) -> None:
        import re

        reachable: set[int] = {q0, self.accept_state}
        queue = [q0, self.accept_state]

        # Estados embebidos en tuplas de productos combinadores (p.ej. PROD_ALL_OF#0(9, 24)).
        # No son destinos directos de transiciones, pero deben conservarse porque
        # sus transiciones se usan para generar las transiciones del producto.
        for sid, lbl in self.states.items():
            match = re.search(r"\(([\d,\s]+)\)", lbl)
            if match:
                for part in match.group(1).split(","):
                    part = part.strip()
                    if part.isdigit():
                        st = int(part)
                        if st not in reachable:
                            reachable.add(st)
                            queue.append(st)

        while queue:
            curr = queue.pop(0)
            for t in self.transitions:
                if t.src != curr:
                    continue
                if t.dst >= 0 and t.dst not in reachable:
                    reachable.add(t.dst)
                    queue.append(t.dst)
                if t.stack_op in (StackOp.PUSH, StackOp.INC_AND_PUSH):
                    ret_sid = (
                        t.stack_arg
                        if isinstance(t.stack_arg, int)
                        else t.stack_arg.get("return_state")
                        if isinstance(t.stack_arg, dict)
                        else None
                    )
                    if isinstance(ret_sid, int) and ret_sid >= 0 and ret_sid not in reachable:
                        reachable.add(ret_sid)
                        queue.append(ret_sid)

        self.states = {sid: lbl for sid, lbl in self.states.items() if sid in reachable}
        self.transitions = [t for t in self.transitions if t.src in reachable]
        self.compiled_entries = {
            ptr: sid for ptr, sid in self.compiled_entries.items() if sid in reachable
        }

    def build(self, root_ir: SchemaIR) -> WeightedDPDA:
        q0 = self.compile_node(root_ir)
        self._add_trans(self.accept_state, "EOF", self.accept_state)
        self._prune_unreachable(q0)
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

        # Tier C: Combinadores lógicos (allOf, anyOf, oneOf, not) -> Producto síncrono
        if (
            ir.tier_c.all_of
            or ir.tier_c.any_of
            or ir.tier_c.one_of
            or ir.tier_c.not_schema is not None
        ):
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
            or ir.tier_c.dependent_required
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
            return self._compile_primitive(
                ir,
                allowed,
                inferred_tokens,
                has_obj_structure=has_obj_structure,
                has_arr_structure=has_arr_structure,
            )

        has_str_constraints = (
            ir.tier_c.pattern is not None
            or ir.tier_a.min_length is not None
            or ir.tier_a.max_length is not None
        )
        has_num_constraints = any(
            v is not None
            for v in (
                ir.tier_a.minimum,
                ir.tier_a.maximum,
                ir.tier_a.exclusive_minimum,
                ir.tier_a.exclusive_maximum,
                ir.tier_a.multiple_of,
            )
        )
        if has_str_constraints and has_num_constraints:
            return self._compile_primitive(ir, {"string", "number"}, None)
        if has_str_constraints:
            return self._compile_primitive(ir, {"string"}, None)
        if has_num_constraints:
            return self._compile_primitive(ir, {"number"}, None)

        self.compiled_entries[ir.pointer] = self.skip_any_entry
        return self.skip_any_entry

    def _compile_object(self, ir: SchemaIR, register_entry: bool = True) -> int:
        q_open = self._new_state(f"{ir.pointer}:OBJ_OPEN")
        if register_entry:
            self.compiled_entries[ir.pointer] = q_open

        q_first_key = self._new_state(f"{ir.pointer}:OBJ_FIRST_KEY")
        q_next_key = self._new_state(f"{ir.pointer}:OBJ_NEXT_KEY")
        q_after_val = self._new_state(f"{ir.pointer}:OBJ_AFTER_VAL")

        close_preds: list[Predicate] = []
        if ir.tier_b.required_target_mask > 0:
            close_preds.append(
                Predicate(
                    "REQ_MASK",
                    (ir.tier_b.required_target_mask, dict(ir.tier_b.required_mask_map), ir.pointer),
                    cost=1,
                )
            )
        if ir.tier_b.min_properties is not None:
            close_preds.append(Predicate("MIN_PROPS", ir.tier_b.min_properties, cost=1))
        if ir.tier_b.max_properties is not None:
            close_preds.append(Predicate("MAX_PROPS", ir.tier_b.max_properties, cost=1))
        if ir.tier_c.dependent_required:
            close_preds.append(
                Predicate("DEPENDENT_REQ", dict(ir.tier_c.dependent_required), cost=2)
            )

        self._add_trans(q_open, "LBRACE", q_first_key)
        self._add_trans(q_first_key, "RBRACE", predicates=close_preds, stack_op=StackOp.POP)
        self._add_trans(q_after_val, "RBRACE", predicates=close_preds, stack_op=StackOp.POP)
        self._add_trans(q_after_val, "COMMA", q_next_key)

        for prop_name, prop_ir in ir.tier_a.properties.items():
            prop_entry = self._compile_child_frame(prop_ir)
            q_colon = self._new_state(f"{ir.pointer}:COLON_{prop_name}")

            bit = ir.tier_b.required_mask_map.get(prop_name, 0)
            op = StackOp.UPDATE_MASK if bit > 0 else StackOp.RECORD_KEY

            for key_state in (q_first_key, q_next_key):
                self._add_trans(
                    key_state, "STRING", q_colon, key_match=prop_name, stack_op=op, stack_arg=bit
                )

            self._add_trans(
                q_colon, "COLON", prop_entry, stack_op=StackOp.PUSH, stack_arg=q_after_val
            )

        # Propiedades obligatorias declaradas solo en `required` (sin `properties`):
        # se reconocen como claves y se valida su valor con skip_any_entry.
        for prop_name in ir.tier_b.required_mask_map:
            if prop_name in ir.tier_a.properties:
                continue
            bit = ir.tier_b.required_mask_map.get(prop_name, 0)
            op = StackOp.UPDATE_MASK if bit > 0 else StackOp.RECORD_KEY
            q_colon = self._new_state(f"{ir.pointer}:COLON_{prop_name}")
            for key_state in (q_first_key, q_next_key):
                self._add_trans(
                    key_state, "STRING", q_colon, key_match=prop_name, stack_op=op, stack_arg=bit
                )
            self._add_trans(
                q_colon, "COLON", self.skip_any_entry, stack_op=StackOp.PUSH, stack_arg=q_after_val
            )

        add_props = ir.tier_a.additional_properties
        q_colon_extra = self._new_state(f"{ir.pointer}:COLON_EXTRA")
        extra_weight = 1 if add_props is False else 0
        extra_entry = (
            self._compile_child_frame(add_props)
            if isinstance(add_props, SchemaIR)
            else self.skip_any_entry
        )

        for key_state in (q_first_key, q_next_key):
            self._add_trans(
                key_state,
                "STRING",
                q_colon_extra,
                key_match=None,
                stack_op=StackOp.RECORD_KEY,
                base_weight=extra_weight,
            )
        self._add_trans(
            q_colon_extra, "COLON", extra_entry, stack_op=StackOp.PUSH, stack_arg=q_after_val
        )

        return q_open

    def _compile_array(self, ir: SchemaIR, register_entry: bool = True) -> int:
        q_open = self._new_state(f"{ir.pointer}:ARR_OPEN")
        if register_entry:
            self.compiled_entries[ir.pointer] = q_open

        q_first_item = self._new_state(f"{ir.pointer}:ARR_FIRST")
        q_next_item = self._new_state(f"{ir.pointer}:ARR_NEXT")
        q_after_item = self._new_state(f"{ir.pointer}:ARR_AFTER")

        item_entry = (
            self._compile_child_frame(ir.tier_a.items)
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

        push_arg = (
            {"return_state": q_after_item, "track_unique": True}
            if ir.tier_c.unique_items
            else q_after_item
        )

        for item_wait_state in (q_first_item, q_next_item):
            for tok in FIRST_VALUE_TOKENS:
                self._add_trans(
                    item_wait_state,
                    tok,
                    item_entry,
                    consume=False,
                    stack_op=StackOp.INC_AND_PUSH,
                    stack_arg=push_arg,
                )

        return q_open

    def _compile_primitive(
        self,
        ir: SchemaIR,
        allowed: Optional[set[str]],
        inferred_tokens: Optional[set[str]],
        *,
        has_obj_structure: bool = False,
        has_arr_structure: bool = False,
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
            num_kind = (
                "integer"
                if (allowed and "integer" in allowed and "number" not in allowed)
                else "number"
            )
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

        if allow_tok({"object"}, "LBRACE"):
            if has_obj_structure:
                obj_dst = self._compile_object(ir, register_entry=False)
                self._add_trans(q_val, "LBRACE", obj_dst, consume=False)
            else:
                self._add_trans(q_val, "LBRACE", self.skip_obj_first, consume=True)

        if allow_tok({"array"}, "LBRACKET"):
            if has_arr_structure:
                arr_dst = self._compile_array(ir, register_entry=False)
                self._add_trans(q_val, "LBRACKET", arr_dst, consume=False)
            else:
                self._add_trans(q_val, "LBRACKET", self.skip_arr_first, consume=True)

        return q_val

    # ==========================================================================
    # PRODUCTO SÍNCRONO DE AUTÓMATAS PARA COMBINADORES (allOf, anyOf, oneOf, not)
    # ==========================================================================

    def _compile_combinator(self, ir: SchemaIR) -> int:
        if self._comb_depth >= MAX_COMBINATOR_DEPTH:
            raise DPDACompilationError(
                f"Profundidad de combinadores anidados en '{ir.pointer}' excede el límite de "
                f"{MAX_COMBINATOR_DEPTH} (mitigación explosión de estados)"
            )

        sub_combinators: list[SchemaIR] = []
        if ir.tier_c.all_of:
            sub_combinators.append(
                SchemaIR(pointer=f"{ir.pointer}#allOf", tier_c=TierCComplex(all_of=ir.tier_c.all_of))
            )
        if ir.tier_c.any_of:
            sub_combinators.append(
                SchemaIR(pointer=f"{ir.pointer}#anyOf", tier_c=TierCComplex(any_of=ir.tier_c.any_of))
            )
        if ir.tier_c.one_of:
            sub_combinators.append(
                SchemaIR(pointer=f"{ir.pointer}#oneOf", tier_c=TierCComplex(one_of=ir.tier_c.one_of))
            )
        if ir.tier_c.not_schema is not None:
            sub_combinators.append(
                SchemaIR(
                    pointer=f"{ir.pointer}#not",
                    tier_c=TierCComplex(not_schema=ir.tier_c.not_schema),
                )
            )

        has_local_constraints = bool(
            ir.tier_a.allowed_types
            or ir.tier_a.const_value[0]
            or ir.tier_a.enum_values is not None
            or ir.tier_a.properties
            or ir.tier_a.additional_properties is not True
            or ir.tier_a.items is not None
            or ir.tier_a.minimum is not None
            or ir.tier_a.maximum is not None
            or ir.tier_a.exclusive_minimum is not None
            or ir.tier_a.exclusive_maximum is not None
            or ir.tier_a.multiple_of is not None
            or ir.tier_a.min_length is not None
            or ir.tier_a.max_length is not None
            or ir.tier_b.required_mask_map
            or ir.tier_b.min_items is not None
            or ir.tier_b.max_items is not None
            or ir.tier_b.min_properties is not None
            or ir.tier_b.max_properties is not None
            or ir.tier_c.pattern is not None
            or ir.tier_c.unique_items
            or ir.tier_c.dependent_required
        )

        if has_local_constraints or len(sub_combinators) > 1:
            mode = "ALL_OF"
            branches: list[SchemaIR] = []
            if has_local_constraints:
                branches.append(
                    SchemaIR(
                        pointer=f"{ir.pointer}#base",
                        tier_a=ir.tier_a,
                        tier_b=ir.tier_b,
                        tier_c=TierCComplex(
                            pattern=ir.tier_c.pattern,
                            unique_items=ir.tier_c.unique_items,
                            dependent_required=ir.tier_c.dependent_required,
                        ),
                    )
                )
            branches.extend(sub_combinators)
        elif ir.tier_c.all_of:
            mode = "ALL_OF"
            branches = list(ir.tier_c.all_of)
        elif ir.tier_c.any_of:
            mode = "ANY_OF"
            branches = list(ir.tier_c.any_of)
        elif ir.tier_c.one_of:
            mode = "ONE_OF"
            branches = list(ir.tier_c.one_of)
        else:
            mode = "NOT"
            branches = [ir.tier_c.not_schema]  # type: ignore[list-item]

        if len(branches) > MAX_BRANCHES:
            raise DPDACompilationError(
                f"Combinador en '{ir.pointer}' excede el máximo de {MAX_BRANCHES} ramas"
            )

        comb_id = self._next_comb_id()

        # Compilar las ramas dentro del mismo DPDABuilder para compartir compiled_entries
        # y cortar en O(1) cualquier ciclo recursivo ($ref).
        self._comb_depth += 1
        try:
            sub_entries = [self.compile_node(b_ir) for b_ir in branches]
        finally:
            self._comb_depth -= 1

        trans_by_src: dict[int, list[Transition]] = {}
        for t in self.transitions:
            trans_by_src.setdefault(t.src, []).append(t)

        DONE = -2
        k = len(branches)
        init_tuple = tuple(sub_entries)

        prod_state_ids: dict[tuple[int, ...], int] = {}
        prod_state_depth: dict[tuple[int, ...], int] = {}
        queue: list[tuple[int, ...]] = []

        def get_prod_state(tup: tuple[int, ...], depth: int) -> int:
            if tup not in prod_state_ids:
                lbl = f"{ir.pointer}:PROD_{mode}#{comb_id}{tup}"
                sid = self._new_state(lbl)
                prod_state_ids[tup] = sid
                prod_state_depth[tup] = depth
                queue.append(tup)
            return prod_state_ids[tup]

        entry_sid = get_prod_state(init_tuple, 0)
        self.compiled_entries[ir.pointer] = entry_sid

        while queue:
            curr_tup = queue.pop(0)
            curr_sid = prod_state_ids[curr_tup]
            curr_depth = prod_state_depth[curr_tup]

            triggers: set[tuple[str, Optional[str]]] = set()
            for s_i in curr_tup:
                if s_i == DONE:
                    continue
                for t in trans_by_src.get(s_i, []):
                    triggers.add((t.token, t.key_match))

            for tok, km in sorted(triggers, key=lambda x: (x[0], x[1] or "")):
                next_states: list[int] = []
                ret_states: list[int] = []
                comb_preds: list[Predicate] = []
                kill_by_comb: dict[int, int] = {}
                any_push = False
                any_pop = False
                any_consume = False
                any_record_key = False
                mask_updates: dict[int, dict[int, int]] = {}
                inc_count = False
                track_unique = False

                for i, s_i in enumerate(curr_tup):
                    if s_i == DONE:
                        next_states.append(DONE)
                        ret_states.append(DONE)
                        continue

                    chosen: Optional[Transition] = None
                    for t in trans_by_src.get(s_i, []):
                        if t.token == tok and t.key_match == km:
                            chosen = t
                            break
                    if chosen is None and km is not None:
                        for t in trans_by_src.get(s_i, []):
                            if t.token == tok and t.key_match is None:
                                chosen = t
                                break

                    if chosen is None:
                        kill_by_comb[comb_id] = kill_by_comb.get(comb_id, 0) | (1 << i)
                        for st in trans_by_src.get(self.skip_any_entry, []):
                            if st.token == tok:
                                chosen = st
                                break

                    if chosen is None:
                        next_states.append(DONE)
                        ret_states.append(DONE)
                        continue

                    if chosen.base_weight > 0:
                        kill_by_comb[comb_id] = kill_by_comb.get(comb_id, 0) | (1 << i)

                    for inner_cid, inner_kill in chosen.kill_by_comb.items():
                        kill_by_comb[inner_cid] = kill_by_comb.get(inner_cid, 0) | inner_kill

                    for p in chosen.predicates:
                        if p.comb_id == -1:
                            comb_preds.append(
                                Predicate(
                                    kind=p.kind,
                                    operand=p.operand,
                                    cost=p.cost,
                                    comb_id=comb_id,
                                    branch_idx=i,
                                    violation_weight=p.violation_weight,
                                )
                            )
                        else:
                            parent_cid = (
                                comb_id
                                if (p.kind.startswith("COMB_") and p.parent_comb_id == -1)
                                else p.parent_comb_id
                            )
                            parent_bidx = (
                                i
                                if (p.kind.startswith("COMB_") and p.parent_comb_id == -1)
                                else p.parent_branch_idx
                            )
                            comb_preds.append(
                                Predicate(
                                    kind=p.kind,
                                    operand=p.operand,
                                    cost=p.cost,
                                    comb_id=p.comb_id,
                                    branch_idx=p.branch_idx,
                                    parent_comb_id=parent_cid,
                                    parent_branch_idx=parent_bidx,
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
                        if isinstance(chosen.stack_arg, dict):
                            ret_states.append(chosen.stack_arg["return_state"])
                            if chosen.stack_arg.get("track_unique"):
                                track_unique = True
                        else:
                            ret_states.append(chosen.stack_arg)
                        next_states.append(chosen.dst)
                    elif chosen.stack_op == StackOp.POP:
                        any_pop = True
                        next_states.append(DONE)
                        ret_states.append(DONE)
                    elif chosen.stack_op == StackOp.UPDATE_MASK:
                        any_record_key = True
                        if isinstance(chosen.stack_arg, dict):
                            for inner_cid, bmap in chosen.stack_arg.items():
                                dst_bmap = mask_updates.setdefault(inner_cid, {})
                                for b_idx, bit in bmap.items():
                                    dst_bmap[b_idx] = dst_bmap.get(b_idx, 0) | bit
                        else:
                            dst_bmap = mask_updates.setdefault(comb_id, {})
                            dst_bmap[i] = dst_bmap.get(i, 0) | int(chosen.stack_arg)
                        next_states.append(chosen.dst)
                        ret_states.append(DONE)
                    elif chosen.stack_op == StackOp.RECORD_KEY:
                        any_record_key = True
                        next_states.append(chosen.dst)
                        ret_states.append(DONE)
                    else:
                        next_states.append(chosen.dst)
                        ret_states.append(DONE)

                nxt_tup = tuple(next_states)
                all_done = all(s == DONE for s in nxt_tup)

                if all_done and any_pop:
                    if curr_depth == 0:
                        last_kill_here = kill_by_comb.get(comb_id, 0)
                        comb_preds.append(
                            Predicate(
                                kind=f"COMB_{mode}",
                                operand=(k, last_kill_here),
                                cost=10,
                                comb_id=comb_id,
                            )
                        )
                    self._add_trans(
                        curr_sid,
                        tok,
                        consume=any_consume,
                        predicates=comb_preds,
                        stack_op=StackOp.POP,
                        kill_by_comb=kill_by_comb,
                    )
                elif any_push:
                    # Si a lo sumo 1 rama activa no es skip_any_entry, delegar directamente
                    # al sub-autómata destino evita envolver ciclos recursivos en tuplas infinitas.
                    non_skip_dst = [s for s in nxt_tup if s not in (DONE, self.skip_any_entry)]
                    if len(non_skip_dst) == 1:
                        dst_sid = non_skip_dst[0]
                    elif len(non_skip_dst) == 0:
                        dst_sid = self.skip_any_entry
                    else:
                        dst_sid = get_prod_state(nxt_tup, curr_depth + 1)

                    ret_sid = get_prod_state(tuple(ret_states), curr_depth)
                    op = StackOp.INC_AND_PUSH if inc_count else StackOp.PUSH
                    arg = (
                        {"return_state": ret_sid, "track_unique": True}
                        if (inc_count and track_unique)
                        else ret_sid
                    )
                    self._add_trans(
                        curr_sid,
                        tok,
                        dst_sid,
                        key_match=km,
                        consume=any_consume,
                        predicates=comb_preds,
                        stack_op=op,
                        stack_arg=arg,
                        kill_by_comb=kill_by_comb,
                    )
                else:
                    dst_sid = get_prod_state(nxt_tup, curr_depth)
                    if mask_updates:
                        op = StackOp.UPDATE_MASK
                        arg = mask_updates
                    elif any_record_key:
                        op = StackOp.RECORD_KEY
                        arg = None
                    else:
                        op = StackOp.NONE
                        arg = None
                    self._add_trans(
                        curr_sid,
                        tok,
                        dst_sid,
                        key_match=km,
                        consume=any_consume,
                        predicates=comb_preds,
                        stack_op=op,
                        stack_arg=arg,
                        kill_by_comb=kill_by_comb,
                    )

        return entry_sid
