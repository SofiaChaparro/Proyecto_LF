from dataclasses import dataclass, field
from enum import Enum
import json
import re
from typing import Any, Optional

from compiler.semantic import SchemaIR


FIRST_VALUE_TOKENS = ("LBRACE", "LBRACKET", "STRING", "NUMBER", "TRUE", "FALSE", "NULL")


class StackOp(Enum):
    NONE = "NONE"                # No modifica la pila
    PUSH = "PUSH"                # Apila nuevo marco (return_state, mask=0, count=0)
    POP = "POP"                  # Desapila y salta al return_state del tope
    UPDATE_MASK = "UPDATE_MASK"  # Actualiza bitmask de required en el tope (mask |= arg)
    INC_AND_PUSH = "INC_AND_PUSH"  # Incrementa count del marco actual y apila nuevo marco


@dataclass(frozen=True)
class Predicate:
    kind: str            # 'TYPE', 'MIN', 'MAX', 'EX_MIN', 'EX_MAX', 'MULT_OF', 'MIN_LEN', 'MAX_LEN', 'CONST', 'ENUM', 'PATTERN', 'REQ_MASK', 'MIN_ITEMS', 'MAX_ITEMS', 'MIN_PROPS', 'MAX_PROPS', 'UNIQUE_ITEMS'
    operand: Any
    cost: int            # Peso tropical de CPU para ordenar evaluación (fallo temprano)
    violation_weight: int = 1


@dataclass
class Transition:
    src: int
    token: str                       # Terminal de Σ
    key_match: Optional[str] = None  # Para STRING en posición de clave de objeto
    consume: bool = True             # False = transición determinista guiada por lookahead
    predicates: list[Predicate] = field(default_factory=list)
    dst: int = -1                    # -1 cuando stack_op == StackOp.POP
    stack_op: StackOp = StackOp.NONE
    stack_arg: Any = None
    base_weight: int = 0


@dataclass
class WeightedDPDA:
    states: dict[int, str]
    initial_state: int
    accept_state: int
    transitions: list[Transition]
    pointer_to_entry: dict[str, int] = field(default_factory=dict)

    def transitions_from(self, state: int) -> list[Transition]:
        return [t for t in self.transitions if t.src == state]

    def summary(self) -> str:
        return (
            f"WeightedDPDA(estados={len(self.states)}, "
            f"transiciones={len(self.transitions)}, "
            f"q0={self.initial_state}, F={{{self.accept_state}}})"
        )


