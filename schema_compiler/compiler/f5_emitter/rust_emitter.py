"""Emisor Rust del validador DPDA (backend secundario).

Genera un único fuente ``.rs`` con tablas estáticas y el runtime
``rust_runtime.rs``. Se compila como ``cdylib`` y se consume por FFI desde
Python. La validación se hace sobre un slice completo (no streaming) y la pila
está acotada por ``DPDA_MAX_STACK``.
"""

from __future__ import annotations

from pathlib import Path
from typing import Iterable

from compiler.f4_dpda.dpda_lowering import LoweredDPDA

_RUNTIME_DIR = Path(__file__).resolve().parent
_MAX_RUST_COMB_SLOTS = 32


def _bytes_array(data: bytes) -> str:
    if not data:
        return "&[]"
    return "&[" + ",".join(str(b) for b in data) + "]"


def _text_array(text: str) -> str:
    return _bytes_array(text.encode("utf-8"))


def _float_literal(value: float) -> str:
    if value != value:
        return "f64::NAN"
    if value == float("inf"):
        return "f64::INFINITY"
    if value == float("-inf"):
        return "f64::NEG_INFINITY"
    text = repr(float(value))
    if "e" not in text.lower() and "." not in text:
        text += ".0"
    return text


def _fnv1a64(data: bytes, seed: int = 0xCBF29CE484222325) -> int:
    h = seed
    for b in data:
        h ^= b
        h = (h * 0x100000001B3) & 0xFFFFFFFFFFFFFFFF
    return h


def _u16(value: int) -> str:
    return f"{value & 0xFFFF}u16"


def _u32(value: int) -> str:
    return f"{value & 0xFFFFFFFF}u32"


def _array(name: str, rust_type: str, values: Iterable[str], empty: str = "0") -> list[str]:
    vals = list(values)
    if not vals:
        vals = [empty]
    return [
        f"static {name}: &[{rust_type}] = &[",
        "    " + ",\n    ".join(vals),
        "];",
    ]


def _max_comb_id(ldpda: LoweredDPDA) -> int:
    ids: list[int] = []
    for p in ldpda.predicates:
        if p.comb_id >= 0:
            ids.append(p.comb_id)
        if p.parent_comb_id >= 0:
            ids.append(p.parent_comb_id)
    for k in ldpda.kill_entries:
        if k.comb_id >= 0:
            ids.append(k.comb_id)
    for u in ldpda.branch_mask_updates:
        if u.comb_id >= 0:
            ids.append(u.comb_id)
    return max(ids) if ids else -1


def _state_flags(ldpda: LoweredDPDA) -> list[int]:
    flags: list[int] = []
    for label in ldpda.state_labels:
        f = 0
        if "COLON" in label:
            f |= 1
        if ":PROD_" in label:
            f |= 2
        flags.append(f)
    return flags


