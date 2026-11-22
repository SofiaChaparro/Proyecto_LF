"""Emisor Rust para el DPDA de XSD (``LoweredXsd``).

Genera un único fuente ``.rs`` (cdylib) con las tablas constantes (lexer XML, DPDA, tipos simples,
AFD de los ``pattern``) y el runtime ``rust_runtime_xsd.rs``. Usa las mismas tablas que el emisor de
C (``c_emitter_xsd.py``), de modo que los dos backends nativos tienen el mismo comportamiento.
"""

from __future__ import annotations

from pathlib import Path

from compiler.f1_lexical.lexer_xsd import _AFD_CONTENIDO, _AFD_ETIQUETA
from compiler.f4_dpda import dpda_lowering_xsd as L
from compiler.f4_dpda.dpda_lowering_xsd import LoweredXsd
from compiler.f5_emitter.c_emitter_xsd import LEX_TOKEN_ID, _lexer_tables, _symbols, unicode_ranges
from compiler.f5_emitter.rust_emitter import _array, _text_array, _u16, _u32

_RUNTIME_DIR = Path(__file__).resolve().parent

_TYPES = """
pub struct Trans {
    pub src: i32,
    pub dst: i32,
    pub key_str_id: i32,
    pub name_str_id: i32,
    pub ret_state: i32,
    pub pred_offset: u32,
    pub pred_len: u16,
    pub token: u8,
    pub key_kind: u8,
    pub stack_op: u8,
    pub bit: u64,
    pub all_bit: u64,
}
pub struct Pred { pub kind: u32, pub a: u32, pub b: u32 }
pub struct Spec {
    pub base_str_id: i32,
    pub kind: u8,
    pub ws_mode: u8,
    pub lo_str_id: i32,
    pub hi_str_id: i32,
    pub flags: u32,
    pub length: i64,
    pub min_length: i64,
    pub max_length: i64,
    pub min_inc: i32,
    pub max_inc: i32,
    pub min_exc: i32,
    pub max_exc: i32,
    pub total_digits: i64,
    pub fraction_digits: i64,
    pub fixed_str_id: i32,
    pub enum_offset: u32,
    pub enum_len: u32,
    pub groups_offset: u32,
    pub groups_len: u32,
}
pub struct Range { pub offset: u32, pub len: u32 }
pub struct ReqEntry { pub name_str_id: i32, pub bit: u64 }
pub struct Dfa {
    pub num_states: u16,
    pub initial_state: u16,
    pub num_classes: u16,
    pub unicode_class: u16,
    pub extra_len: u16,
    pub accept_mask: &'static [u64],
    pub ascii_to_class: &'static [u16],
    pub extra_codes: &'static [u32],
    pub extra_classes: &'static [u16],
    pub transitions: &'static [u16],
}
"""


def _consts(prefix: str, ctype: str, values: dict[str, int]) -> list[str]:
    return [f"pub const {prefix}{name}: {ctype} = {value};" for name, value in values.items()]


