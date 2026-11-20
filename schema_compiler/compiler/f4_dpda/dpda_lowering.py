from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from enum import IntEnum
from typing import Any

from compiler.f4_dpda.dpda_model import StackOp, WeightedDPDA
from compiler.f4_dpda.regex_afd import StaticDFA


class TokenCode(IntEnum):
    EOF = 0
    LBRACE = 1
    RBRACE = 2
    LBRACKET = 3
    RBRACKET = 4
    COLON = 5
    COMMA = 6
    STRING = 7
    NUMBER = 8
    TRUE = 9
    FALSE = 10
    NULL = 11


TOKEN_NAME_TO_CODE: dict[str, TokenCode] = {t.name: t for t in TokenCode}


class StackOpCode(IntEnum):
    NONE = 0
    PUSH = 1
    POP = 2
    UPDATE_MASK = 3
    INC_AND_PUSH = 4
    RECORD_KEY = 5


STACK_OP_TO_CODE: dict[StackOp, StackOpCode] = {
    StackOp.NONE: StackOpCode.NONE,
    StackOp.PUSH: StackOpCode.PUSH,
    StackOp.POP: StackOpCode.POP,
    StackOp.UPDATE_MASK: StackOpCode.UPDATE_MASK,
    StackOp.INC_AND_PUSH: StackOpCode.INC_AND_PUSH,
    StackOp.RECORD_KEY: StackOpCode.RECORD_KEY,
}


class ScalarKind(IntEnum):
    NULL = 0
    BOOL = 1
    INT = 2
    FLOAT = 3
    STRING = 4


class PredOpCode(IntEnum):
    TYPE_INTEGER = 1
    CONST = 2
    ENUM = 3
    MIN = 4
    MAX = 5
    EX_MIN = 6
    EX_MAX = 7
    MULT_OF = 8
    MIN_LEN = 9
    MAX_LEN = 10
    PATTERN = 11
    REQ_MASK = 12
    MIN_PROPS = 13
    MAX_PROPS = 14
    DEPENDENT_REQ = 15
    MIN_ITEMS = 16
    MAX_ITEMS = 17
    UNIQUE_ITEMS = 18
    COMB_ALL_OF = 19
    COMB_ANY_OF = 20
    COMB_ONE_OF = 21
    COMB_NOT = 22


@dataclass(frozen=True)
class LoweredScalar:
    kind: ScalarKind
    int_val: int = 0
    float_val: float = 0.0
    str_id: int = -1


@dataclass(frozen=True)
class LoweredMultOf:
    """Divisor decimal exacto: mantissa * 10^(-scale) para aritmética entera en C/Rust."""
    mantissa: int
    scale: int


@dataclass(frozen=True)
class LoweredReqMaskEntry:
    key_str_id: int
    bit_mask: int


@dataclass(frozen=True)
class LoweredReqMask:
    target_mask: int
    pointer_str_id: int
    entries_offset: int
    entries_len: int


@dataclass(frozen=True)
class LoweredDepReqRule:
    trigger_key_id: int
    req_keys_offset: int
    req_keys_len: int


@dataclass(frozen=True)
class LoweredKillEntry:
    comb_id: int
    kill_mask: int


@dataclass(frozen=True)
class LoweredBranchMaskUpdate:
    comb_id: int
    branch_idx: int
    bit_mask: int


@dataclass(frozen=True)
class LoweredPredicate:
    opcode: PredOpCode
    operand_a: int
    operand_b: int
    cost: int
    comb_id: int
    branch_idx: int
    parent_comb_id: int
    parent_branch_idx: int
    violation_weight: int


@dataclass(frozen=True)
class LoweredTransition:
    src: int
    token: TokenCode
    key_str_id: int          # -1 si key_match is None
    consume: bool
    dst: int                 # -1 si es POP
    stack_op: StackOpCode
    stack_arg: int           # return_state para PUSH/INC_AND_PUSH
    track_unique: bool       # Flag de rastreo uniqueItems en INC_AND_PUSH
    mask_mode: int           # 0=ninguno, 1=máscara directa (mask_val), 2=slice en branch_mask_pool
    mask_val: int            # Máscara directa uint64 cuando mask_mode == 1
    mask_offset: int         # Offset en branch_mask_pool cuando mask_mode == 2
    mask_len: int            # Longitud en branch_mask_pool cuando mask_mode == 2
    base_weight: int
    kill_offset: int
    kill_len: int
    pred_offset: int
    pred_len: int


