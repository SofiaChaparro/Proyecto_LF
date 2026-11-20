from dataclasses import dataclass, field
from decimal import Decimal, InvalidOperation
import json
from typing import Any, Optional

from compiler.f4_dpda.dpda_model import (
    MAX_BRANCHES,
    MAX_RUNTIME_STACK_DEPTH,
    Predicate,
    StackOp,
    Transition,
    WeightedDPDA,
)
from compiler.f4_dpda.regex_afd import StaticDFA

_FULL_BRANCH_MASK = (1 << MAX_BRANCHES) - 1


@dataclass
class StackFrame:
    return_state: int
    reg_mask: int = 0
    reg_count: int = 0
    present_keys: set[str] = field(default_factory=set)
    # Registros aislados por ID de combinador: {comb_id: ...}
    comb_alive: dict[int, int] = field(default_factory=dict)
    share_comb_with_parent: bool = False
    # Soporte para uniqueItems en arreglos
    track_unique: bool = False
    seen_items: set[str] = field(default_factory=set)
    has_duplicate_item: bool = False
    is_tracked_item: bool = False
    item_tokens: list[tuple[str, Any]] = field(default_factory=list)
    comb_branch_masks: dict[int, list[int]] = field(default_factory=dict)

    def get_alive(self, comb_id: int) -> int:
        return self.comb_alive.setdefault(comb_id, _FULL_BRANCH_MASK)

    def kill_branch(self, comb_id: int, branch_idx: int) -> None:
        self.comb_alive[comb_id] = self.get_alive(comb_id) & ~(1 << branch_idx)

    def get_branch_masks(self, comb_id: int) -> list[int]:
        return self.comb_branch_masks.setdefault(comb_id, [0] * MAX_BRANCHES)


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


def _canonicalize_token_stream(tokens: list[tuple[str, Any]]) -> str:
    """Canonicaliza un ítem JSON (escalar, objeto o arreglo) para comparación exacta en uniqueItems."""
    idx = 0
    n = len(tokens)

    def parse_val() -> str:
        nonlocal idx
        if idx >= n:
            return "null"
        ttype, val = tokens[idx]
        idx += 1
        if ttype == "STRING":
            return f"s:{json.dumps(val, ensure_ascii=False)}"
        if ttype == "NUMBER":
            try:
                d = Decimal(str(val)).normalize()
                return f"n:{d}"
            except InvalidOperation:
                return f"n:{val}"
        if ttype == "TRUE":
            return "b:true"
        if ttype == "FALSE":
            return "b:false"
        if ttype == "NULL":
            return "null"
        if ttype == "LBRACKET":
            items: list[str] = []
            if idx < n and tokens[idx][0] == "RBRACKET":
                idx += 1
                return "[]"
            while idx < n:
                items.append(parse_val())
                if idx < n and tokens[idx][0] == "COMMA":
                    idx += 1
                    continue
                if idx < n and tokens[idx][0] == "RBRACKET":
                    idx += 1
                    break
                break
            return "[" + ",".join(items) + "]"
        if ttype == "LBRACE":
            pairs: list[tuple[str, str]] = []
            if idx < n and tokens[idx][0] == "RBRACE":
                idx += 1
                return "{}"
            while idx < n:
                if tokens[idx][0] == "STRING":
                    k = str(tokens[idx][1])
                    idx += 1
                else:
                    k = ""
                if idx < n and tokens[idx][0] == "COLON":
                    idx += 1
                v_canon = parse_val()
                pairs.append((k, v_canon))
                if idx < n and tokens[idx][0] == "COMMA":
                    idx += 1
                    continue
                if idx < n and tokens[idx][0] == "RBRACE":
                    idx += 1
                    break
                break
            pairs.sort(key=lambda x: x[0])
            return "{" + ",".join(f"{json.dumps(k)}:{v}" for k, v in pairs) + "}"
        return f"{ttype}:{val}"

    return parse_val()