class DPDABuilder:
    def __init__(self):
        self._next_id = 0
        self.states: dict[int, str] = {}
        self.transitions: list[Transition] = []
        self.compiled_entries: dict[str, int] = {}
        self.accept_state = self._new_state("S_ACCEPT")
        self.skip_any_entry = self._build_skip_any_value()

    def _new_state(self, label: str) -> int:
        sid = self._next_id
        self._next_id += 1
        self.states[sid] = f"q{sid}:{label}"
        return sid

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
            )
        )

    def _build_skip_any_value(self) -> int:
        """Sub-autómata universal de 8 estados para saltar cualquier valor JSON."""
        q_val = self._new_state("SKIP_VAL")
        q_obj_first = self._new_state("SKIP_OBJ_FIRST")
        q_obj_colon = self._new_state("SKIP_OBJ_COLON")
        q_obj_after = self._new_state("SKIP_OBJ_AFTER")
        q_obj_key = self._new_state("SKIP_OBJ_KEY")
        q_arr_first = self._new_state("SKIP_ARR_FIRST")
        q_arr_after = self._new_state("SKIP_ARR_AFTER")
        q_arr_next = self._new_state("SKIP_ARR_NEXT")

        # Escalares: consumen y hacen POP inmediato
        for tok in ("STRING", "NUMBER", "TRUE", "FALSE", "NULL"):
            self._add_trans(q_val, tok, stack_op=StackOp.POP)

        # Objeto cualquiera
        self._add_trans(q_val, "LBRACE", q_obj_first)
        self._add_trans(q_obj_first, "RBRACE", stack_op=StackOp.POP)
        self._add_trans(q_obj_first, "STRING", q_obj_colon)
        self._add_trans(q_obj_colon, "COLON", q_val, stack_op=StackOp.PUSH, stack_arg=q_obj_after)
        self._add_trans(q_obj_after, "COMMA", q_obj_key)
        self._add_trans(q_obj_after, "RBRACE", stack_op=StackOp.POP)
        self._add_trans(q_obj_key, "STRING", q_obj_colon)

        # Arreglo cualquiera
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
        # El marco inicial Z0 tiene return_state = accept_state
        q0 = self.compile_node(root_ir)
        self._add_trans(self.accept_state, "EOF", self.accept_state)
        return WeightedDPDA(
            states=self.states,
            initial_state=q0,
            accept_state=self.accept_state,
            transitions=self.transitions,
            pointer_to_entry=dict(self.compiled_entries),
        )

    def compile_node(self, ir: SchemaIR) -> int:
        # 1. Resolución de $ref con memoización (cierra recursiones válidas en O(1) estados)
        if ir.ref_target is not None:
            return self.compile_node(ir.ref_target)

        if ir.pointer in self.compiled_entries:
            return self.compiled_entries[ir.pointer]

        # 2. Esquemas booleanos triviales
        if ir.boolean_schema is True:
            self.compiled_entries[ir.pointer] = self.skip_any_entry
            return self.skip_any_entry
        if ir.boolean_schema is False:
            q_fail = self._new_state(f"{ir.pointer}:FALSE")
            self.compiled_entries[ir.pointer] = q_fail
            for tok in FIRST_VALUE_TOKENS:
                self._add_trans(
                    q_fail, tok, self.skip_any_entry, consume=False, base_weight=1
                )
            return q_fail

        allowed = ir.tier_a.allowed_types
        has_obj_structure = bool(ir.tier_a.properties or ir.tier_b.required_mask_map or ir.tier_a.additional_properties is not True)
        has_arr_structure = bool(ir.tier_a.items is not None or ir.tier_b.min_items is not None or ir.tier_b.max_items is not None or ir.tier_c.unique_items)

        # Despacho según tipo estructural
        if allowed == {"object"} or (allowed is None and has_obj_structure):
            return self._compile_object(ir)
        if allowed == {"array"} or (allowed is None and has_arr_structure):
            return self._compile_array(ir)
        if allowed is not None:
            return self._compile_primitive(ir, allowed)

        # Esquema sin restricciones de tipo (acepta cualquier valor JSON)
        self.compiled_entries[ir.pointer] = self.skip_any_entry
        return self.skip_any_entry

    def _compile_object(self, ir: SchemaIR) -> int:
        q_open = self._new_state(f"{ir.pointer}:OBJ_OPEN")
        # Registrar ANTES de compilar hijos para soportar recursión directa/indirecta
        self.compiled_entries[ir.pointer] = q_open

        q_first_key = self._new_state(f"{ir.pointer}:OBJ_FIRST_KEY")
        q_next_key = self._new_state(f"{ir.pointer}:OBJ_NEXT_KEY")
        q_after_val = self._new_state(f"{ir.pointer}:OBJ_AFTER_VAL")

        # Predicados al cerrar el objeto '}' (Tier B: máscara de bits required y conteo de props)
        close_preds: list[Predicate] = []
        if ir.tier_b.required_target_mask > 0:
            close_preds.append(Predicate("REQ_MASK", ir.tier_b.required_target_mask, cost=1))
        if ir.tier_b.min_properties is not None:
            close_preds.append(Predicate("MIN_PROPS", ir.tier_b.min_properties, cost=1))
        if ir.tier_b.max_properties is not None:
            close_preds.append(Predicate("MAX_PROPS", ir.tier_b.max_properties, cost=1))

        self._add_trans(q_open, "LBRACE", q_first_key)
        # Objeto vacío '{}'
        self._add_trans(q_first_key, "RBRACE", predicates=close_preds, stack_op=StackOp.POP)
        # Cierre tras al menos una propiedad
        self._add_trans(q_after_val, "RBRACE", predicates=close_preds, stack_op=StackOp.POP)
        self._add_trans(q_after_val, "COMMA", q_next_key)

        # Despacho de propiedades conocidas
        for prop_name, prop_ir in ir.tier_a.properties.items():
            prop_entry = self.compile_node(prop_ir)
            q_colon = self._new_state(f"{ir.pointer}:COLON_{prop_name}")

            bit = ir.tier_b.required_mask_map.get(prop_name, 0)
            op = StackOp.UPDATE_MASK if bit > 0 else StackOp.NONE

            for key_state in (q_first_key, q_next_key):
                self._add_trans(
                    key_state, "STRING", q_colon, key_match=prop_name, stack_op=op, stack_arg=bit
                )

            # Al leer ':', apilamos q_after_val y saltamos al sub-autómata de la propiedad
            self._add_trans(
                q_colon, "COLON", prop_entry, stack_op=StackOp.PUSH, stack_arg=q_after_val
            )

        # Propiedades adicionales (wildcard key_match=None)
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

        # Al ver el inicio de un elemento, incrementamos reg_count y apilamos q_after_item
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

    def _compile_primitive(self, ir: SchemaIR, allowed: set[str]) -> int:
        q_val = self._new_state(f"{ir.pointer}:VAL")
        self.compiled_entries[ir.pointer] = q_val

        # Mapear tipos JSON Schema -> tokens del lexer + predicados ordenados por peso tropical
        if "string" in allowed:
            preds = [Predicate("TYPE", "string", cost=1)]
            if ir.tier_a.min_length is not None:
                preds.append(Predicate("MIN_LEN", ir.tier_a.min_length, cost=2))
            if ir.tier_a.max_length is not None:
                preds.append(Predicate("MAX_LEN", ir.tier_a.max_length, cost=2))
            if ir.tier_c.pattern is not None:
                preds.append(Predicate("PATTERN", ir.tier_c.pattern, cost=20))
            self._add_trans(q_val, "STRING", predicates=preds, stack_op=StackOp.POP)

        if "number" in allowed or "integer" in allowed:
            num_kind = "integer" if ("integer" in allowed and "number" not in allowed) else "number"
            preds = [Predicate("TYPE", num_kind, cost=1)]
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

        if "boolean" in allowed:
            preds = [Predicate("TYPE", "boolean", cost=1)]
            self._add_trans(q_val, "TRUE", predicates=preds, stack_op=StackOp.POP)
            self._add_trans(q_val, "FALSE", predicates=preds, stack_op=StackOp.POP)

        if "null" in allowed:
            preds = [Predicate("TYPE", "null", cost=1)]
            self._add_trans(q_val, "NULL", predicates=preds, stack_op=StackOp.POP)

        return q_val


