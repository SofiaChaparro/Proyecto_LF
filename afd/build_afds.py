"""
Genera todos los AFD a partir de tablas LaTeX en UTILS/lexer/tablas_transicion.
Salida: UTILS/lexer/AFD_Def/<NOMBRE>_lexer.json
"""
from __future__ import annotations
import re
import sys
from pathlib import Path

from afd import AFD
from conversor_afd import latex_table_to_afd

_LATEX_CLEAN = re.compile(r"[{}\^]")

# ─── Universo de caracteres ───
UNIVERSE_PRINTABLE = set(chr(c) for c in range(0x20, 0x7F))
EOF_CHAR = "\x04"
UNIVERSE = UNIVERSE_PRINTABLE | {"\t", "\n", "\r", EOF_CHAR}

# ─── Definiciones de alfabetos (claves = lo que aparece en sigma) ───
HEX_ALL = set("0123456789abcdefABCDEF")
CF_SET  = {"b", "f"}                 # escapes JSON válidos (lowercase)
H_SET   = HEX_ALL - CF_SET           # hex sin b,f (incluye B,F)

def alfabetos_ws():
    WS = {" ", "\t", "\n", "\r"}
    return {"ws": WS, "o_5": UNIVERSE - WS}

def alfabetos_eof():
    return {"EOF": {EOF_CHAR}, "o_5": UNIVERSE - {EOF_CHAR}}

def alfabetos_true():
    T, R, U, E = {"t"}, {"r"}, {"u"}, {"e"}
    return {"t": T, "r": R, "u": U, "e": E, "o_2": UNIVERSE - (T|R|U|E)}

def alfabetos_false():
    F, A, L, S, E = {"f"}, {"a"}, {"l"}, {"s"}, {"e"}
    return {"f": F, "a": A, "l": L, "s": S, "e": E,
            "o_3": UNIVERSE - (F|A|L|S|E)}

def alfabetos_null():
    N, U, L = {"n"}, {"u"}, {"l"}
    return {"n": N, "u": U, "l": L, "o_4": UNIVERSE - (N|U|L)}

def alfabetos_number():
    NEG, SUM, CERO = {"-"}, {"+"}, {"0"}
    NUM, PUNTO, EXP = set("123456789"), {"."}, {"e", "E"}
    return {
        "neg":    NEG,
        "sum":    SUM,
        "cero":   CERO,
        "num":    NUM,
        "punto":  PUNTO,
        "exp":    EXP,
        "N_otro": UNIVERSE - (NEG|SUM|CERO|NUM|PUNTO|EXP),
    }

def alfabetos_string():
    Q, E, U = {'"'}, {"\\"}, {"u"}
    C = {"/", "n", "r", "t"}
    O = UNIVERSE - (Q | E | H_SET | C | CF_SET | U)
    return {"q": Q, "e": E, "H": H_SET, "c": C, "cf": CF_SET, "u": U, "o": O}

REGISTRY = {
    "WS":     alfabetos_ws,
    "EOF":    alfabetos_eof,
    "TRUE":   alfabetos_true,
    "FALSE":  alfabetos_false,
    "NULL":   alfabetos_null,
    "NUMBER": alfabetos_number,
    "STRING": alfabetos_string,
}

# ─── Normalización de claves de sigma ───
_IDENT_RE = re.compile(r"[A-Za-z][A-Za-z0-9_]*")

def resolver_clave(sym: str, alfabetos: dict) -> str | None:
    """Mapea la clave que salió del parser a la clave canónica de alfabetos."""
    if sym in alfabetos:
        return sym
    # Probar los identificadores de derecha a izquierda
    tokens = _IDENT_RE.findall(sym)
    for tok in reversed(tokens):
        if tok in alfabetos:
            return tok
    return None

def _norm_estado(s: str | None) -> str | None:
    """'q_{T4}^*' -> 'q_T4' ; 'q_{N1}' -> 'q_N1' ; 'q0' -> 'q0'."""
    if not isinstance(s, str):
        return s
    s = _LATEX_CLEAN.sub("", s).strip()
    return s

def main() -> int:
    script_dir   = Path(__file__).resolve().parent
    project_root = script_dir.parent
    entrada      = project_root / "UTILS/lexer/tablas_transicion"
    salida       = project_root / "UTILS/lexer/AFD_Def"
    salida.mkdir(parents=True, exist_ok=True)

    if not entrada.is_dir():
        print(f"[ERR] No existe: {entrada}", file=sys.stderr)
        return 2

    errores = 0
    for tex in sorted(entrada.glob("*.tex")):
        nombre = tex.stem.upper()
        if nombre not in REGISTRY:
            print(f"[SKIP] {tex.name}: sin definición de alfabetos", file=sys.stderr)
            continue

        try:
            table = tex.read_text(encoding="utf-8").replace("\n", " ")
            Q, F, q0, sigma, delta = latex_table_to_afd(table)

            Q_norm  = {_norm_estado(q) for q in Q}
            F_norm  = {_norm_estado(f) for f in F}
            q0_norm = _norm_estado(q0)
            delta_norm = {
                (_norm_estado(q), s): _norm_estado(d)
                for (q, s), d in delta.items()
            }
            Q, F, q0, delta = Q_norm, F_norm, q0_norm, delta_norm

            alfabetos = REGISTRY[nombre]()

            # Normalizar claves de sigma y delta
            mapping = {}
            for s in sigma:
                canonical = resolver_clave(s, alfabetos)
                if canonical is None:
                    print(f"[WARN] [{nombre}] sigma '{s}' sin alfabeto asociado",
                          file=sys.stderr)
                else:
                    mapping[s] = canonical

            sigma_n = {mapping.get(s, s) for s in sigma}
            delta_n = {
                (q, mapping.get(s, s)): d for (q, s), d in delta.items()
            }

            afd = AFD(Q, sigma_n, delta_n, q0, F, alfabetos)
            out = salida / f"{nombre}_lexer.json"
            afd.guardar_json(out)
            print(f"[OK] {nombre:<8} {out.name:<22} "
                  f"|Q|={len(afd.Q)} |Σ|={len(afd.sigma)} |F|={len(afd.F)}")

        except AssertionError as e:
            errores += 1
            msg = str(e)
            if "Transición inválida" in msg:
                print(f"[ERR] {tex.name}: probable '−' que el parser no omitió. "
                      f"Detalle: {msg}", file=sys.stderr)
            else:
                print(f"[ERR] {tex.name}: {msg}", file=sys.stderr)
        except Exception as e:
            errores += 1
            print(f"[ERR] {tex.name}: {type(e).__name__}: {e}", file=sys.stderr)

    print(f"\n{'✗ ' + str(errores) + ' archivo(s) con error' if errores else '✓ OK'}")
    return 1 if errores else 0


if __name__ == "__main__":
    raise SystemExit(main())
