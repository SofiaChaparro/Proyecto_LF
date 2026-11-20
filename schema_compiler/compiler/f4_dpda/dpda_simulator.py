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
MAX_UNIQUE_SLOTS = 256

_FNV_OFFSET_64 = 0xCBF29CE484222325
_FNV_PRIME_64 = 0x100000001B3
_MASK_64 = 0xFFFFFFFFFFFFFFFF


def _fnv1a_bytes_64(data: bytes, h: int = _FNV_OFFSET_64) -> int:
    for b in data:
        h ^= b
        h = (h * _FNV_PRIME_64) & _MASK_64
    return h


def _mix64(x: int) -> int:
    x = ((x ^ (x >> 30)) * 0xBF58476D1CE4E5B9) & _MASK_64
    x = ((x ^ (x >> 27)) * 0x94D049BB133111EB) & _MASK_64
    return (x ^ (x >> 31)) & _MASK_64


def _canonical_number_bytes(lex: str) -> bytes:
    try:
        d = Decimal(lex)
        if d == 0:
            return b"0"
        d_norm = d.normalize()
        if d_norm == d_norm.to_integral_value():
            return str(int(d_norm)).encode("ascii")
        s = format(d_norm, "f")
        if "." in s:
            s = s.rstrip("0").rstrip(".")
        return s.encode("ascii")
    except InvalidOperation:
        return lex.encode("utf-8")


def _hash_scalar_token_64(tok_type: str, lexema: str) -> int:
    if tok_type == "NULL":
        return _mix64(_fnv1a_bytes_64(b"N"))
    if tok_type == "FALSE":
        return _mix64(_fnv1a_bytes_64(b"F"))
    if tok_type == "TRUE":
        return _mix64(_fnv1a_bytes_64(b"T"))
    if tok_type == "NUMBER":
        return _mix64(_fnv1a_bytes_64(_canonical_number_bytes(lexema), _fnv1a_bytes_64(b"#")))
    if tok_type == "STRING":
        raw_bytes = json.loads(lexema).encode("utf-8")
        return _mix64(_fnv1a_bytes_64(raw_bytes, _fnv1a_bytes_64(b"S")))
    return 0


class IncrementalItemHasher:
    """
    Calculador incremental FNV-1a de 64 bits para ítems JSON (escalares, arreglos y objetos).
    Mantiene invarianza al orden de claves en objetos usando suma conmutativa mod 2^64,
    con estado O(profundidad) sin asignación dinámica (paridad 1:1 con C99 y Rust no_std).
    """

    def __init__(self) -> None:
        # Cada entrada: [kind ('O'|'A'), acc_hash, count, pending_key_hash, expect_key]
        self._frames: list[list[Any]] = []
        self.completed_hash: Optional[int] = None

    def feed_token(self, tok_type: str, lexema: str) -> None:
        if tok_type == "LBRACE":
            self._frames.append(["O", 0, 0, 0, True])
            return
        if tok_type == "LBRACKET":
            self._frames.append(["A", _fnv1a_bytes_64(b"["), 0, 0, False])
            return
        if tok_type == "RBRACE":
            _, acc, cnt, _, _ = self._frames.pop()
            h = _mix64(_fnv1a_bytes_64(b"{") ^ acc ^ ((cnt * 0x9E3779B97F4A7C15) & _MASK_64))
            self._emit_value_hash(h)
            return
        if tok_type == "RBRACKET":
            _, acc, cnt, _, _ = self._frames.pop()
            h = _mix64(acc ^ ((cnt * 0x517CC1B727220A95) & _MASK_64))
            self._emit_value_hash(h)
            return
        if tok_type in ("COLON", "COMMA"):
            return

        if self._frames and self._frames[-1][0] == "O" and self._frames[-1][4]:
            self._frames[-1][3] = _hash_scalar_token_64("STRING", lexema)
            self._frames[-1][4] = False
        else:
            vh = _hash_scalar_token_64(tok_type, lexema)
            self._emit_value_hash(vh)

    def _emit_value_hash(self, vh: int) -> None:
        if not self._frames:
            self.completed_hash = vh
            return
        top = self._frames[-1]
        if top[0] == "O":
            pair_h = _mix64(top[3] ^ _mix64(vh))
            top[1] = (top[1] + pair_h) & _MASK_64
            top[2] += 1
            top[4] = True
        else:
            top[1] = _mix64(_fnv1a_bytes_64(top[1].to_bytes(8, "little")) ^ vh)
            top[2] += 1