# ==============================================================================
# VERIFICACIÓN DE DETERMINISMO Y MINIMIZACIÓN DE ESTADOS
# ==============================================================================

def verify_determinism(dpda: WeightedDPDA) -> list[str]:
    """Verifica que δ(q, a, Z) no tenga transiciones ambiguas."""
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


def minimize_dpda(dpda: WeightedDPDA) -> WeightedDPDA:
    """Minimización de estados por refinamiento de particiones (Hopcroft)."""
    all_states = list(dpda.states.keys())
    # Partición inicial: separar accept_state del resto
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
                    else t.stack_arg
                )
                sig_items.append((
                    t.token,
                    t.key_match,
                    t.consume,
                    tuple(t.predicates),
                    dst_group,
                    t.stack_op,
                    arg_group,
                    t.base_weight,
                ))
            sig = (partition[s], tuple(sig_items))
            if sig not in signatures:
                signatures[sig] = next_group
                next_group += 1
            new_partition[s] = signatures[sig]

        if len(set(new_partition.values())) != len(set(partition.values())):
            changed = True
            partition = new_partition

    # Reconstruir autómata minimizado
    rep_state: dict[int, int] = {}
    new_states: dict[int, str] = {}
    for s in sorted(all_states):
        g = partition[s]
        if g not in rep_state:
            rep_state[g] = g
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
        edge_key = (src_g, t.token, t.key_match, dst_g, t.stack_op, arg_g)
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
                )
            )

    new_ptr_map = {ptr: partition[sid] for ptr, sid in dpda.pointer_to_entry.items()}
    return WeightedDPDA(
        states=new_states,
        initial_state=partition[dpda.initial_state],
        accept_state=partition[dpda.accept_state],
        transitions=new_transitions,
        pointer_to_entry=new_ptr_map,
    )


