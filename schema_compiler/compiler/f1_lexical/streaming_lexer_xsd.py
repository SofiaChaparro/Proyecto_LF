"""
Fase 1 (XSD): analizador léxico incremental orientado a bytes para XML.

Es el equivalente en streaming de `tokenizar_xml_con_recuperacion` (lexer_xsd.py),
con la misma estructura que `StreamingLexer` de JSON:
  * Mantiene paridad con el lexer completo: mismos AFDs de unión (contenido / etiqueta),
    Maximal Munch, cambio de modo y recuperación en modo pánico.
  * El modo (contenido o etiqueta) se conserva entre bloques.
  * Soporta cortes arbitrarios de bloques, incluso en medio de un carácter UTF-8.
  * Cota de memoria por token (cortafuegos anti-DoS).
No expande entidades: `&...;` se deja como texto, así que no hay expansión de entidades.
"""
from typing import Iterable, Optional

from compiler.f1_lexical.lexer import (
    EOF_CHAR,
    LexicalError,
    _avanzar_coordenadas,
)
from compiler.f1_lexical.lexer_xsd import (
    _AFD_CONTENIDO,
    _AFD_ETIQUETA,
    TAG_DELIMITERS,
    UnionAFD,
)
from compiler.f1_lexical.streaming_lexer import MAX_TOKEN_BYTES, StreamingLexer, StreamToken


def _munch(afd: UnionAFD, entrada: str, pos: int) -> tuple[Optional[int], Optional[str], int]:
    """Maximal Munch desde `pos`. Devuelve (fin_aceptado, tipo, indice_donde_se_detuvo)."""
    estado = afd.q0
    ultimo_accept: Optional[int] = None
    ultimo_tipo: Optional[str] = None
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
    return ultimo_accept, ultimo_tipo, i


class StreamingXmlLexer(StreamingLexer):
    """
    Lexer XML incremental. Reutiliza la decodificación UTF-8 por bloques, el cálculo de
    offsets en bytes, `feed()` y `finish()` de `StreamingLexer`; solo cambia el escaneo.
    Por defecto no emite WS ni COMMENT (igual que los tokens que consume la Fase 2).
    """

    def __init__(
        self,
        *,
        max_token_bytes: int = MAX_TOKEN_BYTES,
        include_ws: bool = False,
        include_comments: bool = False,
    ) -> None:
        self.afd = None  # el escaneo usa los AFDs de contenido y etiqueta
        self.max_token_bytes = max_token_bytes
        self.include_ws = include_ws
        self.include_comments = include_comments
        self.reset()

    def reset(self) -> None:
        super().reset()
        self._en_etiqueta: bool = False

    def _scan_available(self, is_eof: bool) -> tuple[list[dict], list[LexicalError]]:
        tokens: list[dict] = []
        errores: list[LexicalError] = []
        entrada = self._buf
        n = len(entrada)
        pos = 0

        while pos < n:
            token_start_byte = self._byte_positions[pos]
            buffered_bytes = self._total_bytes_fed - token_start_byte

            if buffered_bytes > self.max_token_bytes:
                bad_lex = entrada[pos:]
                bad_byte_len = self._byte_positions[n] - token_start_byte
                errores.append(
                    LexicalError(
                        lexema=bad_lex[:64] + ("..." if len(bad_lex) > 64 else ""),
                        fila=self._fila,
                        col=self._col,
                        longitud=bad_byte_len,
                        mensaje=(
                            f"Token excede el límite máximo de {self.max_token_bytes} bytes "
                            f"en byte {token_start_byte}"
                        ),
                    )
                )
                self._fila, self._col = _avanzar_coordenadas(bad_lex, self._fila, self._col)
                pos = n
                break

            afd = _AFD_ETIQUETA if self._en_etiqueta else _AFD_CONTENIDO
            fin, tipo, i = _munch(afd, entrada, pos)

            # El autómata llegó al final del buffer sin detenerse: puede seguir con más bytes.
            if i == n and not is_eof:
                break

            if fin is None:
                err_end = pos + 1
                if self._en_etiqueta:
                    if entrada[pos] in ('"', "'"):
                        while err_end < n and entrada[err_end] not in ("\n", "\r", EOF_CHAR):
                            err_end += 1
                    else:
                        while err_end < n and entrada[err_end] not in TAG_DELIMITERS:
                            err_end += 1
                else:
                    while err_end < n and entrada[err_end] not in ("<", EOF_CHAR):
                        err_end += 1

                # El extremo del fragmento erróneo aún no se conoce: esperar más bytes.
                if err_end == n and not is_eof:
                    break

                bad_lex = entrada[pos:err_end]
                errores.append(
                    LexicalError(
                        lexema=bad_lex,
                        fila=self._fila,
                        col=self._col,
                        longitud=len(bad_lex),
                        mensaje=f"Fragmento léxico inválido {bad_lex!r}",
                    )
                )
                self._fila, self._col = _avanzar_coordenadas(bad_lex, self._fila, self._col)
                pos = err_end
                continue

            lexema = entrada[pos:fin]
            byte_len = self._byte_positions[fin] - token_start_byte

            emitir = tipo != "EOF" and not (
                (tipo == "WS" and not self.include_ws)
                or (tipo == "COMMENT" and not self.include_comments)
            )
            if emitir:
                tokens.append(
                    StreamToken(
                        tipo=tipo,
                        lexema=lexema,
                        fila=self._fila,
                        col=self._col,
                        byte_offset=token_start_byte,
                        byte_len=byte_len,
                    ).to_dict()
                )

            self._fila, self._col = _avanzar_coordenadas(lexema, self._fila, self._col)
            pos = fin

            if tipo in ("LT", "LT_SLASH"):
                self._en_etiqueta = True
            elif tipo in ("GT", "SLASH_GT"):
                self._en_etiqueta = False

        if pos > 0:
            self._buf = self._buf[pos:]
            self._byte_positions = self._byte_positions[pos:]

        return tokens, errores


def tokenize_xml_bytes_stream(
    chunks: Iterable[bytes],
    *,
    max_token_bytes: int = MAX_TOKEN_BYTES,
    include_ws: bool = False,
    include_comments: bool = False,
) -> tuple[list[dict], list[LexicalError]]:
    """Tokeniza un iterable de bloques de bytes XML y devuelve (tokens, errores)."""
    lexer = StreamingXmlLexer(
        max_token_bytes=max_token_bytes,
        include_ws=include_ws,
        include_comments=include_comments,
    )
    all_tokens: list[dict] = []
    all_errors: list[LexicalError] = []
    for chunk in chunks:
        toks, errs = lexer.feed(chunk)
        all_tokens.extend(toks)
        all_errors.extend(errs)
    end_toks, end_errs = lexer.finish()
    all_tokens.extend(end_toks)
    all_errors.extend(end_errs)
    return all_tokens, all_errors