@dataclass(frozen=True)
class LoweredDFA:
    dfa_id: int
    pattern_str_id: int
    num_states: int
    initial_state: int
    accept_mask_words: tuple[int, ...]        # Bitset uint64[] de estados de aceptación
    ascii_to_class: tuple[int, ...]           # 128 entradas
    unicode_class: int
    num_classes: int
    extra_unicode_codes: tuple[int, ...]      # Ordenado ascendente para búsqueda binaria en C/Rust
    extra_unicode_classes: tuple[int, ...]
    transitions: tuple[int, ...]              # Matriz plana [state * num_classes + class] -> dst


@dataclass(frozen=True)
class LoweredDPDA:
    """
    Representación intermedia plana (IR de bajo nivel) de WeightedDPDA.
    Todos los operandos están resueltos a índices enteros sobre pools constantes
    listos para volcarse en C99 (<stdint.h>) y Rust (#![no_std]).
    """
    num_states: int
    initial_state: int
    accept_state: int
    state_labels: tuple[str, ...]
    state_pointers: tuple[str, ...]
    state_trans_offset: tuple[int, ...]
    state_trans_len: tuple[int, ...]
    transitions: tuple[LoweredTransition, ...]
    predicates: tuple[LoweredPredicate, ...]
    kill_entries: tuple[LoweredKillEntry, ...]
    branch_mask_updates: tuple[LoweredBranchMaskUpdate, ...]
    string_pool: tuple[str, ...]
    scalar_pool: tuple[LoweredScalar, ...]
    float_pool: tuple[float, ...]
    mult_of_pool: tuple[LoweredMultOf, ...]
    req_mask_pool: tuple[LoweredReqMask, ...]
    req_mask_entries: tuple[LoweredReqMaskEntry, ...]
    dep_req_rules: tuple[LoweredDepReqRule, ...]
    dep_req_targets: tuple[int, ...]
    dfas: tuple[LoweredDFA, ...]

    def static_table_bytes(self) -> int:
        """Calcula el tamaño exacto en bytes de las tablas constantes en C/Rust."""
        total = 0
        total += len(self.state_trans_offset) * 4
        total += len(self.state_trans_len) * 2
        total += len(self.transitions) * 40
        total += len(self.predicates) * 24
        total += len(self.kill_entries) * 4
        total += len(self.branch_mask_updates) * 12
        total += sum(len(s.encode("utf-8")) + 1 for s in self.string_pool)
        total += len(self.string_pool) * 8
        total += len(self.scalar_pool) * 16
        total += len(self.float_pool) * 8
        total += len(self.mult_of_pool) * 16
        total += len(self.req_mask_pool) * 16
        total += len(self.req_mask_entries) * 12
        total += len(self.dep_req_rules) * 8
        total += len(self.dep_req_targets) * 4
        for d in self.dfas:
            total += len(d.accept_mask_words) * 8
            total += 128 * 2
            total += len(d.extra_unicode_codes) * 4
            total += len(d.extra_unicode_classes) * 2
            total += len(d.transitions) * 2
        return total


def _extract_pointer_from_label(label: str) -> str:
    # Formato típico de DPDABuilder: "q12:#/$defs/NodoExpr:OBJ_OPEN" o "q0:S_ACCEPT"
    if ":" not in label:
        return "#"
    rest = label.split(":", 1)[1]
    if rest.startswith("#"):
        return rest.split(":", 1)[0]
    return "#"


def _decimal_to_scaled_int(val: Any) -> LoweredMultOf:
    try:
        d = Decimal(str(val)).normalize()
    except InvalidOperation:
        return LoweredMultOf(mantissa=1, scale=0)
    sign, digits, exp = d.as_tuple()
    mantissa = int("".join(str(x) for x in digits)) if digits else 0
    if sign:
        mantissa = -mantissa
    if exp >= 0:
        return LoweredMultOf(mantissa=mantissa * (10 ** exp), scale=0)
    return LoweredMultOf(mantissa=mantissa, scale=-exp)