# ==============================================================================
# SIMULADOR DE REFERENCIA (PARA PROBAR PAYLOADS EN FASE 4)
# ==============================================================================

@dataclass
class StackFrame:
    return_state: int
    reg_mask: int = 0
    reg_count: int = 0

def _eval_predicate(pred: Predicate, tok: dict, frame: Optional[StackFrame]) -> bool:
    lex = tok["lexema"]
    if pred.kind == "TYPE":
        if pred.operand == "integer":
            return tok["token"] == "NUMBER" and "." not in lex and "e" not in lex.lower()
        return True
    if pred.kind == "MIN":
        return float(lex) >= pred.operand
    if pred.kind == "MAX":
        return float(lex) <= pred.operand
    if pred.kind == "MIN_LEN":
        val = json.loads(lex)
        return len(val) >= pred.operand
    if pred.kind == "MAX_LEN":
        val = json.loads(lex)
        return len(val) <= pred.operand
    if pred.kind == "PATTERN":
        val = json.loads(lex)
        return re.search(pred.operand, val) is not None
    if pred.kind == "REQ_MASK":
        return frame is not None and (frame.reg_mask & pred.operand) == pred.operand
    if pred.kind == "MIN_ITEMS":
        return frame is not None and frame.reg_count >= pred.operand
    if pred.kind == "MAX_ITEMS":
        return frame is not None and frame.reg_count <= pred.operand
    return True


def simulate_dpda(dpda: WeightedDPDA, tokens: list[dict]) -> tuple[bool, int, str]:
    """Ejecuta el DPDA ponderado sobre una lista de tokens en una sola pasada."""
    stream = tokens + [{"token": "EOF", "lexema": "", "fila": -1, "col": -1}]
    state = dpda.initial_state
    stack: list[StackFrame] = [StackFrame(return_state=dpda.accept_state)]
    total_weight = 0
    idx = 0

    while idx < len(stream):
        tok = stream[idx]
        tok_type = tok["token"]
        candidates = [t for t in dpda.transitions if t.src == state and t.token == tok_type]

        # Priorizar coincidencia exacta de clave si es STRING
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

        total_weight += chosen.base_weight
        top = stack[-1] if stack else None

        for pred in chosen.predicates:
            if not _eval_predicate(pred, tok, top):
                total_weight += pred.violation_weight

        if chosen.stack_op == StackOp.UPDATE_MASK:
            if top is None:
                return False, total_weight, f"Error de pila en {tok['fila']}:{tok['col']}"
            top.reg_mask |= chosen.stack_arg
            state = chosen.dst
        elif chosen.stack_op == StackOp.PUSH:
            stack.append(StackFrame(return_state=chosen.stack_arg))
            state = chosen.dst
        elif chosen.stack_op == StackOp.INC_AND_PUSH:
            if top is None:
                return False, total_weight, f"Error de pila en {tok['fila']}:{tok['col']}"
            top.reg_count += 1
            stack.append(StackFrame(return_state=chosen.stack_arg))
            state = chosen.dst
        elif chosen.stack_op == StackOp.POP:
            if not stack:
                return False, total_weight, f"Cierre inesperado en {tok['fila']}:{tok['col']}"
            popped = stack.pop()
            state = popped.return_state
        else:
            state = chosen.dst

        if chosen.consume:
            idx += 1

    ok = (state == dpda.accept_state and total_weight == 0)
    return ok, total_weight, ("OK (conforme)" if ok else f"No conforme (violaciones={total_weight})")
