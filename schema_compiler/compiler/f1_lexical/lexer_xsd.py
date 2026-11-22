"""
Fase 1 (XSD): análisis léxico de documentos XML (esquemas XSD y payloads XML).

Misma estrategia que el lexer JSON: AFD de unión por modo + Maximal Munch +
recuperación de errores en modo pánico. Como XML es sensible al contexto
(texto vs. nombres dentro de una etiqueta), se usan dos AFDs de unión, cargados con la
clase ``AFD`` desde sus tablas en ``config/`` (igual que ``config/json_lexer.json``):

  * Modo CONTENIDO (fuera de etiquetas): LT, LT_SLASH, PI, COMMENT, TEXT, WS, EOF
      -> config/xsd_lexer_contenido.json
  * Modo ETIQUETA  (dentro de <...>):    NAME, EQ, STRING, GT, SLASH_GT, WS, EOF
      -> config/xsd_lexer_etiqueta.json

LT / LT_SLASH pasan a modo ETIQUETA; GT / SLASH_GT regresan a modo CONTENIDO.
Las tablas se regeneran con ``scripts/build_afd_lexer_xsd.py``.
"""
import re
from pathlib import Path
from typing import Optional

from compiler.f1_lexical.afd import AFD
from compiler.f1_lexical.lexer import (
    EOF_CHAR,
    LexicalError,
    Token,
    _avanzar_coordenadas,
    comprimir_preview_tokens,
)

XML_WS = " \t\r\n"
TAG_DELIMITERS = set(XML_WS) | {">", "<", "=", "/", EOF_CHAR}
CDATA_OPEN = "<![CDATA["

# --- AFD de unión de cada modo: tablas (Q, Σ, δ, q0, F) en config/, como en JSON ---------------
CONFIG_DIR = Path(__file__).resolve().parent.parent.parent / "config"
AFD_CONTENIDO_PATH = CONFIG_DIR / "xsd_lexer_contenido.json"
AFD_ETIQUETA_PATH = CONFIG_DIR / "xsd_lexer_etiqueta.json"


class AFDXml(AFD):
    """AFD cuya δ es una tabla explícita (estado, símbolo) -> estado.

    Σ son los 99 símbolos ASCII del AFD de JSON más tres símbolos abstractos para los
    caracteres no ASCII (``U_LETRA``, ``U_DIGITO`` y ``U_OTRO``), de modo que el texto y los
    nombres XML admiten cualquier carácter Unicode. Las tablas se generan con
    ``scripts/build_afd_lexer_xsd.py``.
    """

    def simbolo(self, c: str) -> str:
        """Símbolo de Σ que representa al carácter `c`."""
        if c in self.sigma:
            return c
        if c.isalpha():
            return "U_LETRA"
        if c.isalnum():
            return "U_DIGITO"
        return "U_OTRO"

    def paso(self, estado: str, c: str) -> Optional[str]:
        """δ(estado, c), o None si no hay transición (AFD parcial)."""
        return self.delta.get((estado, self.simbolo(c)))


UnionAFD = AFDXml  # nombre histórico, usado por streaming_lexer_xsd.py

_AFD_CONTENIDO = AFDXml.cargar_json(AFD_CONTENIDO_PATH)
_AFD_ETIQUETA = AFDXml.cargar_json(AFD_ETIQUETA_PATH)


def _maximal_munch(afd: UnionAFD, entrada: str, pos: int) -> tuple[Optional[int], Optional[str]]:
    estado = afd.q0
    ultimo_accept, ultimo_tipo = None, None
    i, n = pos, len(entrada)
    while i < n:
        sig = afd.paso(estado, entrada[i])
        if sig is None:
            break
        estado = sig
        i += 1
        tipo = afd.finales_a_token.get(estado)
        if tipo is not None:
            ultimo_accept, ultimo_tipo = i, tipo
    return ultimo_accept, ultimo_tipo


def tokenizar_xml_con_recuperacion(entrada: str) -> tuple[list[Token], list[LexicalError]]:
    """Maximal Munch con cambio de modo y recuperación de errores léxicos (modo pánico)."""
    tokens: list[Token] = []
    errores: list[LexicalError] = []
    pos, fila, col, n = 0, 1, 1, len(entrada)
    en_etiqueta = False

    while pos < n:
        afd = _AFD_ETIQUETA if en_etiqueta else _AFD_CONTENIDO
        fin, tipo = _maximal_munch(afd, entrada, pos)

        if fin is None:
            if en_etiqueta:
                fin_err = pos + 1
                if entrada[pos] in ('"', "'"):
                    while fin_err < n and entrada[fin_err] not in ("\n", "\r", EOF_CHAR):
                        fin_err += 1
                else:
                    while fin_err < n and entrada[fin_err] not in TAG_DELIMITERS:
                        fin_err += 1
            else:
                # Comentario / PI / CDATA sin cerrar: consumir hasta la siguiente '<' o EOF
                fin_err = pos + 1
                while fin_err < n and entrada[fin_err] not in ("<", EOF_CHAR):
                    fin_err += 1
            mal = entrada[pos:fin_err]
            errores.append(LexicalError(
                lexema=mal, fila=fila, col=col, longitud=len(mal),
                mensaje=f"Fragmento léxico inválido {mal!r}",
            ))
            fila, col = _avanzar_coordenadas(mal, fila, col)
            pos = fin_err
            continue

        lexema = entrada[pos:fin]
        tokens.append(Token(tipo, lexema, fila=fila, col=col, pos=pos))
        fila, col = _avanzar_coordenadas(lexema, fila, col)
        pos = fin

        if tipo in ("LT", "LT_SLASH"):
            en_etiqueta = True
        elif tipo in ("GT", "SLASH_GT"):
            en_etiqueta = False

    return tokens, errores


