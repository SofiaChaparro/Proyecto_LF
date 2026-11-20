"""Emisor C99 para la IR plana de Fase 4 (``LoweredDPDA``).

El código generado contiene únicamente tablas constantes y el runtime
``c_runtime.c``. No hay asignación dinámica durante la validación: el contexto
vive en BSS estático y el runner de Python serializa el acceso por autómata.
"""

from __future__ import annotations

from pathlib import Path
from typing import Iterable

from compiler.f4_dpda.dpda_lowering import (
    LoweredDPDA,
    PredOpCode,
    ScalarKind,
    StackOpCode,
    TokenCode,
)

_RUNTIME_DIR = Path(__file__).resolve().parent


def _bytes_literal(data: bytes) -> str:
    chunks: list[str] = ['"']
    for b in data:
        if b == 0x22:
            chunks.append('\\"')
        elif b == 0x5C:
            chunks.append("\\\\")
        elif b == 0x0A:
            chunks.append("\\n")
        elif b == 0x0D:
            chunks.append("\\r")
        elif b == 0x09:
            chunks.append("\\t")
        elif 0x20 <= b <= 0x7E:
            chunks.append(chr(b))
        else:
            chunks.append(f"\\{b:03o}")
    chunks.append('"')
    return "".join(chunks)


def _text_literal(text: str) -> str:
    return _bytes_literal(text.encode("utf-8"))


def _float_literal(value: float) -> str:
    if value != value:
        return "NAN"
    if value == float("inf"):
        return "INFINITY"
    if value == float("-inf"):
        return "-INFINITY"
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


def _array(name: str, ctype: str, values: Iterable[str], empty: str = "0") -> list[str]:
    vals = list(values)
    if not vals:
        vals = [empty]
    return [
        f"static const {ctype} {name}[] = {{",
        "    " + ",\n    ".join(vals),
        "};",
    ]


