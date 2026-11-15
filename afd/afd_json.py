from dataclasses import dataclass
from pathlib import Path

from afd import AFD

@dataclass(frozen=True)
class Token:
    tipo:   str | None
    lexema: str
    pos:    int = -1        # índice en la entrada original
    linea:  int = 0         # 1-based
    col:    int = 0         # 1-based

    def __str__(self):
        return f"{self.tipo}({self.lexema!r})@{self.linea}:{self.col}"

def _decode_markers(s: str) -> str:
    for k, v in MARKERS.items():
        s = s.replace(k, v)
    return s
def _posiciones(entrada: str):
    """Devuelve list[(linea, col)] alineado con entrada[i] (i=0..len)."""
    linea, col = 1, 1
    out = [(linea, col)]
    for c in entrada:
        if c == "\n":
            linea += 1
            col = 1
        else:
            col += 1
        out.append((linea, col))
    return out

def token_literal(ch: str, nombre: str) -> AFD:
    """AFD mínimo: q0 --ch--> q1*, emite 'nombre'."""
    return AFD(
        Q={"q0", "q1"},
        sigma={ch},
        delta={("q0", ch): "q1"},
        q0="q0",
        F={"q1"},
        finales_a_token={"q1": nombre},
    )

def construir_afds() -> tuple[AFD, AFD]:
    """Devuelve (union_afd para tokenizar, kleene_afd para validar secuencias)."""
    afds    = _cargar_afds_tablas()
    puncts  = [token_literal(ch, n) for ch, n in PUNCT.items()]
    todos   = afds + puncts
    nombres = ORDEN_TABLAS + list(PUNCT.values())

    union_afd  = AFD.union(*todos, nombres=nombres)
    kleene_afd = AFD.lexer(*todos, nombres=nombres)
    return union_afd, kleene_afd

def _cargar_afds_tablas() -> list[AFD]:
    faltan = [n for n in ORDEN_TABLAS
              if not (AFD_DEF_DIR / f"{n}_lexer.json").is_file()]
    if faltan:
        raise FileNotFoundError(f"Faltan AFDs en {AFD_DEF_DIR}: {faltan}")
    return [AFD.cargar_json(AFD_DEF_DIR / f"{n}_lexer.json") for n in ORDEN_TABLAS]

def tokenizar(afd, entrada, eof_char="\x04"):
    pos_2d = _posiciones(entrada)
    tokens = []
    pos = 0
    while pos < len(entrada):
        estado = afd.q0
        ultimo_accept = ultimo_tipo = None
        i = pos
        while i < len(entrada):
            c = entrada[i]
            if (estado, c) not in afd.delta:
                break
            estado = afd.delta[(estado, c)]
            i += 1
            if estado in afd.F:
                tipo = afd.clasificar(estado)
                if tipo is not None:
                    ultimo_accept, ultimo_tipo = i, tipo
            if estado == "q_e":
                break
        if ultimo_accept is None:
            linea, col = pos_2d[pos]
            raise SyntaxError(
                f"carácter inesperado {entrada[pos]!r} en línea {linea}, col {col}"
            )
        linea, col = pos_2d[pos]
        tokens.append(Token(ultimo_tipo, entrada[pos:ultimo_accept],
                            pos=pos, linea=linea, col=col))
        pos = ultimo_accept
    return tokens

EOF_CHAR = "\x04"

MARKERS = {
    "<TAB>":     "\t",
    "<NEWLINE>": "\n",
    "<RETURN>":  "\r",
    "<SPACE>":   " ",
    "<EOF>":     EOF_CHAR,
}

AFD_DEF_DIR   = Path(__file__).resolve().parent.parent / "UTILS/lexer/AFD_Def"
ORDEN_TABLAS  = ["WS", "TRUE", "FALSE", "NULL", "NUMBER", "STRING", "EOF"]
PUNCT         = {
    "{": "{", "}": "}",
    "[": "[", "]": "]",
    ",": ",", ":": ":",
}


afds = [AFD.cargar_json(D / f"{n}_lexer.json") for n in ORDEN_TABLAS]
punct_afds  = [token_literal(ch, name) for ch, name in PUNCT.items()]
punct_names = list(PUNCT.values())

super_afd = AFD.union(*afds, *punct_afds,
                      nombres=ORDEN_TABLAS + punct_names)
# token_afd.guardar_json(D / "ALL_union_lexer.json")

# super_afd = AFD.union(*afds, nombres=orden)
# super_afd.guardar_json(D / "ALL_lexer3.json")
# casos = [
#     ('"asdasd"truefalse',   ["STRING", "TRUE", "FALSE"]),
#     ('123-456',             ["NUMBER", "NUMBER"]),
#     ('true3null',           ["TRUE", "NUMBER", "NULL"]),
#     (' 1.5e-10 ',           ["WS", "NUMBER", "WS"]),
#     ('truetruetruetrue',    ["TRUE", "TRUE", "TRUE", "TRUE"]),
#     ('"a\\"b"',             ["STRING"]),
#     ('-123',                ["NUMBER"]),
#     ('null1e5',             ["NULL", "NUMBER"]),
#     ('true false',          ["TRUE", "WS", "FALSE"]),
#     ('abc',                 "ERROR"),
# ]
casos = [
    '{}',
    '[]',
    '{"k":1}',
    '[1,2,3]',
    '{"a":true,"b":null}',
    '[,]',            # tokens OK, parser rechazará
    'truefalse',
    '"x":',
]

for entrada in casos:
    print(f"\n{entrada!r}")
    for t in tokenizar(super_afd, entrada):
        print(f"  {t.tipo:<8} {t.lexema!r}")
# for entrada, esperado in casos:
#     print(f"\n>>> {entrada!r}")
#     try:
#         toks = tokenizar(super_afd, entrada)
#         tipos = [t.tipo for t in toks]
#         estado = "OK" if tipos == esperado else "FALLO"
#         print(f"  [{estado}] {tipos}")
#         for t in toks:
#             print(f"     {t.tipo:<7} {t.lexema!r}")
#     except SyntaxError as e:
#         estado = "OK" if esperado == "ERROR" else "FALLO"
#         print(f"  [{estado}] SyntaxError: {e}")
# print(sorted(super_afd.Q))
# print("F:", sorted(super_afd.F)[:5], "…")
# print("finales_a_token:", list(super_afd.finales_a_token.items()))

# for tok in tokenizar(super_afd, '"asdasd"truefalse'):
#     print(tok.tipo, repr(tok.lexema))