def _escape_json_pointer_segment(seg: str) -> str:
    return seg.replace("~", "~0").replace("/", "~1")


def _format_json_pointer(stack: list["StackFrame"]) -> str:
    if len(stack) <= 1:
        return "#"
    parts = ["#"]
    for frame in stack[1:]:
        if frame.is_array_item:
            parts.append(str(frame.array_index))
        elif frame.path_segment is not None:
            parts.append(_escape_json_pointer_segment(frame.path_segment))
    return "/".join(parts)


@dataclass
class StackFrame:
    return_state: int
    reg_mask: int = 0
    reg_count: int = 0
    present_keys: set[str] = field(default_factory=set)
    # Seguimiento de JSON Pointer (RFC 6901)
    path_segment: Optional[str] = None
    is_array_item: bool = False
    array_index: int = 0
    pending_key: Optional[str] = None
    # Registros aislados por ID de combinador: {comb_id: ...}
    comb_alive: dict[int, int] = field(default_factory=dict)
    share_comb_with_parent: bool = False
    comb_branch_masks: dict[int, list[int]] = field(default_factory=dict)
    comb_child_failures: dict[tuple[int, int], str] = field(default_factory=dict)
    # Soporte acotado para uniqueItems mediante FNV-1a de 64 bits
    track_unique: bool = False
    seen_hashes: list[int] = field(default_factory=list)
    has_duplicate_item: bool = False
    unique_slots_overflow: bool = False
    is_tracked_item: bool = False
    item_hasher: Optional[IncrementalItemHasher] = None

    def get_alive(self, comb_id: int) -> int:
        return self.comb_alive.setdefault(comb_id, _FULL_BRANCH_MASK)

    def kill_branch(self, comb_id: int, branch_idx: int) -> None:
        self.comb_alive[comb_id] = self.get_alive(comb_id) & ~(1 << branch_idx)

    def get_branch_masks(self, comb_id: int) -> list[int]:
        return self.comb_branch_masks.setdefault(comb_id, [0] * MAX_BRANCHES)


def _token_to_python_scalar(tok: dict) -> Any:
    ttype = tok["token"]
    lex = tok["lexema"]
    if ttype == "STRING":
        return json.loads(lex)
    if ttype == "NUMBER":
        return float(lex) if ("." in lex or "e" in lex.lower()) else int(lex)
    if ttype == "TRUE":
        return True
    if ttype == "FALSE":
        return False
    if ttype == "NULL":
        return None
    return lex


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
        if frame is None:
            return False, "marco de pila ausente para uniqueItems"
        if frame.unique_slots_overflow:
            return (
                False,
                f"arreglo con 'uniqueItems: true' excede el límite de {MAX_UNIQUE_SLOTS} elementos",
            )
        return not frame.has_duplicate_item, "elemento duplicado en arreglo con 'uniqueItems: true'"

    if pred.kind.startswith("COMB_"):
        if frame is None:
            return False, "marco de pila ausente para combinador"
        k, last_kill = pred.operand
        full_mask = (1 << k) - 1
        alive = (frame.get_alive(pred.comb_id) & ~last_kill) & full_mask
        alive_count = alive.bit_count()

        if pred.kind == "COMB_ALL_OF":
            ok = alive == full_mask
            if ok:
                return True, ""
            dead_mask = full_mask & ~alive
            # Si solo falló 1 rama y corresponde a un combinador hijo (envoltura implícita),
            # propagar el diagnóstico directo del combinador interno.
            if dead_mask != 0 and (dead_mask & (dead_mask - 1)) == 0:
                failed_idx = dead_mask.bit_length() - 1
                child_msg = frame.comb_child_failures.get((pred.comb_id, failed_idx))
                if child_msg:
                    return False, child_msg
            return False, f"violación de allOf: {alive_count}/{k} ramas satisfechas"

        if pred.kind == "COMB_ANY_OF":
            ok = alive != 0
            return ok, f"violación de anyOf: 0/{k} ramas satisfechas"

        if pred.kind == "COMB_ONE_OF":
            ok = alive != 0 and (alive & (alive - 1)) == 0
            return (
                ok,
                f"violación de oneOf: {alive_count}/{k} ramas satisfechas (se requiere exactamente 1)",
            )

        if pred.kind == "COMB_NOT":
            ok = alive == 0
            return ok, "violación de 'not': el documento cumplió el sub-esquema negado"

    return True, ""