def _eval_predicate(pred: Predicate, tok: dict, frame: Optional[StackFrame]) -> tuple[bool, str]:
    lex = tok["lexema"]
    if pred.kind == "TYPE":
        if pred.operand == "integer":
            ok = tok["token"] == "NUMBER" and "." not in lex and "e" not in lex.lower()
            return ok, f"se esperaba 'integer', recibido '{lex}'"
        return True, ""

    if pred.kind == "CONST":
        ok = _token_to_python_scalar(tok) == pred.operand
        return ok, f"valor distinto a const={pred.operand!r}"

    if pred.kind == "ENUM":
        ok = _token_to_python_scalar(tok) in pred.operand
        return ok, f"valor no pertenece a enum={pred.operand!r}"

    if pred.kind == "MIN":
        ok = float(lex) >= pred.operand
        return ok, f"{lex} < minimum({pred.operand})"

    if pred.kind == "MAX":
        ok = float(lex) <= pred.operand
        return ok, f"{lex} > maximum({pred.operand})"

    if pred.kind == "EX_MIN":
        ok = float(lex) > pred.operand
        return ok, f"{lex} <= exclusiveMinimum({pred.operand})"

    if pred.kind == "EX_MAX":
        ok = float(lex) < pred.operand
        return ok, f"{lex} >= exclusiveMaximum({pred.operand})"

    if pred.kind == "MULT_OF":
        try:
            ok = (Decimal(lex) % Decimal(str(pred.operand))) == 0
        except InvalidOperation:
            ok = False
        return ok, f"{lex} no es múltiplo de {pred.operand}"

    if pred.kind == "MIN_LEN":
        s_len = len(json.loads(lex))
        return s_len >= pred.operand, f"longitud {s_len} < minLength({pred.operand})"

    if pred.kind == "MAX_LEN":
        s_len = len(json.loads(lex))
        return s_len <= pred.operand, f"longitud {s_len} > maxLength({pred.operand})"

    if pred.kind == "PATTERN":
        dfa: StaticDFA = pred.operand
        ok = dfa.matches(json.loads(lex))
        return ok, f"no cumple patrón '{dfa.pattern}'"

    if pred.kind == "REQ_MASK":
        if frame is None:
            return False, "marco de pila ausente para required"
        target_mask, mask_map, ptr = pred.operand
        if pred.comb_id >= 0:
            mask = frame.get_branch_masks(pred.comb_id)[pred.branch_idx]
        else:
            mask = frame.reg_mask
        ok = (mask & target_mask) == target_mask
        if ok:
            return True, ""
        missing = [k for k, bit in mask_map.items() if (mask & bit) == 0]
        return False, f"faltan propiedades obligatorias en '{ptr}': {missing}"

    if pred.kind == "MIN_PROPS":
        cnt = len(frame.present_keys) if frame else 0
        return cnt >= pred.operand, f"propiedades {cnt} < minProperties({pred.operand})"

    if pred.kind == "MAX_PROPS":
        cnt = len(frame.present_keys) if frame else 0
        return cnt <= pred.operand, f"propiedades {cnt} > maxProperties({pred.operand})"

    if pred.kind == "DEPENDENT_REQ":
        if frame is None:
            return False, "marco de pila ausente para dependentRequired"
        for trigger_key, req_list in pred.operand.items():
            if trigger_key in frame.present_keys:
                missing = [rk for rk in req_list if rk not in frame.present_keys]
                if missing:
                    return (
                        False,
                        f"'{trigger_key}' requiere las propiedades dependientes {missing}",
                    )
        return True, ""

    if pred.kind == "MIN_ITEMS":
        cnt = frame.reg_count if frame else 0
        return cnt >= pred.operand, f"elementos {cnt} < minItems({pred.operand})"

    if pred.kind == "MAX_ITEMS":
        cnt = frame.reg_count if frame else 0
        return cnt <= pred.operand, f"elementos {cnt} > maxItems({pred.operand})"

    if pred.kind == "UNIQUE_ITEMS":
        ok = frame is not None and not frame.has_duplicate_item
        return ok, "elemento duplicado en arreglo con 'uniqueItems: true'"

    if pred.kind.startswith("COMB_"):
        if frame is None:
            return False, "marco de pila ausente para combinador"
        k, last_kill = pred.operand
        full_mask = (1 << k) - 1
        alive = (frame.get_alive(pred.comb_id) & ~last_kill) & full_mask
        alive_count = alive.bit_count()

        if pred.kind == "COMB_ALL_OF":
            ok = alive == full_mask
            return ok, f"violación de allOf: {alive_count}/{k} ramas satisfechas"
        if pred.kind == "COMB_ANY_OF":
            ok = alive != 0
            return ok, f"violación de anyOf: 0/{k} ramas satisfechas"
        if pred.kind == "COMB_ONE_OF":
            ok = alive != 0 and (alive & (alive - 1)) == 0
            return ok, f"violación de oneOf: {alive_count}/{k} ramas satisfechas (se requiere exactamente 1)"
        if pred.kind == "COMB_NOT":
            ok = alive == 0
            return ok, "violación de 'not': el documento cumplió el sub-esquema negado"

    return True, ""