def emit_rust_source_xsd(lx: LoweredXsd) -> str:
    symbols = _symbols()
    sym_index = {s: i for i, s in enumerate(symbols)}
    lines: list[str] = [
        "// Generado por compiler/f5_emitter/rust_emitter_xsd.py. No editar a mano.",
        "#![allow(dead_code, unused_variables, unused_mut, non_snake_case)]",
        "use std::time::Instant;",
        "",
        f"pub const XSD_INITIAL: i32 = {lx.initial_state};",
        f"pub const XSD_ACCEPT: i32 = {lx.accept_state};",
        f"pub const XSD_NSYM: usize = {len(symbols)};",
        f"pub const SYM_U_LETRA: usize = {sym_index['U_LETRA']};",
        f"pub const SYM_U_DIGITO: usize = {sym_index['U_DIGITO']};",
        f"pub const SYM_U_OTRO: usize = {sym_index['U_OTRO']};",
        f"pub const XSD_WS_RAW: u8 = {L.WS_RAW};",
        f"pub const XSD_WS_COLLAPSE: u8 = {L.WS_COLLAPSE};",
        f"pub const XSD_WS_STRIP: u8 = {L.WS_STRIP};",
    ]
    lines += _consts("XT_", "u8", LEX_TOKEN_ID)
    lines += _consts("XO_", "u8", {"NONE": L.OP_NONE, "PUSH": L.OP_PUSH, "POP": L.OP_POP, "UPDATE_MASK": L.OP_UPDATE_MASK})
    lines += _consts("XP_", "u32", {
        "SIMPLE_TYPE": L.PRED_SIMPLE_TYPE, "SIMPLE_EMPTY": L.PRED_SIMPLE_EMPTY, "CLOSE_NAME": L.PRED_CLOSE_NAME,
        "REQ_ATTRS": L.PRED_REQ_ATTRS, "ALL_REQUIRED": L.PRED_ALL_REQUIRED, "FAIL": L.PRED_FAIL,
    })
    lines += _consts("XK_", "u8", {"NONE": L.KEY_NONE, "EXACT": L.KEY_EXACT, "PREFIX": L.KEY_PREFIX})
    lines += _consts("XB_", "u8", {
        "STRING": L.K_STRING, "BOOLEAN": L.K_BOOLEAN, "INT": L.K_INT, "DECIMAL": L.K_DECIMAL, "FLOAT": L.K_FLOAT,
        "DATE": L.K_DATE, "TIME": L.K_TIME, "DATETIME": L.K_DATETIME, "NCNAME": L.K_NCNAME, "NAME": L.K_NAME,
        "NMTOKEN": L.K_NMTOKEN, "LANGUAGE": L.K_LANGUAGE,
    })
    lines += _consts("XF_", "u32", {
        "LENGTH": L.F_LENGTH, "MIN_LENGTH": L.F_MIN_LENGTH, "MAX_LENGTH": L.F_MAX_LENGTH,
        "MIN_INC": L.F_MIN_INC, "MAX_INC": L.F_MAX_INC, "MIN_EXC": L.F_MIN_EXC, "MAX_EXC": L.F_MAX_EXC,
        "TOTAL": L.F_TOTAL_DIGITS, "FRACTION": L.F_FRACTION_DIGITS, "FIXED": L.F_FIXED, "ENUM": L.F_ENUM,
    })
    lines.append(_TYPES)

    # --- cadenas ---
    lines += _array("STRINGS", "&'static [u8]", (_text_array(s) for s in lx.strings), "&[]")
    lines += _array("TOKEN_NAMES", "&str", (f'"{n}"' for n in L.TOKEN_NAMES), '""')

    # --- DPDA ---
    lines += _array(
        "TRANS", "Trans",
        (
            f"Trans {{ src:{t.src}, dst:{t.dst}, key_str_id:{t.key_str_id}, name_str_id:{t.name_str_id}, "
            f"ret_state:{t.ret_state}, pred_offset:{t.pred_offset}, pred_len:{t.pred_len}, token:{t.token}, "
            f"key_kind:{t.key_kind}, stack_op:{t.stack_op}, bit:{t.bit}u64, all_bit:{t.all_bit}u64 }}"
            for t in lx.transitions
        ),
        "Trans { src:0, dst:0, key_str_id:-1, name_str_id:-1, ret_state:-1, pred_offset:0, pred_len:0, token:0, key_kind:0, stack_op:0, bit:0, all_bit:0 }",
    )
    lines += _array("STATE_OFF", "u32", (f"{v}u32" for v in lx.state_offset))
    lines += _array("STATE_LEN", "u32", (f"{v}u32" for v in lx.state_len))
    lines += _array("PREDS", "Pred", (f"Pred {{ kind:{p.kind}, a:{p.a}, b:{p.b} }}" for p in lx.predicates), "Pred { kind:0, a:0, b:0 }")
    lines += _array(
        "SPECS", "Spec",
        (
            f"Spec {{ base_str_id:{s.base_str_id}, kind:{s.kind}, ws_mode:{s.ws_mode}, lo_str_id:{s.lo_str_id}, "
            f"hi_str_id:{s.hi_str_id}, flags:{s.flags}, length:{s.length}i64, min_length:{s.min_length}i64, "
            f"max_length:{s.max_length}i64, min_inc:{s.min_inc_str_id}, max_inc:{s.max_inc_str_id}, "
            f"min_exc:{s.min_exc_str_id}, max_exc:{s.max_exc_str_id}, total_digits:{s.total_digits}i64, "
            f"fraction_digits:{s.fraction_digits}i64, fixed_str_id:{s.fixed_str_id}, enum_offset:{s.enum_offset}, "
            f"enum_len:{s.enum_len}, groups_offset:{s.groups_offset}, groups_len:{s.groups_len} }}"
            for s in lx.specs
        ),
        "Spec { base_str_id:0, kind:0, ws_mode:0, lo_str_id:-1, hi_str_id:-1, flags:0, length:0, min_length:0, max_length:0, min_inc:-1, max_inc:-1, min_exc:-1, max_exc:-1, total_digits:0, fraction_digits:0, fixed_str_id:-1, enum_offset:0, enum_len:0, groups_offset:0, groups_len:0 }",
    )
    lines += _array("REQMAPS", "Range", (f"Range {{ offset:{o}, len:{n} }}" for o, n in lx.reqmaps), "Range { offset:0, len:0 }")
    lines += _array("REQ_ENTRIES", "ReqEntry", (f"ReqEntry {{ name_str_id:{n}, bit:{b}u64 }}" for n, b in lx.req_entries), "ReqEntry { name_str_id:0, bit:0 }")
    lines += _array("ENUM_IDS", "u32", (f"{v}u32" for v in lx.enum_ids))
    lines += _array("PATTERN_GROUPS", "Range", (f"Range {{ offset:{o}, len:{n} }}" for o, n in lx.pattern_groups), "Range { offset:0, len:0 }")
    lines += _array("PATTERN_DFA_IDS", "u32", (f"{v}u32" for v in lx.pattern_dfa_ids))
    lines += _array("DFA_PATTERN", "i32", (str(d.pattern_str_id) for d in lx.dfas))

    # --- AFD de los pattern ---
    dfa_values: list[str] = []
    for d in lx.dfas:
        prefix = f"DFA_{d.dfa_id}"
        lines += _array(f"{prefix}_ACCEPT", "u64", (f"{w}u64" for w in d.accept_mask_words))
        lines += _array(f"{prefix}_ASCII", "u16", (_u16(v) for v in d.ascii_to_class))
        lines += _array(f"{prefix}_EXTRA_CODES", "u32", (_u32(v) for v in d.extra_unicode_codes))
        lines += _array(f"{prefix}_EXTRA_CLASSES", "u16", (_u16(v) for v in d.extra_unicode_classes))
        lines += _array(f"{prefix}_TRANS", "u16", (_u16(v) for v in d.transitions))
        dfa_values.append(
            "Dfa {"
            f"num_states:{d.num_states},initial_state:{d.initial_state},num_classes:{d.num_classes},"
            f"unicode_class:{d.unicode_class},extra_len:{len(d.extra_unicode_codes)},"
            f"accept_mask:{prefix}_ACCEPT,ascii_to_class:{prefix}_ASCII,"
            f"extra_codes:{prefix}_EXTRA_CODES,extra_classes:{prefix}_EXTRA_CLASSES,transitions:{prefix}_TRANS"
            "}"
        )
    lines += _array(
        "DFAS", "Dfa", dfa_values,
        "Dfa { num_states:0,initial_state:0,num_classes:0,unicode_class:0,extra_len:0,accept_mask:&[],ascii_to_class:&[],extra_codes:&[],extra_classes:&[],transitions:&[] }",
    )

    # --- lexer XML ---
    ctable, cfinals, _ = _lexer_tables(_AFD_CONTENIDO, symbols)
    ttable, tfinals, _ = _lexer_tables(_AFD_ETIQUETA, symbols)
    lines += _array("LEX_C_NEXT", "i8", ctable)
    lines += _array("LEX_C_TOK", "i8", (str(v) for v in cfinals))
    lines += _array("LEX_T_NEXT", "i8", ttable)
    lines += _array("LEX_T_TOK", "i8", (str(v) for v in tfinals))
    lines += _array("SYM_ASCII", "u8", (str(sym_index[_AFD_CONTENIDO.simbolo(chr(cp))]) for cp in range(128)))
    alpha, alnum = unicode_ranges()
    lines += _array("ALPHA_RANGES", "u32", (f"{v}u32" for v in alpha))
    lines += _array("ALNUM_RANGES", "u32", (f"{v}u32" for v in alnum))

    runtime = (_RUNTIME_DIR / "rust_runtime_xsd.rs").read_text(encoding="utf-8")
    return "\n".join([*lines, "", runtime, ""])


__all__ = ["emit_rust_source_xsd"]
