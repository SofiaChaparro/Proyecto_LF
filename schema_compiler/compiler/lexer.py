from dataclasses import dataclass
from pathlib import Path
from typing import Optional

from .afd import AFD

EOF_CHAR = "\x04"

AFD_DEF_DIR = Path(__file__).resolve().parent.parent.parent / "UTILS/lexer/AFD_Def"

ORDEN_TABLAS = ["WS", "TRUE", "FALSE", "NULL", "NUMBER", "STRING", "EOF"]
PUNCT = {
    "{": "LBRACE",
    "}": "RBRACE",
    "[": "LBRACKET",
    "]": "RBRACKET",
    ",": "COMMA",
    ":": "COLON",
}

# Cache en memoria para no reconstruir el AFD unión en cada compilación
_CACHED_UNION_AFD: Optional[AFD] = None


@dataclass(frozen=True)
class Token:
    tipo: str
    lexema: str
    fila: int
    col: int
    pos: int = -1

    def to_dict(self) -> dict:
        return {
            "token": self.tipo,
            "lexema": self.lexema,
            "fila": self.fila,
            "col": self.col,
        }


def _token_literal(ch: str, nombre: str) -> AFD:
    """AFD mínimo: q0 --ch--> q1*, emite 'nombre'."""
    return AFD(
        Q={"q0", "q1"},
        sigma={ch},
        delta={("q0", ch): "q1"},
        q0="q0",
        F={"q1"},
        finales_a_token={"q1": nombre},
    )


def _cargar_afds_tablas(afd_dir: Path = AFD_DEF_DIR) -> list[AFD]:
    faltan = [n for n in ORDEN_TABLAS if not (afd_dir / f"{n}_lexer.json").is_file()]
    if faltan:
        raise FileNotFoundError(f"Faltan AFDs en {afd_dir}: {faltan}")
    return [AFD.cargar_json(afd_dir / f"{n}_lexer.json") for n in ORDEN_TABLAS]


def obtener_union_afd(afd_dir: Path = AFD_DEF_DIR) -> AFD:
    """Construye (y cachea) el AFD unión para tokenizar JSON."""
    global _CACHED_UNION_AFD
    if _CACHED_UNION_AFD is None:
        afds = _cargar_afds_tablas(afd_dir)
        puncts = [_token_literal(ch, n) for ch, n in PUNCT.items()]
        todos = afds + puncts
        nombres = ORDEN_TABLAS + list(PUNCT.values())
        _CACHED_UNION_AFD = AFD.union(*todos, nombres=nombres)
    return _CACHED_UNION_AFD


def tokenizar(afd: AFD, entrada: str) -> list[Token]:
    """Maximal munch: consume todo lo posible, retrocede al último F alcanzado."""
    tokens: list[Token] = []
    pos = 0
    fila = 1
    col = 1

    while pos < len(entrada):
        estado = afd.q0
        ultimo_accept, ultimo_tipo = None, None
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
            raise SyntaxError(
                f"Error léxico en {fila}:{col}: carácter inesperado {entrada[pos]!r}"
            )

        lexema = entrada[pos:ultimo_accept]
        tokens.append(Token(ultimo_tipo, lexema, fila=fila, col=col, pos=pos))

        # Actualizar fila y columna avanzando sobre el lexema consumido
        saltos = lexema.count("\n")
        if saltos > 0:
            fila += saltos
            col = len(lexema) - lexema.rfind("\n")
        else:
            col += len(lexema)

        pos = ultimo_accept

    return tokens


def tokenize_json(source: str, afd_dir: Path = AFD_DEF_DIR) -> list[dict]:
    """
    Punto de entrada para el compilador.
    Añade EOF_CHAR si falta y devuelve los tokens en formato diccionario.
    """
    if not source.endswith(EOF_CHAR):
        source = source + EOF_CHAR

    afd = obtener_union_afd(afd_dir)
    tokens = tokenizar(afd, source)
    return [t.to_dict() for t in tokens]