def emit_c_source(ldpda: LoweredDPDA, *, dispatch_mode: str = "table") -> str:
    """Genera un fuente C99 autocontenido a partir de la IR plana."""
    if dispatch_mode not in ("table", "direct"):
        raise ValueError("dispatch_mode debe ser 'table' o 'direct'")
    max_comb = _max_comb_id(ldpda)
    comb_slots = max_comb + 1
    if comb_slots > 128:
        raise ValueError(
            f"El autómata usa {comb_slots} IDs de combinador; el backend C soporta hasta 128. "
            "Divide el esquema o usa el backend Python/Rust."
        )
    flags = _state_flags(ldpda)
    lines: list[str] = []
    lines.append("/* Generado por compiler/f5_emitter/c_emitter.py. No editar a mano. */")
    lines.append(f"/* dispatch_mode={dispatch_mode} states={ldpda.num_states} transitions={len(ldpda.transitions)} */")
    lines.append(f"#define DPDA_MAX_STACK 512u")
    lines.append(f"#define DPDA_COMB_SLOTS {comb_slots}u")
    lines.append(f"#define DPDA_NUM_STATES {ldpda.num_states}u")
    lines.append(f"#define DPDA_INITIAL_STATE {ldpda.initial_state}u")
    lines.append(f"#define DPDA_ACCEPT_STATE {ldpda.accept_state}u")
    lines.append(f"#define DPDA_NUM_TRANSITIONS {len(ldpda.transitions)}u")
    lines.append(f"#define DPDA_NUM_PREDICATES {len(ldpda.predicates)}u")
    lines.append(f"#define DPDA_NUM_KILLS {len(ldpda.kill_entries)}u")
    lines.append(f"#define DPDA_NUM_BRANCH_UPDATES {len(ldpda.branch_mask_updates)}u")
    lines.append(f"#define DPDA_NUM_STRINGS {len(ldpda.string_pool)}u")
    lines.append(f"#define DPDA_NUM_SCALARS {len(ldpda.scalar_pool)}u")
    lines.append(f"#define DPDA_NUM_FLOATS {len(ldpda.float_pool)}u")
    lines.append(f"#define DPDA_NUM_MULT_OF {len(ldpda.mult_of_pool)}u")
    lines.append(f"#define DPDA_NUM_REQ_MASKS {len(ldpda.req_mask_pool)}u")
    lines.append(f"#define DPDA_NUM_REQ_ENTRIES {len(ldpda.req_mask_entries)}u")
    lines.append(f"#define DPDA_NUM_DEP_RULES {len(ldpda.dep_req_rules)}u")
    lines.append(f"#define DPDA_NUM_DEP_TARGETS {len(ldpda.dep_req_targets)}u")
    lines.append(f"#define DPDA_NUM_DFAS {len(ldpda.dfas)}u")
    lines.append("")
    lines.extend(
        _array(
            "dpda_state_trans_offset",
            "uint32_t",
            (str(v) for v in ldpda.state_trans_offset),
        )
    )
    lines.extend(
        _array(
            "dpda_state_trans_len",
            "uint16_t",
            (str(v) for v in ldpda.state_trans_len),
        )
    )
    lines.extend(_array("dpda_state_flags", "uint8_t", (str(v) for v in flags)))

    trans_entries: list[str] = []
    for t in ldpda.transitions:
        trans_entries.append(
            "{"
            f"{t.src}u,{t.dst},{t.key_str_id},{t.stack_arg}u,{t.base_weight}u,"
            f"{t.kill_offset}u,{t.kill_len}u,{t.pred_offset}u,{t.pred_len}u,"
            f"{t.mask_offset}u,{t.mask_len}u,{t.mask_val}ULL,"
            f"{int(t.token)}u,{1 if t.consume else 0}u,{int(t.stack_op)}u,"
            f"{1 if t.track_unique else 0}u,{t.mask_mode}u,{{0,0,0}}"
            "}"
        )
    lines.extend(_array("dpda_transitions", "dpda_trans_t", trans_entries))

    pred_entries: list[str] = []
    for p in ldpda.predicates:
        pred_entries.append(
            "{"
            f"{int(p.opcode)}u,{p.operand_a}u,{p.operand_b}u,{p.cost}u,"
            f"{p.comb_id},{p.branch_idx},{p.parent_comb_id},{p.parent_branch_idx},"
            f"{p.violation_weight}u"
            "}"
        )
    lines.extend(_array("dpda_predicates", "dpda_pred_t", pred_entries))

    lines.extend(
        _array(
            "dpda_kill_entries",
            "dpda_kill_t",
            (
                f"{{{k.comb_id},0,{k.kill_mask}ULL}}"
                for k in ldpda.kill_entries
            ),
        )
    )
    lines.extend(
        _array(
            "dpda_branch_updates",
            "dpda_branch_update_t",
            (
                f"{{{u.comb_id},{u.branch_idx},0,{u.bit_mask}ULL}}"
                for u in ldpda.branch_mask_updates
            ),
        )
    )

    string_values = [_text_literal(s) for s in ldpda.string_pool]
    lines.extend(_array("dpda_strings", "char *const", string_values, '""'))
    lines.extend(
        _array(
            "dpda_string_lens",
            "uint32_t",
            (f"{len(s.encode('utf-8'))}u" for s in ldpda.string_pool),
        )
    )
    lines.extend(
        _array(
            "dpda_string_hashes",
            "uint64_t",
            (
                f"{_fnv1a64(s.encode('utf-8'))}ULL"
                for s in ldpda.string_pool
            ),
        )
    )

    scalar_entries: list[str] = []
    for s in ldpda.scalar_pool:
        scalar_entries.append(
            "{"
            f"{int(s.kind)}u,{{0,0,0,0,0,0,0}},{s.int_val},{_float_literal(s.float_val)},"
            f"{s.str_id},0"
            "}"
        )
    lines.extend(_array("dpda_scalars", "dpda_scalar_t", scalar_entries))

    lines.extend(
        _array(
            "dpda_floats",
            "double",
            (_float_literal(v) for v in ldpda.float_pool),
            "0.0",
        )
    )
    lines.extend(
        _array(
            "dpda_mult_of_pool",
            "dpda_mult_of_t",
            (
                f"{{{m.mantissa},{m.scale},0}}"
                for m in ldpda.mult_of_pool
            ),
        )
    )
    lines.extend(
        _array(
            "dpda_req_masks",
            "dpda_req_mask_t",
            (
                f"{{{r.target_mask}ULL,{r.pointer_str_id}u,{r.entries_offset}u,{r.entries_len}u}}"
                for r in ldpda.req_mask_pool
            ),
        )
    )
    lines.extend(
        _array(
            "dpda_req_entries",
            "dpda_req_entry_t",
            (
                f"{{{e.key_str_id}u,0,{e.bit_mask}ULL}}"
                for e in ldpda.req_mask_entries
            ),
        )
    )
    lines.extend(
        _array(
            "dpda_dep_rules",
            "dpda_dep_rule_t",
            (
                f"{{{r.trigger_key_id}u,{r.req_keys_offset}u,{r.req_keys_len}u}}"
                for r in ldpda.dep_req_rules
            ),
        )
    )
    lines.extend(
        _array(
            "dpda_dep_targets",
            "uint32_t",
            (f"{v}u" for v in ldpda.dep_req_targets),
        )
    )

    dfa_entries: list[str] = []
    for d in ldpda.dfas:
        prefix = f"dpda_dfa_{d.dfa_id}"
        lines.extend(
            _array(
                f"{prefix}_accept",
                "uint64_t",
                (f"{w}ULL" for w in d.accept_mask_words),
            )
        )
        lines.extend(
            _array(
                f"{prefix}_ascii",
                "uint16_t",
                (f"{v}u" for v in d.ascii_to_class),
            )
        )
        lines.extend(
            _array(
                f"{prefix}_extra_codes",
                "uint32_t",
                (f"{v}u" for v in d.extra_unicode_codes),
            )
        )
        lines.extend(
            _array(
                f"{prefix}_extra_classes",
                "uint16_t",
                (f"{v}u" for v in d.extra_unicode_classes),
            )
        )
        lines.extend(
            _array(
                f"{prefix}_trans",
                "uint16_t",
                (f"{v}u" for v in d.transitions),
            )
        )
        dfa_entries.append(
            "{"
            f"{d.num_states}u,{d.initial_state}u,{d.num_classes}u,{d.unicode_class}u,"
            f"{len(d.extra_unicode_codes)}u,0,"
            f"{prefix}_accept,{prefix}_ascii,{prefix}_extra_codes,"
            f"{prefix}_extra_classes,{prefix}_trans"
            "}"
        )
    lines.extend(_array("dpda_dfas", "dpda_dfa_t", dfa_entries, "{0,0,0,0,0,0,0,0,0,0,0}"))

    prefix = (_RUNTIME_DIR / "c_prefix.h").read_text(encoding="utf-8")
    runtime = (_RUNTIME_DIR / "c_runtime.c").read_text(encoding="utf-8")
    return "\n".join([prefix, "", *lines, "", runtime, ""])


__all__ = ["emit_c_source"]