_ENTIDADES = {"lt": "<", "gt": ">", "amp": "&", "quot": '"', "apos": "'"}
_RE_ENTIDAD = re.compile(r"&(#x[0-9A-Fa-f]+|#[0-9]+|[A-Za-z]+);")


def decodificar_entidades(texto: str) -> str:
    def repl(m: re.Match) -> str:
        ref = m.group(1)
        try:
            if ref.startswith("#x"):
                return chr(int(ref[2:], 16))
            if ref.startswith("#"):
                return chr(int(ref[1:]))
        except (ValueError, OverflowError):
            return m.group(0)  # referencia numérica fuera de rango: la rechaza la validación léxica
        return _ENTIDADES.get(ref, m.group(0))
    return _RE_ENTIDAD.sub(repl, texto)


# --- Validación de referencias a entidades (XML 1.0 bien formado) ------------------------------
_RE_REFERENCIA = re.compile(r"&(#x[0-9A-Fa-f]+|#[0-9]+|[A-Za-z_:][A-Za-z0-9_:.-]*);")


def _es_caracter_xml(codigo: int) -> bool:
    """Producción `Char` de XML 1.0."""
    return (
        codigo in (0x9, 0xA, 0xD)
        or 0x20 <= codigo <= 0xD7FF
        or 0xE000 <= codigo <= 0xFFFD
        or 0x10000 <= codigo <= 0x10FFFF
    )


def _problema_de_referencia(texto: str, i: int) -> Optional[tuple[str, str]]:
    """(referencia, mensaje) si la `&` en la posición `i` de `texto` no es una referencia válida."""
    m = _RE_REFERENCIA.match(texto, i)
    if m is None:
        return "&", "El carácter '&' debe escribirse como '&amp;' (referencia de entidad incompleta)"
    ref, cuerpo = m.group(0), m.group(1)
    if cuerpo.startswith("#"):
        base, digitos = (16, cuerpo[2:]) if cuerpo.startswith("#x") else (10, cuerpo[1:])
        codigo = int(digitos, base)
        if not _es_caracter_xml(codigo):
            return ref, f"Referencia de carácter inválida '{ref}': U+{codigo:X} no es un carácter XML"
        return None
    if cuerpo not in _ENTIDADES:
        return ref, (
            f"Entidad no definida '{ref}': solo existen &lt; &gt; &amp; &quot; &apos; "
            "y las referencias numéricas (&#65; o &#x41;)"
        )
    return None


def errores_de_entidades(tokens: list[Token]) -> list[LexicalError]:
    """Errores de referencias a entidades en texto y valores de atributo (no revisa CDATA)."""
    errores: list[LexicalError] = []
    for t in tokens:
        if t.tipo not in ("TEXT", "STRING") or t.lexema.startswith(CDATA_OPEN):
            continue
        texto = t.lexema
        i = texto.find("&")
        while i != -1:
            problema = _problema_de_referencia(texto, i)
            if problema is not None:
                ref, mensaje = problema
                fila, col = _avanzar_coordenadas(texto[:i], t.fila, t.col)
                errores.append(LexicalError(
                    lexema=ref, fila=fila, col=col, longitud=len(ref), mensaje=mensaje,
                ))
            i = texto.find("&", i + 1)
    return errores


def valor_texto_xml(lexema: str) -> str:
    """Valor lógico de un token TEXT (CDATA literal o texto con entidades)."""
    if lexema.startswith(CDATA_OPEN) and lexema.endswith("]]>"):
        return lexema[len(CDATA_OPEN):-3]
    return decodificar_entidades(lexema)


def valor_atributo_xml(lexema: str) -> str:
    """Valor lógico de un token STRING de atributo (sin comillas, con entidades decodificadas)."""
    return decodificar_entidades(lexema[1:-1])


def analyze_lexical_phase_xsd(source: str, preview_limit: int = 20) -> dict:
    """Ejecuta la Fase 1 (XSD/XML) y devuelve el resumen listo para FastAPI y Fase 2."""
    if not source.endswith(EOF_CHAR):
        source = source + EOF_CHAR

    tokens, errores = tokenizar_xml_con_recuperacion(source)
    errores = sorted(errores + errores_de_entidades(tokens), key=lambda e: (e.fila, e.col))

    # Tokens útiles para la Fase 2 (sin WS, COMMENT ni EOF)
    parser_tokens = [
        t.to_dict() for t in tokens if t.tipo not in ("WS", "EOF", "COMMENT")
    ]

    return {
        "valid": len(errores) == 0,
        "total_tokens": len(tokens),
        "significant_tokens": len(parser_tokens),
        "error_count": len(errores),
        "errors": [e.to_dict() for e in errores],
        "preview_tokens": comprimir_preview_tokens(tokens, limite=preview_limit),
        "_parser_tokens": parser_tokens,
    }