def emit_rust_source(ldpda: LoweredDPDA) -> str:
    max_comb = _max_comb_id(ldpda)
    comb_slots = max(max_comb + 1, 1)
    if comb_slots > _MAX_RUST_COMB_SLOTS:
        raise ValueError(
            f"El autómata usa {comb_slots} IDs de combinador; el backend Rust soporta "
            f"hasta {_MAX_RUST_COMB_SLOTS}. Usa el backend C o divide el esquema."
        )
    lines: list[str] = []
    lines.append("// Generado por compiler/f5_emitter/rust_emitter.py. No editar a mano.")
    lines.append("#![allow(dead_code, unused_variables, unused_mut, non_snake_case)]")
    lines.append("use std::time::Instant;")
    lines.append("")
    lines.append("pub const DPDA_MAX_STACK: usize = 512;")
    lines.append(f"pub const COMB_SLOTS: usize = {comb_slots};")
    lines.append(f"pub const NUM_STATES: usize = {ldpda.num_states};")
    lines.append(f"pub const INITIAL_STATE: i32 = {ldpda.initial_state};")
    lines.append(f"pub const ACCEPT_STATE: i32 = {ldpda.accept_state};")
    lines.append(f"pub const NUM_STRINGS: usize = {len(ldpda.string_pool)};")
    lines.append(f"pub const NUM_SCALARS: usize = {len(ldpda.scalar_pool)};")
    lines.append(f"pub const NUM_FLOATS: usize = {len(ldpda.float_pool)};")
    lines.append(f"pub const NUM_MULT_OF: usize = {len(ldpda.mult_of_pool)};")
    lines.append(f"pub const NUM_REQ_MASKS: usize = {len(ldpda.req_mask_pool)};")
    lines.append(f"pub const NUM_DEP_RULES: usize = {len(ldpda.dep_req_rules)};")
    lines.append(f"pub const NUM_DFAS: usize = {len(ldpda.dfas)};")
    lines.append("")
    lines.append("pub struct Trans {")
    lines.append("    pub src: u32,")
    lines.append("    pub dst: i32,")
    lines.append("    pub key_str_id: i32,")
    lines.append("    pub stack_arg: u32,")
    lines.append("    pub base_weight: u32,")
    lines.append("    pub kill_offset: u16,")
    lines.append("    pub kill_len: u16,")
    lines.append("    pub pred_offset: u16,")
    lines.append("    pub pred_len: u16,")
    lines.append("    pub mask_offset: u16,")
    lines.append("    pub mask_len: u16,")
    lines.append("    pub mask_val: u64,")
    lines.append("    pub token: u8,")
    lines.append("    pub consume: bool,")
    lines.append("    pub stack_op: u8,")
    lines.append("    pub track_unique: bool,")
    lines.append("    pub mask_mode: u8,")
    lines.append("}")
    lines.append("")
    lines.append("pub struct Pred {")
    lines.append("    pub opcode: u32,")
    lines.append("    pub operand_a: u32,")
    lines.append("    pub operand_b: u32,")
    lines.append("    pub cost: u32,")
    lines.append("    pub comb_id: i16,")
    lines.append("    pub branch_idx: i16,")
    lines.append("    pub parent_comb_id: i16,")
    lines.append("    pub parent_branch_idx: i16,")
    lines.append("    pub violation_weight: u32,")
    lines.append("}")
    lines.append("")
    lines.append("pub struct Kill { pub comb_id: i16, pub kill_mask: u64 }")
    lines.append("pub struct BranchUpdate { pub comb_id: i16, pub branch_idx: i16, pub bit_mask: u64 }")
    lines.append("pub struct Scalar { pub kind: u8, pub int_val: i64, pub float_val: f64, pub str_id: i32 }")
    lines.append("pub struct MultOf { pub mantissa: i64, pub scale: i32 }")
    lines.append("pub struct ReqMask { pub target_mask: u64, pub pointer_str_id: u32, pub entries_offset: u16, pub entries_len: u16 }")
    lines.append("pub struct ReqEntry { pub key_str_id: u32, pub bit_mask: u64 }")
    lines.append("pub struct DepRule { pub trigger_key_id: u32, pub req_keys_offset: u16, pub req_keys_len: u16 }")
    lines.append("pub struct Dfa {")
    lines.append("    pub num_states: u16,")
    lines.append("    pub initial_state: u16,")
    lines.append("    pub num_classes: u16,")
    lines.append("    pub unicode_class: u16,")
    lines.append("    pub extra_len: u16,")
    lines.append("    pub accept_mask: &'static [u64],")
    lines.append("    pub ascii_to_class: &'static [u16],")
    lines.append("    pub extra_codes: &'static [u32],")
    lines.append("    pub extra_classes: &'static [u16],")
    lines.append("    pub transitions: &'static [u16],")
    lines.append("}")
    lines.append("")
    lines.extend(_array("STATE_TRANS_OFFSET", "u32", (str(v) for v in ldpda.state_trans_offset)))
    lines.extend(_array("STATE_TRANS_LEN", "u16", (_u16(v) for v in ldpda.state_trans_len)))
    lines.extend(_array("STATE_FLAGS", "u8", (str(v) for v in _state_flags(ldpda))))
    lines.append("")
    trans_values = []
    for t in ldpda.transitions:
        trans_values.append(
            "Trans {"
            f"src:{t.src},dst:{t.dst},key_str_id:{t.key_str_id},stack_arg:{t.stack_arg},"
            f"base_weight:{t.base_weight},kill_offset:{t.kill_offset},kill_len:{t.kill_len},"
            f"pred_offset:{t.pred_offset},pred_len:{t.pred_len},mask_offset:{t.mask_offset},"
            f"mask_len:{t.mask_len},mask_val:{t.mask_val},token:{int(t.token)},"
            f"consume:{'true' if t.consume else 'false'},stack_op:{int(t.stack_op)},"
            f"track_unique:{'true' if t.track_unique else 'false'},mask_mode:{t.mask_mode}"
            "}"
        )
    lines.extend(_array("TRANSITIONS", "Trans", trans_values, "Trans { src:0,dst:-1,key_str_id:-1,stack_arg:0,base_weight:0,kill_offset:0,kill_len:0,pred_offset:0,pred_len:0,mask_offset:0,mask_len:0,mask_val:0,token:0,consume:false,stack_op:0,track_unique:false,mask_mode:0 }"))
    lines.append("")
    pred_values = []
    for p in ldpda.predicates:
        pred_values.append(
            "Pred {"
            f"opcode:{int(p.opcode)},operand_a:{p.operand_a},operand_b:{p.operand_b},cost:{p.cost},"
            f"comb_id:{p.comb_id},branch_idx:{p.branch_idx},parent_comb_id:{p.parent_comb_id},"
            f"parent_branch_idx:{p.parent_branch_idx},violation_weight:{p.violation_weight}"
            "}"
        )
    lines.extend(_array("PREDICATES", "Pred", pred_values, "Pred { opcode:0,operand_a:0,operand_b:0,cost:0,comb_id:-1,branch_idx:-1,parent_comb_id:-1,parent_branch_idx:-1,violation_weight:0 }"))
    lines.append("")
    lines.extend(_array("KILL_ENTRIES", "Kill", (f"Kill {{ comb_id:{k.comb_id}, kill_mask:{k.kill_mask} }}" for k in ldpda.kill_entries), "Kill { comb_id:-1, kill_mask:0 }"))
    lines.extend(_array("BRANCH_UPDATES", "BranchUpdate", (f"BranchUpdate {{ comb_id:{u.comb_id}, branch_idx:{u.branch_idx}, bit_mask:{u.bit_mask} }}" for u in ldpda.branch_mask_updates), "BranchUpdate { comb_id:-1, branch_idx:-1, bit_mask:0 }"))
    lines.append("")
    lines.extend(_array("STRINGS", "&'static [u8]", (_text_array(s) for s in ldpda.string_pool), "&[]"))
    lines.extend(_array("STRING_LENS", "u32", (f"{len(s.encode('utf-8'))}u32" for s in ldpda.string_pool)))
    lines.extend(_array("STRING_HASHES", "u64", (f"{_fnv1a64(s.encode('utf-8'))}u64" for s in ldpda.string_pool)))
    lines.append("")
    scalar_values = []
    for s in ldpda.scalar_pool:
        scalar_values.append(
            f"Scalar {{ kind:{int(s.kind)}, int_val:{s.int_val}, float_val:{_float_literal(s.float_val)}, str_id:{s.str_id} }}"
        )
    lines.extend(_array("SCALARS", "Scalar", scalar_values, "Scalar { kind:0, int_val:0, float_val:0.0, str_id:-1 }"))
    lines.extend(_array("FLOATS", "f64", (_float_literal(v) for v in ldpda.float_pool), "0.0"))
    lines.extend(_array("MULT_OF_POOL", "MultOf", (f"MultOf {{ mantissa:{m.mantissa}, scale:{m.scale} }}" for m in ldpda.mult_of_pool), "MultOf { mantissa:0, scale:0 }"))
    lines.extend(_array("REQ_MASKS", "ReqMask", (f"ReqMask {{ target_mask:{r.target_mask}, pointer_str_id:{r.pointer_str_id}, entries_offset:{r.entries_offset}, entries_len:{r.entries_len} }}" for r in ldpda.req_mask_pool), "ReqMask { target_mask:0, pointer_str_id:0, entries_offset:0, entries_len:0 }"))
    lines.extend(_array("REQ_ENTRIES", "ReqEntry", (f"ReqEntry {{ key_str_id:{e.key_str_id}, bit_mask:{e.bit_mask} }}" for e in ldpda.req_mask_entries), "ReqEntry { key_str_id:0, bit_mask:0 }"))
    lines.extend(_array("DEP_RULES", "DepRule", (f"DepRule {{ trigger_key_id:{r.trigger_key_id}, req_keys_offset:{r.req_keys_offset}, req_keys_len:{r.req_keys_len} }}" for r in ldpda.dep_req_rules), "DepRule { trigger_key_id:0, req_keys_offset:0, req_keys_len:0 }"))
    lines.extend(_array("DEP_TARGETS", "u32", (f"{v}u32" for v in ldpda.dep_req_targets)))
    lines.append("")
    dfa_values = []
    for d in ldpda.dfas:
        prefix = f"DFA_{d.dfa_id}"
        lines.extend(_array(f"{prefix}_ACCEPT", "u64", (f"{w}u64" for w in d.accept_mask_words)))
        lines.extend(_array(f"{prefix}_ASCII", "u16", (_u16(v) for v in d.ascii_to_class)))
        lines.extend(_array(f"{prefix}_EXTRA_CODES", "u32", (_u32(v) for v in d.extra_unicode_codes)))
        lines.extend(_array(f"{prefix}_EXTRA_CLASSES", "u16", (_u16(v) for v in d.extra_unicode_classes)))
        lines.extend(_array(f"{prefix}_TRANS", "u16", (_u16(v) for v in d.transitions)))
        dfa_values.append(
            "Dfa {"
            f"num_states:{d.num_states},initial_state:{d.initial_state},num_classes:{d.num_classes},"
            f"unicode_class:{d.unicode_class},extra_len:{len(d.extra_unicode_codes)},"
            f"accept_mask:{prefix}_ACCEPT,ascii_to_class:{prefix}_ASCII,"
            f"extra_codes:{prefix}_EXTRA_CODES,extra_classes:{prefix}_EXTRA_CLASSES,"
            f"transitions:{prefix}_TRANS"
            "}"
        )
    lines.extend(_array("DFAS", "Dfa", dfa_values, "Dfa { num_states:0,initial_state:0,num_classes:0,unicode_class:0,extra_len:0,accept_mask:&[],ascii_to_class:&[],extra_codes:&[],extra_classes:&[],transitions:&[] }"))
    lines.append("")
    runtime = (_RUNTIME_DIR / "rust_runtime.rs").read_text(encoding="utf-8")
    return "\n".join([*lines, "", runtime, ""])


__all__ = ["emit_rust_source"]