def lower_dpda(dpda: WeightedDPDA) -> LoweredDPDA:
    """Baja un WeightedDPDA de Fase 4 a tablas planas de enteros para Fase 5 (C/Rust/WASM)."""
    string_list: list[str] = []
    string_index: dict[str, int] = {}

    def intern_str(s: str) -> int:
        if s not in string_index:
            string_index[s] = len(string_list)
            string_list.append(s)
        return string_index[s]

    scalar_list: list[LoweredScalar] = []
    scalar_index: dict[tuple[Any, ...], int] = {}

    def intern_scalar(val: Any) -> int:
        if val is None:
            key = (ScalarKind.NULL, 0)
            entry = LoweredScalar(kind=ScalarKind.NULL)
        elif isinstance(val, bool):
            ival = 1 if val else 0
            key = (ScalarKind.BOOL, ival)
            entry = LoweredScalar(kind=ScalarKind.BOOL, int_val=ival)
        elif isinstance(val, int):
            key = (ScalarKind.INT, val)
            entry = LoweredScalar(kind=ScalarKind.INT, int_val=val)
        elif isinstance(val, float):
            key = (ScalarKind.FLOAT, val)
            entry = LoweredScalar(kind=ScalarKind.FLOAT, float_val=val)
        else:
            sid = intern_str(str(val))
            key = (ScalarKind.STRING, sid)
            entry = LoweredScalar(kind=ScalarKind.STRING, str_id=sid)

        if key not in scalar_index:
            scalar_index[key] = len(scalar_list)
            scalar_list.append(entry)
        return scalar_index[key]

    float_list: list[float] = []
    float_index: dict[float, int] = {}

    def intern_float(v: Any) -> int:
        fv = float(v)
        if fv not in float_index:
            float_index[fv] = len(float_list)
            float_list.append(fv)
        return float_index[fv]

    mult_of_list: list[LoweredMultOf] = []
    mult_of_index: dict[LoweredMultOf, int] = {}

    def intern_mult_of(v: Any) -> int:
        item = _decimal_to_scaled_int(v)
        if item not in mult_of_index:
            mult_of_index[item] = len(mult_of_list)
            mult_of_list.append(item)
        return mult_of_index[item]

    # Bajar StaticDFAs
    dfa_pattern_to_id: dict[str, int] = {}
    lowered_dfas: list[LoweredDFA] = []
    for idx, dfa in enumerate(dpda.compiled_dfas):
        dfa_pattern_to_id[dfa.pattern] = idx
        pat_sid = intern_str(dfa.pattern)
        num_words = max(1, (dfa.num_states + 63) // 64)
        words = [0] * num_words
        for acc_s in dfa.accept_states:
            words[acc_s >> 6] |= 1 << (acc_s & 63)
        sorted_extra = sorted(dfa.extra_unicode_classes, key=lambda p: p[0])
        flat_trans = tuple(dst for row in dfa.transitions for dst in row)
        lowered_dfas.append(
            LoweredDFA(
                dfa_id=idx,
                pattern_str_id=pat_sid,
                num_states=dfa.num_states,
                initial_state=dfa.initial_state,
                accept_mask_words=tuple(words),
                ascii_to_class=tuple(dfa.ascii_to_class),
                unicode_class=dfa.unicode_class,
                num_classes=dfa.num_classes,
                extra_unicode_codes=tuple(c for c, _ in sorted_extra),
                extra_unicode_classes=tuple(cls for _, cls in sorted_extra),
                transitions=flat_trans,
            )
        )

    req_mask_pool: list[LoweredReqMask] = []
    req_mask_entries: list[LoweredReqMaskEntry] = []
    dep_req_rules: list[LoweredDepReqRule] = []
    dep_req_targets: list[int] = []
    kill_entries: list[LoweredKillEntry] = []
    branch_mask_updates: list[LoweredBranchMaskUpdate] = []
    predicates_pool: list[LoweredPredicate] = []

    def lower_predicate(p) -> LoweredPredicate:
        kind = p.kind
        op_a = 0
        op_b = 0

        if kind == "TYPE":
            opcode = PredOpCode.TYPE_INTEGER
            op_a = 1 if p.operand == "integer" else 0
        elif kind == "CONST":
            opcode = PredOpCode.CONST
            op_a = intern_scalar(p.operand)
        elif kind == "ENUM":
            opcode = PredOpCode.ENUM
            op_a = len(scalar_list)
            vals = tuple(p.operand)
            op_b = len(vals)
            for v in vals:
                # Permitir duplicados contiguos en el slice de enum
                if v is None:
                    scalar_list.append(LoweredScalar(kind=ScalarKind.NULL))
                elif isinstance(v, bool):
                    scalar_list.append(LoweredScalar(kind=ScalarKind.BOOL, int_val=1 if v else 0))
                elif isinstance(v, int):
                    scalar_list.append(LoweredScalar(kind=ScalarKind.INT, int_val=v))
                elif isinstance(v, float):
                    scalar_list.append(LoweredScalar(kind=ScalarKind.FLOAT, float_val=v))
                else:
                    scalar_list.append(LoweredScalar(kind=ScalarKind.STRING, str_id=intern_str(str(v))))
        elif kind in ("MIN", "MAX", "EX_MIN", "EX_MAX"):
            opcode = PredOpCode[kind]
            op_a = intern_float(p.operand)
        elif kind == "MULT_OF":
            opcode = PredOpCode.MULT_OF
            op_a = intern_mult_of(p.operand)
        elif kind == "MIN_LEN":
            opcode = PredOpCode.MIN_LEN
            op_a = int(p.operand)
        elif kind == "MAX_LEN":
            opcode = PredOpCode.MAX_LEN
            op_a = int(p.operand)
        elif kind == "PATTERN":
            opcode = PredOpCode.PATTERN
            dfa_obj: StaticDFA = p.operand
            op_a = dfa_pattern_to_id[dfa_obj.pattern]
        elif kind == "REQ_MASK":
            opcode = PredOpCode.REQ_MASK
            target_mask, mask_map, ptr = p.operand
            ptr_sid = intern_str(ptr)
            ent_off = len(req_mask_entries)
            for k_name, bit in sorted(mask_map.items(), key=lambda item: item[1]):
                req_mask_entries.append(
                    LoweredReqMaskEntry(key_str_id=intern_str(k_name), bit_mask=int(bit))
                )
            op_a = len(req_mask_pool)
            req_mask_pool.append(
                LoweredReqMask(
                    target_mask=int(target_mask),
                    pointer_str_id=ptr_sid,
                    entries_offset=ent_off,
                    entries_len=len(mask_map),
                )
            )
        elif kind == "MIN_PROPS":
            opcode = PredOpCode.MIN_PROPS
            op_a = int(p.operand)
        elif kind == "MAX_PROPS":
            opcode = PredOpCode.MAX_PROPS
            op_a = int(p.operand)
        elif kind == "DEPENDENT_REQ":
            opcode = PredOpCode.DEPENDENT_REQ
            op_a = len(dep_req_rules)
            dep_map: dict[str, list[str]] = p.operand
            op_b = len(dep_map)
            for trig_k, req_ks in dep_map.items():
                t_off = len(dep_req_targets)
                for rk in req_ks:
                    dep_req_targets.append(intern_str(rk))
                dep_req_rules.append(
                    LoweredDepReqRule(
                        trigger_key_id=intern_str(trig_k),
                        req_keys_offset=t_off,
                        req_keys_len=len(req_ks),
                    )
                )
        elif kind == "MIN_ITEMS":
            opcode = PredOpCode.MIN_ITEMS
            op_a = int(p.operand)
        elif kind == "MAX_ITEMS":
            opcode = PredOpCode.MAX_ITEMS
            op_a = int(p.operand)
        elif kind == "UNIQUE_ITEMS":
            opcode = PredOpCode.UNIQUE_ITEMS
            op_a = 1
        elif kind in ("COMB_ALL_OF", "COMB_ANY_OF", "COMB_ONE_OF", "COMB_NOT"):
            opcode = PredOpCode[kind]
            k, last_kill = p.operand
            op_a = int(k)
            op_b = int(last_kill)
        else:
            raise ValueError(f"Predicado no soportado en lowering: {kind!r}")

        return LoweredPredicate(
            opcode=opcode,
            operand_a=op_a,
            operand_b=op_b,
            cost=p.cost,
            comb_id=p.comb_id,
            branch_idx=p.branch_idx,
            parent_comb_id=p.parent_comb_id,
            parent_branch_idx=p.parent_branch_idx,
            violation_weight=p.violation_weight,
        )

    # Compactar IDs de estado en 0 .. num_states - 1 por seguridad
    sorted_sids = sorted(dpda.states.keys())
    sid_remap = {old_sid: new_sid for new_sid, old_sid in enumerate(sorted_sids)}
    num_states = len(sorted_sids)

    state_labels = tuple(dpda.states[old_sid] for old_sid in sorted_sids)
    state_pointers = tuple(_extract_pointer_from_label(lbl) for lbl in state_labels)

    # Agrupar y ordenar transiciones por (src_remapped, token_code, key_match específica primero)
    trans_by_src: dict[int, list[Any]] = {s: [] for s in range(num_states)}
    for t in dpda.transitions:
        if t.src in sid_remap:
            trans_by_src[sid_remap[t.src]].append(t)

    lowered_transitions: list[LoweredTransition] = []
    state_trans_offset: list[int] = []
    state_trans_len: list[int] = []

    for s in range(num_states):
        group = trans_by_src[s]
        # Claves específicas (key_match != None) primero para despacho determinista O(1)/binario
        group.sort(
            key=lambda tr: (
                int(TOKEN_NAME_TO_CODE[tr.token]),
                0 if tr.key_match is not None else 1,
                tr.key_match or "",
            )
        )
        state_trans_offset.append(len(lowered_transitions))
        state_trans_len.append(len(group))

        for t in group:
            key_sid = intern_str(t.key_match) if t.key_match is not None else -1
            op_code = STACK_OP_TO_CODE[t.stack_op]
            dst_remapped = sid_remap[t.dst] if t.dst in sid_remap else -1

            s_arg = 0
            track_u = False
            m_mode = 0
            m_val = 0
            m_off = 0
            m_len = 0

            if t.stack_op == StackOp.PUSH:
                s_arg = sid_remap[t.stack_arg] if t.stack_arg in sid_remap else -1
            elif t.stack_op == StackOp.INC_AND_PUSH:
                if isinstance(t.stack_arg, dict):
                    raw_ret = t.stack_arg["return_state"]
                    s_arg = sid_remap[raw_ret] if raw_ret in sid_remap else -1
                    track_u = bool(t.stack_arg.get("track_unique", False))
                else:
                    s_arg = sid_remap[t.stack_arg] if t.stack_arg in sid_remap else -1
            elif t.stack_op == StackOp.UPDATE_MASK:
                if isinstance(t.stack_arg, dict):
                    m_mode = 2
                    m_off = len(branch_mask_updates)
                    for cid, bmap in sorted(t.stack_arg.items()):
                        for b_idx, bit in sorted(bmap.items()):
                            branch_mask_updates.append(
                                LoweredBranchMaskUpdate(
                                    comb_id=int(cid), branch_idx=int(b_idx), bit_mask=int(bit)
                                )
                            )
                    m_len = len(branch_mask_updates) - m_off
                else:
                    m_mode = 1
                    m_val = int(t.stack_arg)

            k_off = len(kill_entries)
            for cid, kmask in sorted(t.kill_by_comb.items()):
                kill_entries.append(LoweredKillEntry(comb_id=int(cid), kill_mask=int(kmask)))
            k_len = len(kill_entries) - k_off

            p_off = len(predicates_pool)
            for p in t.predicates:
                predicates_pool.append(lower_predicate(p))
            p_len = len(predicates_pool) - p_off

            lowered_transitions.append(
                LoweredTransition(
                    src=s,
                    token=TOKEN_NAME_TO_CODE[t.token],
                    key_str_id=key_sid,
                    consume=t.consume,
                    dst=dst_remapped,
                    stack_op=op_code,
                    stack_arg=s_arg,
                    track_unique=track_u,
                    mask_mode=m_mode,
                    mask_val=m_val,
                    mask_offset=m_off,
                    mask_len=m_len,
                    base_weight=t.base_weight,
                    kill_offset=k_off,
                    kill_len=k_len,
                    pred_offset=p_off,
                    pred_len=p_len,
                )
            )

    return LoweredDPDA(
        num_states=num_states,
        initial_state=sid_remap[dpda.initial_state],
        accept_state=sid_remap[dpda.accept_state],
        state_labels=state_labels,
        state_pointers=state_pointers,
        state_trans_offset=tuple(state_trans_offset),
        state_trans_len=tuple(state_trans_len),
        transitions=tuple(lowered_transitions),
        predicates=tuple(predicates_pool),
        kill_entries=tuple(kill_entries),
        branch_mask_updates=tuple(branch_mask_updates),
        string_pool=tuple(string_list),
        scalar_pool=tuple(scalar_list),
        float_pool=tuple(float_list),
        mult_of_pool=tuple(mult_of_list),
        req_mask_pool=tuple(req_mask_pool),
        req_mask_entries=tuple(req_mask_entries),
        dep_req_rules=tuple(dep_req_rules),
        dep_req_targets=tuple(dep_req_targets),
        dfas=tuple(lowered_dfas),
    )
