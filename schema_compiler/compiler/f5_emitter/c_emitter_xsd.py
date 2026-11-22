"""Emisor C99 para el DPDA de XSD (``LoweredXsd``).

Genera un fuente autocontenido: tablas constantes (lexer XML, DPDA, tipos simples, AFD de los
``pattern``) más el runtime ``c_runtime_xsd.c``. Las constantes numéricas compartidas con el
runtime salen de ``dpda_lowering_xsd.py`` y de las tablas AFD de ``config/``, que son la única
fuente de verdad.
"""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path

from compiler.f1_lexical.lexer_xsd import _AFD_CONTENIDO, _AFD_ETIQUETA
from compiler.f4_dpda import dpda_lowering_xsd as L
from compiler.f4_dpda.dpda_lowering_xsd import LoweredXsd
from compiler.f5_emitter.c_emitter import _array, _text_literal

_RUNTIME_DIR = Path(__file__).resolve().parent

XSD_WIN_MAX = 4 * 1024 * 1024  # ventana deslizante del lexer (tope de un solo token)

# Códigos de token del lexer: los del DPDA más WS y COMMENT (que el parser descarta).
LEX_TOKEN_ID = {**L.TOKEN_ID, "WS": 10, "COMMENT": 11}
UNICODE_SYMBOLS = ("U_LETRA", "U_DIGITO", "U_OTRO")


@lru_cache(maxsize=1)
def unicode_ranges() -> tuple[tuple[int, ...], tuple[int, ...]]:
    """Rangos [lo, hi] de puntos de código no ASCII con str.isalpha() y str.isalnum()."""
    alpha: list[int] = []
    alnum: list[int] = []

    def add(ranges: list[int], cp: int) -> None:
        if ranges and ranges[-1] == cp - 1 and len(ranges) % 2 == 0:
            ranges[-1] = cp
        else:
            ranges.extend((cp, cp))

    for cp in range(128, 0x110000):
        if 0xD800 <= cp <= 0xDFFF:
            continue
        ch = chr(cp)
        if ch.isalpha():
            add(alpha, cp)
        if ch.isalnum():
            add(alnum, cp)
    return tuple(alpha), tuple(alnum)


def _symbols() -> list[str]:
    ascii_syms = sorted(s for s in _AFD_CONTENIDO.sigma if s not in UNICODE_SYMBOLS)
    return ascii_syms + list(UNICODE_SYMBOLS)


def _lexer_tables(afd, symbols: list[str]) -> tuple[list[str], list[int], int]:
    """(tabla de siguiente estado aplanada, token final por estado, nº de estados)."""
    sym_index = {s: i for i, s in enumerate(symbols)}
    states = [afd.q0] + sorted(q for q in afd.Q if q != afd.q0)
    state_index = {q: i for i, q in enumerate(states)}
    table = ["-1"] * (len(states) * len(symbols))
    for (state, symbol), dest in afd.delta.items():
        table[state_index[state] * len(symbols) + sym_index[symbol]] = str(state_index[dest])
    finals = [-1] * len(states)
    for state, token in afd.finales_a_token.items():
        finals[state_index[state]] = LEX_TOKEN_ID[token]
    return table, finals, len(states)


def _define_enum(prefix: str, names_values: dict[str, int]) -> list[str]:
    return [f"#define {prefix}{name} {value}" for name, value in names_values.items()]