def _record_consumed_token_for_unique_tracking(stack: list[StackFrame], tok: dict) -> None:
    for frame in stack:
        if frame.is_tracked_item and frame.item_hasher is not None:
            frame.item_hasher.feed_token(tok["token"], tok["lexema"])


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
        ptr_now = _format_json_pointer(stack)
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
                f"Error estructural en {tok['fila']}:{tok['col']} ({ptr_now}): "
                f"token inesperado {tok_type} ('{tok['lexema']}')",
            )

        if chosen.base_weight > 0:
            total_weight += chosen.base_weight
            violations.append(
                f"[{tok['fila']}:{tok['col']} en '{ptr_now}'] propiedad adicional no permitida "
                f"o esquema false ({tok_type} {tok['lexema']})"
            )

        top = stack[-1] if stack else None

        if top is not None and chosen.kill_by_comb:
            for cid, kmask in chosen.kill_by_comb.items():
                top.comb_alive[cid] = top.get_alive(cid) & ~kmask

        for pred in chosen.predicates:
            ok_pred, msg_pred = _eval_predicate(pred, tok, top)
            if not ok_pred:
                if pred.kind.startswith("COMB_") and pred.parent_comb_id >= 0 and top is not None:
                    top.kill_branch(pred.parent_comb_id, pred.parent_branch_idx)
                    top.comb_child_failures[(pred.parent_comb_id, pred.parent_branch_idx)] = msg_pred
                elif pred.comb_id >= 0 and pred.branch_idx >= 0 and top is not None:
                    top.kill_branch(pred.comb_id, pred.branch_idx)
                else:
                    total_weight += pred.violation_weight
                    violations.append(f"[{tok['fila']}:{tok['col']} en '{ptr_now}'] {msg_pred}")

        if chosen.consume:
            _record_consumed_token_for_unique_tracking(stack, tok)

        # Registrar clave de objeto pendiente para el JSON Pointer del próximo PUSH (en COLON)
        if (
            top is not None
            and tok_type == "STRING"
            and chosen.stack_op not in (StackOp.POP, StackOp.PUSH, StackOp.INC_AND_PUSH)
            and (
                chosen.stack_op in (StackOp.UPDATE_MASK, StackOp.RECORD_KEY)
                or "COLON" in dpda.states.get(chosen.dst, "")
            )
        ):
            top.pending_key = json.loads(tok["lexema"])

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
                    f"Desbordamiento de pila en {tok['fila']}:{tok['col']} ({ptr_now}): "
                    f"profundidad de anidamiento excede el límite de {MAX_RUNTIME_STACK_DEPTH} niveles",
                )
            is_intra_comb = (
                ":PROD_" in dpda.states.get(chosen.src, "")
                and ":PROD_" in dpda.states.get(chosen.dst, "")
            )
            inherited_alive = dict(top.comb_alive) if (top and is_intra_comb) else {}
            child_seg = top.pending_key if top else None
            if top is not None:
                top.pending_key = None

            stack.append(
                StackFrame(
                    return_state=chosen.stack_arg,
                    path_segment=child_seg,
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
                    f"Desbordamiento de pila en {tok['fila']}:{tok['col']} ({ptr_now}): "
                    f"profundidad de anidamiento excede el límite de {MAX_RUNTIME_STACK_DEPTH} niveles",
                )
            item_idx = top.reg_count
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
                    is_array_item=True,
                    array_index=item_idx,
                    comb_alive=inherited_alive,
                    share_comb_with_parent=is_intra_comb,
                    is_tracked_item=is_tracked,
                    item_hasher=IncrementalItemHasher() if is_tracked else None,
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
                if popped.is_tracked_item and popped.item_hasher is not None:
                    item_hash = popped.item_hasher.completed_hash
                    if item_hash is not None:
                        if item_hash in parent.seen_hashes:
                            parent.has_duplicate_item = True
                        elif len(parent.seen_hashes) >= MAX_UNIQUE_SLOTS:
                            parent.unique_slots_overflow = True
                        else:
                            parent.seen_hashes.append(item_hash)
            state = popped.return_state

        else:
            state = chosen.dst

        if chosen.consume:
            idx += 1

    ok = state == dpda.accept_state and total_weight == 0
    detalle = "OK (conforme)" if ok else f"Violaciones ({total_weight}): " + " | ".join(violations)
    return ok, total_weight, detalle
