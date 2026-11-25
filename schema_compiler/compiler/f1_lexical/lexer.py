from dataclasses import dataclass
from pathlib import Path
from typing import Optional

from compiler.f1_lexical.afd import AFD
from compiler.f1_lexical.json_validation import check_surrogate_escapes

EOF_CHAR = "\x04"
JSON_DELIMITERS = {" ", "\t", "\n", "\r", "{", "}", "[", "]", ":", ",", EOF_CHAR}
LITERAL_TOKENS = {"NUMBER", "TRUE", "FALSE", "NULL"}

JSON_UNION_AFD_PATH = Path(__file__).resolve().parent.parent.parent / "config/json_lexer.json"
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


@dataclass(frozen=True)
class LexicalError:
    lexema: str
    fila: int
    col: int
    longitud: int
    mensaje: str

    def to_dict(self) -> dict:
        return {
            "lexema": self.lexema,
            "fila": self.fila,
            "col": self.col,
            "longitud": self.longitud,
            "mensaje": self.mensaje,
        }


def obtener_union_afd(afd_path: Path = JSON_UNION_AFD_PATH) -> AFD:
    global _CACHED_UNION_AFD
    if _CACHED_UNION_AFD is None:
        _CACHED_UNION_AFD = AFD.cargar_json(afd_path)
    return _CACHED_UNION_AFD


def _avanzar_coordenadas(lexema: str, fila: int, col: int) -> tuple[int, int]:
    saltos = lexema.count("\n")
    if saltos > 0:
        return fila + saltos, len(lexema) - lexema.rfind("\n")
    return fila, col + len(lexema)


def tokenizar_con_recuperacion(afd: AFD, entrada: str) -> tuple[list[Token], list[LexicalError]]:
    """
    Analiza toda la entrada con Maximal Munch y recuperación de errores léxicos
    sincronizando en delimitadores JSON.
    """
    tokens: list[Token] = []
    errores: list[LexicalError] = []
    pos = 0
    fila = 1
    col = 1
    n = len(entrada)

    while pos < n:
        estado = afd.q0
        ultimo_accept, ultimo_tipo = None, None
        i = pos

        while i < n:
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

        # Verificar que un literal (ej. '0' en '03') no quede pegado a caracteres inválidos
        frontera_invalida = (
            ultimo_accept is not None
            and ultimo_tipo in LITERAL_TOKENS
            and ultimo_accept < n
            and entrada[ultimo_accept] not in JSON_DELIMITERS
        )

        if ultimo_accept is None or frontera_invalida:
            # Modo pánico: consumir el fragmento inválido completo hasta el siguiente delimitador
            err_end = pos + 1
            if entrada[pos] == '"':
                # Cadena sin cerrar: detenerse en salto de línea o EOF para no tragar todo el archivo
                while err_end < n and entrada[err_end] not in ("\n", "\r", EOF_CHAR):
                    err_end += 1
            else:
                while err_end < n and entrada[err_end] not in JSON_DELIMITERS:
                    err_end += 1

            bad_lex = entrada[pos:err_end]
            errores.append(
                LexicalError(
                    lexema=bad_lex,
                    fila=fila,
                    col=col,
                    longitud=len(bad_lex),
                    mensaje=f"Fragmento léxico inválido {bad_lex!r}",
                )
            )
            fila, col = _avanzar_coordenadas(bad_lex, fila, col)
            pos = err_end
            continue

        lexema = entrada[pos:ultimo_accept]
        tokens.append(Token(ultimo_tipo, lexema, fila=fila, col=col, pos=pos))
        fila, col = _avanzar_coordenadas(lexema, fila, col)
        pos = ultimo_accept

    return tokens, errores


def comprimir_preview_tokens(tokens: list[Token], limite: int = 20) -> list[dict]:
    """
    Colapsa tokens consecutivos de relleno (WS, EOF) y limita la salida a 'limite'
    elementos para reducir el payload HTTP hacia el frontend.
    """
    comprimidos: list[dict] = []
    i = 0
    while i < len(tokens) and len(comprimidos) < limite:
        tok = tokens[i]
        if tok.tipo in ("WS", "EOF"):
            count = 1
            while i + count < len(tokens) and tokens[i + count].tipo == tok.tipo:
                count += 1
            comprimidos.append({
                "token": tok.tipo,
                "lexema": f"({count}x {tok.tipo})" if count > 1 else repr(tok.lexema),
                "fila": tok.fila,
                "col": tok.col,
                "repeticiones": count,
            })
            i += count
        else:
            item = tok.to_dict()
            item["repeticiones"] = 1
            comprimidos.append(item)
            i += 1
    return comprimidos


def analyze_lexical_phase(source: str, preview_limit: int = 20) -> dict:
    """Ejecuta la Fase 1 completa y devuelve el resumen listo para FastAPI y Fase 2."""
    if not source.endswith(EOF_CHAR):
        source = source + EOF_CHAR

    afd = obtener_union_afd()
    tokens, errores = tokenizar_con_recuperacion(afd, source)

    # El AFD valida la forma del token STRING, pero no el contenido de los
    # escapes \uXXXX. Rechazamos surrogates aislados como hacen los backends
    # C/Rust (RFC 8259 §8.2: no codifican caracteres Unicode válidos).
    for tok in tokens:
        if tok.tipo != "STRING":
            continue
        problema = check_surrogate_escapes(tok.lexema)
        if problema is None:
            continue
        offset, mensaje = problema
        fila, col = _avanzar_coordenadas(tok.lexema[:offset], tok.fila, tok.col)
        errores.append(
            LexicalError(
                lexema=tok.lexema,
                fila=fila,
                col=col,
                longitud=len(tok.lexema),
                mensaje=f"Surrogate aislado en cadena JSON: {mensaje} (RFC 8259 §8.2)",
            )
        )

    # Tokens útiles que pasarán a la Fase 2 (sin WS ni EOF)
    parser_tokens = [
        t.to_dict() for t in tokens if t.tipo not in ("WS", "EOF")
    ]

    return {
        "valid": len(errores) == 0,
        "total_tokens": len(tokens),
        "significant_tokens": len(parser_tokens),
        "error_count": len(errores),
        "errors": [e.to_dict() for e in errores],
        "preview_tokens": comprimir_preview_tokens(tokens, limite=preview_limit),
        "_parser_tokens": parser_tokens,  # Uso interno del backend para Fase 2 (no se envía al frontend)
    }