def _record_consumed_token_for_unique_tracking(stack: list[StackFrame], tok: dict) -> None:
    """Almacena el token consumido en el marco de ítem de arreglo más cercano si está activo."""
    ttype = tok["token"]
    if ttype == "EOF":
        return
    val = _token_to_python_scalar(tok) if ttype in ("STRING", "NUMBER", "TRUE", "FALSE", "NULL") else None
    for frame in reversed(stack):
        if frame.is_tracked_item:
            frame.item_tokens.append((ttype, val))
            break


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
            total_weight += 1
            return (
                False,
                total_weight,
                f"Error estructural en {tok['fila']}:{tok['col']}: token inesperado {tok_type} ('{tok['lexema']}')",
            )

        if chosen.base_weight > 0:
            total_weight += chosen.base_weight
            violations.append(
                f"[{tok['fila']}:{tok['col']}] propiedad adicional no permitida o esquema false ({tok_type} {tok['lexema']})"
            )

        top = stack[-1] if stack else None

        if top is not None and chosen.kill_by_comb:
            for cid, kmask in chosen.kill_by_comb.items():
                top.comb_alive[cid] = top.get_alive(cid) & ~kmask

        for pred in chosen.predicates:
            ok_pred, msg_pred = _eval_predicate(pred, tok, top)
            if not ok_pred:
                if pred.kind.startswith("COMB_") and pred.parent_comb_id >= 0 and top is not None:
                    # Combinador anidado falló -> mata su rama correspondiente en el combinador padre
                    top.kill_branch(pred.parent_comb_id, pred.parent_branch_idx)
                elif pred.comb_id >= 0 and pred.branch_idx >= 0 and top is not None:
                    # Predicado hoja falló -> mata su rama en el combinador local
                    top.kill_branch(pred.comb_id, pred.branch_idx)
                else:
                    total_weight += pred.violation_weight
                    violations.append(f"[{tok['fila']}:{tok['col']}] {msg_pred}")

        if chosen.consume:
            _record_consumed_token_for_unique_tracking(stack, tok)

        if chosen.stack_op in (StackOp.UPDATE_MASK, StackOp.RECORD_KEY):
            if top is None:
                return False, max(total_weight, 1), f"Error de pila en {tok['fila']}:{tok['col']}"
            if tok_type == "STRING":
                top.present_keys.add(json.loads(tok["lexema"]))

            if chosen.stack_op == StackOp.UPDATE_MASK:
                if isinstance(chosen.stack_arg, dict):
                    for cid, bmap in chosen.stack_arg.items():
                        masks = top.get_branch_masks(cid)
                        for b_idx, bit in bmap.items():
                            masks[b_idx] |= int(bit)
                else:
                    top.reg_mask |= int(chosen.stack_arg)
            state = chosen.dst

        elif chosen.stack_op == StackOp.PUSH:
            if len(stack) >= MAX_RUNTIME_STACK_DEPTH:
                return (
                    False,
                    max(total_weight, 1),
                    f"Desbordamiento de pila en {tok['fila']}:{tok['col']}: "
                    f"profundidad de anidamiento excede el límite de {MAX_RUNTIME_STACK_DEPTH} niveles",
                )
            is_intra_comb = (
                ":PROD_" in dpda.states.get(chosen.src, "")
                and ":PROD_" in dpda.states.get(chosen.dst, "")
            )
            inherited_alive = dict(top.comb_alive) if (top and is_intra_comb) else {}
            stack.append(
                StackFrame(
                    return_state=chosen.stack_arg,
                    comb_alive=inherited_alive,
                    share_comb_with_parent=is_intra_comb,
                )
            )
            state = chosen.dst

        elif chosen.stack_op == StackOp.INC_AND_PUSH:
            if top is None:
                return False, max(total_weight, 1), f"Error de pila en {tok['fila']}:{tok['col']}"
            if len(stack) >= MAX_RUNTIME_STACK_DEPTH:
                return (
                    False,
                    max(total_weight, 1),
                    f"Desbordamiento de pila en {tok['fila']}:{tok['col']}: "
                    f"profundidad de anidamiento excede el límite de {MAX_RUNTIME_STACK_DEPTH} niveles",
                )
            top.reg_count += 1
            if isinstance(chosen.stack_arg, dict):
                ret_state = chosen.stack_arg["return_state"]
                is_tracked = bool(chosen.stack_arg.get("track_unique", False))
            else:
                ret_state = chosen.stack_arg
                is_tracked = bool(top.track_unique)

            is_intra_comb = (
                ":PROD_" in dpda.states.get(chosen.src, "")
                and ":PROD_" in dpda.states.get(chosen.dst, "")
            )
            inherited_alive = dict(top.comb_alive) if is_intra_comb else {}
            stack.append(
                StackFrame(
                    return_state=ret_state,
                    comb_alive=inherited_alive,
                    share_comb_with_parent=is_intra_comb,
                    is_tracked_item=is_tracked,
                )
            )
            state = chosen.dst

        elif chosen.stack_op == StackOp.POP:
            if not stack:
                return False, max(total_weight, 1), f"Cierre inesperado en {tok['fila']}:{tok['col']}"
            popped = stack.pop()
            if stack:
                parent = stack[-1]
                if popped.share_comb_with_parent:
                    for cid, child_mask in popped.comb_alive.items():
                        if cid in parent.comb_alive:
                            parent.comb_alive[cid] &= child_mask
                if popped.is_tracked_item:
                    canon_item = _canonicalize_token_stream(popped.item_tokens)
                    if canon_item in parent.seen_items:
                        parent.has_duplicate_item = True
                    else:
                        parent.seen_items.add(canon_item)
            state = popped.return_state

        else:
            state = chosen.dst

        if chosen.consume:
            idx += 1

    ok = state == dpda.accept_state and total_weight == 0
    detalle = "OK (conforme)" if ok else f"Violaciones ({total_weight}): " + " | ".join(violations)
    return ok, total_weight, detalle