def emit_c_source_xsd(lx: LoweredXsd) -> str:
    symbols = _symbols()
    sym_index = {s: i for i, s in enumerate(symbols)}
    lines: list[str] = []

    # --- constantes ---
    lines += [
        f"#define XSD_WIN_MAX {XSD_WIN_MAX}u",
        f"#define XSD_INITIAL {lx.initial_state}",
        f"#define XSD_ACCEPT {lx.accept_state}",
        f"#define XSD_NSYM {len(symbols)}",
        f"#define XSD_SYM_U_LETRA {sym_index['U_LETRA']}",
        f"#define XSD_SYM_U_DIGITO {sym_index['U_DIGITO']}",
        f"#define XSD_SYM_U_OTRO {sym_index['U_OTRO']}",
        f"#define XSD_WS_RAW {L.WS_RAW}",
        f"#define XSD_WS_COLLAPSE {L.WS_COLLAPSE}",
        f"#define XSD_WS_STRIP {L.WS_STRIP}",
    ]
    lines += _define_enum("XT_", LEX_TOKEN_ID)
    lines += _define_enum("XO_", {"NONE": L.OP_NONE, "PUSH": L.OP_PUSH, "POP": L.OP_POP, "UPDATE_MASK": L.OP_UPDATE_MASK})
    lines += _define_enum("XP_", {
        "SIMPLE_TYPE": L.PRED_SIMPLE_TYPE, "SIMPLE_EMPTY": L.PRED_SIMPLE_EMPTY, "CLOSE_NAME": L.PRED_CLOSE_NAME,
        "REQ_ATTRS": L.PRED_REQ_ATTRS, "ALL_REQUIRED": L.PRED_ALL_REQUIRED, "FAIL": L.PRED_FAIL,
    })
    lines += _define_enum("XK_", {"NONE": L.KEY_NONE, "EXACT": L.KEY_EXACT, "PREFIX": L.KEY_PREFIX})
    lines += _define_enum("XB_", {
        "STRING": L.K_STRING, "BOOLEAN": L.K_BOOLEAN, "INT": L.K_INT, "DECIMAL": L.K_DECIMAL, "FLOAT": L.K_FLOAT,
        "DATE": L.K_DATE, "TIME": L.K_TIME, "DATETIME": L.K_DATETIME, "NCNAME": L.K_NCNAME, "NAME": L.K_NAME,
        "NMTOKEN": L.K_NMTOKEN, "LANGUAGE": L.K_LANGUAGE,
    })
    lines += _define_enum("XF_", {
        "LENGTH": L.F_LENGTH, "MIN_LENGTH": L.F_MIN_LENGTH, "MAX_LENGTH": L.F_MAX_LENGTH,
        "MIN_INC": L.F_MIN_INC, "MAX_INC": L.F_MAX_INC, "MIN_EXC": L.F_MIN_EXC, "MAX_EXC": L.F_MAX_EXC,
        "TOTAL": L.F_TOTAL_DIGITS, "FRACTION": L.F_FRACTION_DIGITS, "FIXED": L.F_FIXED, "ENUM": L.F_ENUM,
    })

    # --- cadenas ---
    lines += _array("xsd_strings", "char *const", (_text_literal(s) for s in lx.strings), '""')
    lines += _array("xsd_string_len", "uint32_t", (f"{len(s.encode('utf-8'))}u" for s in lx.strings))
    lines += _array("xsd_token_names", "char *const", (_text_literal(n) for n in L.TOKEN_NAMES))

    # --- DPDA ---
    lines += _array(
        "xsd_trans", "xsd_trans_t",
        (
            f"{{{t.src},{t.dst},{t.key_str_id},{t.name_str_id},{t.ret_state},{t.pred_offset}u,{t.pred_len},"
            f"{t.token},{t.key_kind},{t.stack_op},{{0,0,0}},{t.bit}ULL,{t.all_bit}ULL}}"
            for t in lx.transitions
        ),
        "{0,0,0,0,0,0,0,0,0,0,{0,0,0},0,0}",
    )
    lines += _array("xsd_state_off", "uint32_t", (f"{v}u" for v in lx.state_offset))
    lines += _array("xsd_state_len", "uint32_t", (f"{v}u" for v in lx.state_len))
    lines += _array("xsd_preds", "xsd_pred_t", (f"{{{p.kind},{p.a},{p.b}}}" for p in lx.predicates), "{0,0,0}")
    lines += _array(
        "xsd_specs", "xsd_spec_t",
        (
            f"{{{s.base_str_id},{s.kind},{s.ws_mode},0,{s.lo_str_id},{s.hi_str_id},{s.flags}u,"
            f"{s.length}LL,{s.min_length}LL,{s.max_length}LL,{s.min_inc_str_id},{s.max_inc_str_id},"
            f"{s.min_exc_str_id},{s.max_exc_str_id},{s.total_digits}LL,{s.fraction_digits}LL,{s.fixed_str_id},"
            f"{s.enum_offset}u,{s.enum_len}u,{s.groups_offset}u,{s.groups_len}u}}"
            for s in lx.specs
        ),
        "{0}",
    )
    lines += _array("xsd_reqmaps", "xsd_range_t", (f"{{{o}u,{n}u}}" for o, n in lx.reqmaps), "{0,0}")
    lines += _array("xsd_req_entries", "xsd_req_entry_t", (f"{{{n},0,{b}ULL}}" for n, b in lx.req_entries), "{0,0,0}")
    lines += _array("xsd_enum_ids", "uint32_t", (f"{v}u" for v in lx.enum_ids))
    lines += _array("xsd_pattern_groups", "xsd_range_t", (f"{{{o}u,{n}u}}" for o, n in lx.pattern_groups), "{0,0}")
    lines += _array("xsd_pattern_dfa_ids", "uint32_t", (f"{v}u" for v in lx.pattern_dfa_ids))
    lines += _array("xsd_dfa_pattern", "int32_t", (str(d.pattern_str_id) for d in lx.dfas))

    # --- AFD de los pattern (mismo formato que el backend de JSON) ---
    dfa_entries: list[str] = []
    for d in lx.dfas:
        prefix = f"dpda_dfa_{d.dfa_id}"
        lines += _array(f"{prefix}_accept", "uint64_t", (f"{w}ULL" for w in d.accept_mask_words))
        lines += _array(f"{prefix}_ascii", "uint16_t", (f"{v}u" for v in d.ascii_to_class))
        lines += _array(f"{prefix}_extra_codes", "uint32_t", (f"{v}u" for v in d.extra_unicode_codes))
        lines += _array(f"{prefix}_extra_classes", "uint16_t", (f"{v}u" for v in d.extra_unicode_classes))
        lines += _array(f"{prefix}_trans", "uint16_t", (f"{v}u" for v in d.transitions))
        dfa_entries.append(
            "{"
            f"{d.num_states}u,{d.initial_state}u,{d.num_classes}u,{d.unicode_class}u,"
            f"{len(d.extra_unicode_codes)}u,0,"
            f"{prefix}_accept,{prefix}_ascii,{prefix}_extra_codes,{prefix}_extra_classes,{prefix}_trans"
            "}"
        )
    lines += _array("dpda_dfas", "dpda_dfa_t", dfa_entries, "{0,0,0,0,0,0,0,0,0,0,0}")

    # --- lexer XML: dos AFD de unión (contenido y etiqueta) ---
    ctable, cfinals, _ = _lexer_tables(_AFD_CONTENIDO, symbols)
    ttable, tfinals, _ = _lexer_tables(_AFD_ETIQUETA, symbols)
    lines += _array("xsd_lex_c_next", "int8_t", ctable)
    lines += _array("xsd_lex_c_tok", "int8_t", (str(v) for v in cfinals))
    lines += _array("xsd_lex_t_next", "int8_t", ttable)
    lines += _array("xsd_lex_t_tok", "int8_t", (str(v) for v in tfinals))
    lines += _array("xsd_sym_ascii", "uint8_t", (str(sym_index[_AFD_CONTENIDO.simbolo(chr(cp))]) for cp in range(128)))

    alpha, alnum = unicode_ranges()
    lines.append(f"#define XSD_ALPHA_N {len(alpha) // 2}u")
    lines.append(f"#define XSD_ALNUM_N {len(alnum) // 2}u")
    lines += _array("xsd_alpha_ranges", "uint32_t", (f"{v}u" for v in alpha))
    lines += _array("xsd_alnum_ranges", "uint32_t", (f"{v}u" for v in alnum))

    prefix = (_RUNTIME_DIR / "c_prefix.h").read_text(encoding="utf-8")
    prefix_xsd = (_RUNTIME_DIR / "c_prefix_xsd.h").read_text(encoding="utf-8")
    runtime = (_RUNTIME_DIR / "c_runtime_xsd.c").read_text(encoding="utf-8")
    return "\n".join([prefix, prefix_xsd, "", *lines, "", runtime, ""])


__all__ = ["emit_c_source_xsd"]
