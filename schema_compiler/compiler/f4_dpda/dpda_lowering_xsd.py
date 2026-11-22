"""Fase 4 -> 5 (XSD): baja un ``WeightedDPDA`` de XSD a tablas planas de enteros.

Es el equivalente de ``dpda_lowering.lower_dpda`` para el DPDA de XSD. La IR resultante
(``LoweredXsd``) solo contiene enteros, un pool de cadenas y las tablas de los AFD de los
``pattern``; la consumen los emisores de C y Rust (``c_emitter_xsd.py`` y
``rust_emitter_xsd.py``), que añaden un lexer XML y el simulador del DPDA.

Alfabeto de entrada: ``PI LT LT_SLASH GT SLASH_GT NAME EQ STRING TEXT EOF``.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Optional

from compiler.f4_dpda.dpda_lowering import LoweredDFA
from compiler.f4_dpda.dpda_model import StackOp, WeightedDPDA

# --- códigos (los comparten el emisor, el runtime C y el runtime Rust) ----------------------------
TOKEN_NAMES = ["PI", "LT", "LT_SLASH", "GT", "SLASH_GT", "NAME", "EQ", "STRING", "TEXT", "EOF"]
TOKEN_ID = {name: i for i, name in enumerate(TOKEN_NAMES)}

OP_NONE, OP_PUSH, OP_POP, OP_UPDATE_MASK = 0, 1, 2, 3

PRED_SIMPLE_TYPE, PRED_SIMPLE_EMPTY, PRED_CLOSE_NAME = 1, 2, 3
PRED_REQ_ATTRS, PRED_ALL_REQUIRED, PRED_FAIL = 4, 5, 6
_PRED_KIND = {
    "SIMPLE_TYPE": PRED_SIMPLE_TYPE,
    "SIMPLE_EMPTY": PRED_SIMPLE_EMPTY,
    "CLOSE_NAME": PRED_CLOSE_NAME,
    "REQ_ATTRS": PRED_REQ_ATTRS,
    "ALL_REQUIRED": PRED_ALL_REQUIRED,
    "FAIL": PRED_FAIL,
}

KEY_NONE, KEY_EXACT, KEY_PREFIX = 0, 1, 2

# Forma léxica de cada tipo predefinido (``spec["base"]``)
(K_STRING, K_BOOLEAN, K_INT, K_DECIMAL, K_FLOAT, K_DATE, K_TIME, K_DATETIME,
 K_NCNAME, K_NAME, K_NMTOKEN, K_LANGUAGE) = range(12)

# Tratamiento de espacios antes de validar
WS_RAW, WS_COLLAPSE, WS_STRIP = 0, 1, 2

# bits de ``flags`` de una especificación de tipo simple
(F_LENGTH, F_MIN_LENGTH, F_MAX_LENGTH, F_MIN_INC, F_MAX_INC, F_MIN_EXC, F_MAX_EXC,
 F_TOTAL_DIGITS, F_FRACTION_DIGITS, F_FIXED, F_ENUM) = (1 << i for i in range(11))

_INT_RANGES: dict[str, tuple[Optional[int], Optional[int]]] = {
    "integer": (None, None),
    "long": (-(2**63), 2**63 - 1),
    "int": (-(2**31), 2**31 - 1),
    "short": (-(2**15), 2**15 - 1),
    "byte": (-128, 127),
    "nonNegativeInteger": (0, None),
    "positiveInteger": (1, None),
    "nonPositiveInteger": (None, 0),
    "negativeInteger": (None, -1),
    "unsignedLong": (0, 2**64 - 1),
    "unsignedInt": (0, 2**32 - 1),
    "unsignedShort": (0, 2**16 - 1),
    "unsignedByte": (0, 255),
}
_COLLAPSE = {"normalizedString", "token", "language", "NMTOKEN", "Name", "NCName", "ID", "IDREF", "anyURI"}
_KIND_BY_BASE = {
    "string": K_STRING, "normalizedString": K_STRING, "token": K_STRING, "anyURI": K_STRING,
    "boolean": K_BOOLEAN,
    "decimal": K_DECIMAL, "float": K_FLOAT, "double": K_FLOAT,
    "date": K_DATE, "time": K_TIME, "dateTime": K_DATETIME,
    "NCName": K_NCNAME, "ID": K_NCNAME, "IDREF": K_NCNAME,
    "Name": K_NAME, "NMTOKEN": K_NMTOKEN, "language": K_LANGUAGE,
    **{name: K_INT for name in _INT_RANGES},
}


@dataclass(frozen=True)
class LoweredXsdSpec:
    base_str_id: int          # nombre del tipo predefinido (para los mensajes)
    kind: int                 # K_*
    ws_mode: int              # WS_*
    lo_str_id: int            # cota inferior del tipo entero (-1 = sin cota)
    hi_str_id: int
    flags: int
    length: int
    min_length: int
    max_length: int
    min_inc_str_id: int
    max_inc_str_id: int
    min_exc_str_id: int
    max_exc_str_id: int
    total_digits: int
    fraction_digits: int
    fixed_str_id: int
    enum_offset: int
    enum_len: int
    groups_offset: int        # grupos de patrones (cadena de restricciones)
    groups_len: int


@dataclass(frozen=True)
class LoweredXsdTransition:
    src: int
    token: int
    key_str_id: int
    key_kind: int
    pred_offset: int
    pred_len: int
    dst: int
    stack_op: int
    ret_state: int
    name_str_id: int
    bit: int                  # UPDATE_MASK: bit del atributo
    all_bit: int              # PUSH dentro de <all>: bit del hijo (0 = ninguno)


@dataclass(frozen=True)
class LoweredXsdPredicate:
    kind: int
    a: int
    b: int


@dataclass(frozen=True)
class LoweredXsd:
    num_states: int
    initial_state: int
    accept_state: int
    strings: tuple[str, ...]
    transitions: tuple[LoweredXsdTransition, ...]
    state_offset: tuple[int, ...]
    state_len: tuple[int, ...]
    predicates: tuple[LoweredXsdPredicate, ...]
    specs: tuple[LoweredXsdSpec, ...]
    reqmaps: tuple[tuple[int, int], ...]          # (offset, len) en ``req_entries``
    req_entries: tuple[tuple[int, int], ...]      # (name_str_id, bit), ordenadas por nombre
    enum_ids: tuple[int, ...]
    pattern_groups: tuple[tuple[int, int], ...]   # (offset, len) en ``pattern_dfa_ids``
    pattern_dfa_ids: tuple[int, ...]
    dfas: tuple[LoweredDFA, ...]
    max_stack: int = 512

    @property
    def num_states_total(self) -> int:
        return self.num_states

    def static_table_bytes(self) -> int:
        total = sum(len(s.encode("utf-8")) + 1 for s in self.strings)
        total += len(self.transitions) * 40 + len(self.predicates) * 12 + len(self.specs) * 96
        total += (len(self.req_entries) + len(self.enum_ids) + len(self.pattern_dfa_ids)) * 8
        for d in self.dfas:
            total += len(d.transitions) * 2 + len(d.accept_mask_words) * 8 + 128 * 2
            total += len(d.extra_unicode_codes) * 6
        return total


def lower_xsd_dpda(dpda: WeightedDPDA) -> LoweredXsd:
    strings: list[str] = []
    string_index: dict[str, int] = {}

    def intern(text: str) -> int:
        if text not in string_index:
            string_index[text] = len(strings)
            strings.append(text)
        return string_index[text]

    # --- AFD de los pattern (mismo empaquetado que el DPDA de JSON) ---
    lowered_dfas: list[LoweredDFA] = []
    for idx, dfa in enumerate(dpda.compiled_dfas):
        words = [0] * max(1, (dfa.num_states + 63) // 64)
        for acc in dfa.accept_states:
            words[acc >> 6] |= 1 << (acc & 63)
        extra = sorted(dfa.extra_unicode_classes, key=lambda p: p[0])
        lowered_dfas.append(
            LoweredDFA(
                dfa_id=idx,
                pattern_str_id=intern(dfa.pattern),
                num_states=dfa.num_states,
                initial_state=dfa.initial_state,
                accept_mask_words=tuple(words),
                ascii_to_class=tuple(dfa.ascii_to_class),
                unicode_class=dfa.unicode_class,
                num_classes=dfa.num_classes,
                extra_unicode_codes=tuple(c for c, _ in extra),
                extra_unicode_classes=tuple(cls for _, cls in extra),
                transitions=tuple(dst for row in dfa.transitions for dst in row),
            )
        )

    # --- pools ---
    specs: list[LoweredXsdSpec] = []
    spec_index: dict[str, int] = {}
    enum_ids: list[int] = []
    pattern_groups: list[tuple[int, int]] = []
    pattern_dfa_ids: list[int] = []
    reqmaps: list[tuple[int, int]] = []
    req_entries: list[tuple[int, int]] = []

    def lower_spec(spec: dict[str, Any]) -> int:
        key = repr(sorted(spec.items(), key=lambda kv: kv[0]))
        if key in spec_index:
            return spec_index[key]
        base = spec["base"]
        lo, hi = _INT_RANGES.get(base, (None, None))
        flags = 0

        def num(name: str, flag: int, default: int = 0) -> int:
            nonlocal flags
            if name in spec:
                flags |= flag
                return int(spec[name])
            return default

        def dec(name: str, flag: int) -> int:
            nonlocal flags
            if name in spec:
                flags |= flag
                return intern(str(spec[name]))
            return -1

        length = num("length", F_LENGTH)
        min_length = num("min_length", F_MIN_LENGTH)
        max_length = num("max_length", F_MAX_LENGTH)
        min_inc = dec("min_inclusive", F_MIN_INC)
        max_inc = dec("max_inclusive", F_MAX_INC)
        min_exc = dec("min_exclusive", F_MIN_EXC)
        max_exc = dec("max_exclusive", F_MAX_EXC)
        total = num("total_digits", F_TOTAL_DIGITS)
        frac = num("fraction_digits", F_FRACTION_DIGITS)
        fixed = -1
        if "fixed" in spec:
            flags |= F_FIXED
            fixed = intern(str(spec["fixed"]))
        enum_off = len(enum_ids)
        if "enumeration" in spec:
            flags |= F_ENUM
            enum_ids.extend(intern(str(e)) for e in spec["enumeration"])
        enum_len = len(enum_ids) - enum_off
        groups_off = len(pattern_groups)
        for group in spec.get("pattern_dfas", []):
            offset = len(pattern_dfa_ids)
            pattern_dfa_ids.extend(int(i) for i in group)
            pattern_groups.append((offset, len(group)))
        groups_len = len(pattern_groups) - groups_off

        specs.append(
            LoweredXsdSpec(
                base_str_id=intern(base),
                kind=_KIND_BY_BASE.get(base, K_STRING),
                ws_mode=WS_RAW if base == "string" else (WS_COLLAPSE if base in _COLLAPSE else WS_STRIP),
                lo_str_id=intern(str(lo)) if lo is not None else -1,
                hi_str_id=intern(str(hi)) if hi is not None else -1,
                flags=flags, length=length, min_length=min_length, max_length=max_length,
                min_inc_str_id=min_inc, max_inc_str_id=max_inc,
                min_exc_str_id=min_exc, max_exc_str_id=max_exc,
                total_digits=total, fraction_digits=frac, fixed_str_id=fixed,
                enum_offset=enum_off, enum_len=enum_len,
                groups_offset=groups_off, groups_len=groups_len,
            )
        )
        spec_index[key] = len(specs) - 1
        return spec_index[key]

    def lower_reqmap(required: dict[str, int]) -> int:
        offset = len(req_entries)
        for name in sorted(required):
            req_entries.append((intern(name), int(required[name])))
        reqmaps.append((offset, len(req_entries) - offset))
        return len(reqmaps) - 1

    # --- transiciones, agrupadas por estado de origen y conservando el orden original ---
    by_src: dict[int, list[Any]] = {}
    for t in dpda.transitions:
        by_src.setdefault(t.src, []).append(t)

    state_ids = sorted(dpda.states)
    remap = {sid: i for i, sid in enumerate(state_ids)}
    predicates: list[LoweredXsdPredicate] = []
    transitions: list[LoweredXsdTransition] = []
    state_offset: list[int] = []
    state_len: list[int] = []

    for sid in state_ids:
        state_offset.append(len(transitions))
        for t in by_src.get(sid, []):
            pred_off = len(predicates)
            for p in t.predicates:
                kind = _PRED_KIND[p.kind]
                if kind in (PRED_SIMPLE_TYPE, PRED_SIMPLE_EMPTY):
                    predicates.append(LoweredXsdPredicate(kind, lower_spec(p.operand), 0))
                elif kind == PRED_REQ_ATTRS:
                    predicates.append(LoweredXsdPredicate(kind, lower_reqmap(p.operand["required"]), 0))
                elif kind == PRED_ALL_REQUIRED:
                    predicates.append(LoweredXsdPredicate(
                        kind, lower_reqmap(p.operand["required"]), 1 if p.operand.get("optional_if_empty") else 0,
                    ))
                elif kind == PRED_FAIL:
                    predicates.append(LoweredXsdPredicate(kind, intern(str(p.operand)), 0))
                else:
                    predicates.append(LoweredXsdPredicate(kind, 0, 0))

            key_id, key_kind = -1, KEY_NONE
            if t.key_match is not None:
                if t.key_match.endswith("*"):
                    key_id, key_kind = intern(t.key_match[:-1]), KEY_PREFIX
                else:
                    key_id, key_kind = intern(t.key_match), KEY_EXACT

            op, ret, name_id, bit, all_bit = OP_NONE, -1, -1, 0, 0
            arg = t.stack_arg if isinstance(t.stack_arg, dict) else {}
            if arg.get("name") is not None:
                name_id = intern(str(arg["name"]))
            if t.stack_op == StackOp.PUSH:
                op, ret, all_bit = OP_PUSH, remap[arg["return_state"]], int(arg.get("all_bit", 0))
            elif t.stack_op == StackOp.POP:
                op = OP_POP
            elif t.stack_op == StackOp.UPDATE_MASK:
                op, bit = OP_UPDATE_MASK, int(arg["bit"])

            transitions.append(
                LoweredXsdTransition(
                    src=remap[sid], token=TOKEN_ID[t.token], key_str_id=key_id, key_kind=key_kind,
                    pred_offset=pred_off, pred_len=len(t.predicates),
                    dst=remap[t.dst] if t.dst in remap else -1,
                    stack_op=op, ret_state=ret, name_str_id=name_id, bit=bit, all_bit=all_bit,
                )
            )
        state_len.append(len(transitions) - state_offset[-1])

    return LoweredXsd(
        num_states=len(state_ids),
        initial_state=remap[dpda.initial_state],
        accept_state=remap[dpda.accept_state],
        strings=tuple(strings),
        transitions=tuple(transitions),
        state_offset=tuple(state_offset),
        state_len=tuple(state_len),
        predicates=tuple(predicates),
        specs=tuple(specs),
        reqmaps=tuple(reqmaps),
        req_entries=tuple(req_entries),
        enum_ids=tuple(enum_ids),
        pattern_groups=tuple(pattern_groups),
        pattern_dfa_ids=tuple(pattern_dfa_ids),
        dfas=tuple(lowered_dfas),
    )


__all__ = ["LoweredXsd", "lower_xsd_dpda", "TOKEN_NAMES", "TOKEN_ID"]
