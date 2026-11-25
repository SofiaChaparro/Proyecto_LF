import codecs
from dataclasses import dataclass
from typing import Iterable, Optional

from compiler.f1_lexical.afd import AFD
from compiler.f1_lexical.json_validation import check_surrogate_escapes
from compiler.f1_lexical.lexer import (
    EOF_CHAR,
    JSON_DELIMITERS,
    LITERAL_TOKENS,
    LexicalError,
    _avanzar_coordenadas,
    obtener_union_afd,
)

MAX_TOKEN_BYTES = 65536


@dataclass(frozen=True)
class StreamToken:
    tipo: str
    lexema: str
    fila: int
    col: int
    byte_offset: int
    byte_len: int

    def to_dict(self) -> dict:
        return {
            "token": self.tipo,
            "lexema": self.lexema,
            "fila": self.fila,
            "col": self.col,
            "byte_offset": self.byte_offset,
            "byte_len": self.byte_len,
        }


class StreamingLexer:
    """
    Analizador léxico incremental orientado a bytes para JSON (RFC 8259).
    Mantiene paridad exacta con `tokenizar_con_recuperacion` usando Maximal Munch
    sobre el AFD unión, soportando corte arbitrario de chunks UTF-8 y cota de memoria.
    """

    def __init__(
        self,
        afd: Optional[AFD] = None,
        *,
        max_token_bytes: int = MAX_TOKEN_BYTES,
        include_ws: bool = False,
    ) -> None:
        self.afd: AFD = afd if afd is not None else obtener_union_afd()
        self.max_token_bytes = max_token_bytes
        self.include_ws = include_ws
        self.reset()

    def reset(self) -> None:
        self._decoder = codecs.getincrementaldecoder("utf-8")(errors="strict")
        self._buf: str = ""
        # _byte_positions[k] = byte_offset absoluto donde inicia self._buf[k].
        # Siempre mantiene len(_byte_positions) == len(_buf) + 1.
        self._byte_positions: list[int] = [0]
        self._total_bytes_fed: int = 0
        self._last_decoded_byte: int = 0
        self._fila: int = 1
        self._col: int = 1
        self._finished: bool = False

    @property
    def total_bytes_fed(self) -> int:
        return self._total_bytes_fed

    @property
    def current_position(self) -> tuple[int, int, int]:
        """Retorna (fila, col, byte_offset) actual del cursor léxico."""
        return self._fila, self._col, self._byte_positions[0]

    def _append_decoded_text(self, text: str) -> None:
        if not text:
            return
        curr_byte = self._last_decoded_byte
        new_positions: list[int] = []
        for ch in text:
            curr_byte += len(ch.encode("utf-8"))
            new_positions.append(curr_byte)
        self._buf += text
        self._byte_positions.extend(new_positions)
        self._last_decoded_byte = curr_byte

    def _decode_chunk(self, chunk: bytes, final: bool) -> list[LexicalError]:
        errores: list[LexicalError] = []
        if not chunk and not final:
            return errores

        self._total_bytes_fed += len(chunk)
        try:
            text = self._decoder.decode(chunk, final=final)
            self._append_decoded_text(text)
            return errores
        except UnicodeDecodeError:
            # Recuperación byte a byte ante secuencia UTF-8 truncada o inválida
            pending_prev, _ = self._decoder.getstate()
            self._decoder.reset()
            raw = pending_prev + chunk
            idx = 0
            while idx < len(raw):
                try:
                    ch_txt = self._decoder.decode(raw[idx : idx + 1], final=False)
                    self._append_decoded_text(ch_txt)
                    idx += 1
                except UnicodeDecodeError as byte_err:
                    self._decoder.reset()
                    bad_byte = raw[idx : idx + 1]
                    err_offset = self._last_decoded_byte
                    errores.append(
                        LexicalError(
                            lexema=repr(bad_byte),
                            fila=self._fila,
                            col=self._col,
                            longitud=1,
                            mensaje=f"Secuencia UTF-8 inválida en byte {err_offset}: {byte_err.reason}",
                        )
                    )
                    self._last_decoded_byte += 1
                    self._byte_positions[-1] = self._last_decoded_byte
                    self._col += 1
                    idx += 1

            if final:
                rem, _ = self._decoder.getstate()
                if rem:
                    self._decoder.reset()
                    err_offset = self._last_decoded_byte
                    errores.append(
                        LexicalError(
                            lexema=repr(rem),
                            fila=self._fila,
                            col=self._col,
                            longitud=len(rem),
                            mensaje=f"Secuencia UTF-8 truncada al final del flujo en byte {err_offset}",
                        )
                    )
                    self._last_decoded_byte += len(rem)
                    self._byte_positions[-1] = self._last_decoded_byte
                    self._col += len(rem)
        return errores

    def _scan_available(self, is_eof: bool) -> tuple[list[dict], list[LexicalError]]:
        tokens: list[dict] = []
        errores: list[LexicalError] = []
        afd = self.afd
        entrada = self._buf
        n = len(entrada)
        pos = 0

        while pos < n:
            token_start_byte = self._byte_positions[pos]
            buffered_bytes = self._total_bytes_fed - token_start_byte

            if buffered_bytes > self.max_token_bytes:
                # Cortafuegos anti-DoS: token sin cerrar excede MAX_TOKEN_BYTES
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

            estado = afd.q0
            ultimo_accept: Optional[int] = None
            ultimo_tipo: Optional[str] = None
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

            # Si el AFD llegó al final del buffer disponible sin detenerse y aún no es EOF,
            # pausar en `pos` para continuar exactamente desde aquí con el siguiente chunk.
            if i == n and not is_eof and estado != "q_e":
                break

            # Si un literal termina exactamente en el borde del chunk y aún no es EOF,
            # esperar el siguiente byte para verificar que no siga un carácter inválido (ej. '03' o 'trueX').
            if (
                ultimo_accept == n
                and ultimo_tipo in LITERAL_TOKENS
                and not is_eof
            ):
                break

            frontera_invalida = (
                ultimo_accept is not None
                and ultimo_tipo in LITERAL_TOKENS
                and ultimo_accept < n
                and entrada[ultimo_accept] not in JSON_DELIMITERS
            )

            if ultimo_accept is None or frontera_invalida:
                err_end = pos + 1
                if entrada[pos] == '"':
                    while err_end < n and entrada[err_end] not in ("\n", "\r", EOF_CHAR):
                        err_end += 1
                    # Si la cadena aún no encuentra cierre ni salto de línea y faltan chunks, esperar
                    if err_end == n and not is_eof:
                        break
                else:
                    while err_end < n and entrada[err_end] not in JSON_DELIMITERS:
                        err_end += 1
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

            lexema = entrada[pos:ultimo_accept]
            byte_len = self._byte_positions[ultimo_accept] - token_start_byte
            tok_tipo = ultimo_tipo or "EOF"

            if tok_tipo == "STRING":
                problema = check_surrogate_escapes(lexema)
                if problema is not None:
                    offset, mensaje = problema
                    prefix = lexema[:offset]
                    err_fila, err_col = _avanzar_coordenadas(prefix, self._fila, self._col)
                    errores.append(
                        LexicalError(
                            lexema=lexema,
                            fila=err_fila,
                            col=err_col,
                            longitud=len(lexema),
                            mensaje=(
                                "Surrogate aislado en cadena JSON: "
                                f"{mensaje} (RFC 8259 §8.2)"
                            ),
                        )
                    )
                    # El token queda marcado como inválido; no se emite.
                    self._fila, self._col = _avanzar_coordenadas(lexema, self._fila, self._col)
                    pos = ultimo_accept
                    continue

            if tok_tipo != "EOF" and (self.include_ws or tok_tipo != "WS"):
                tokens.append(
                    StreamToken(
                        tipo=tok_tipo,
                        lexema=lexema,
                        fila=self._fila,
                        col=self._col,
                        byte_offset=token_start_byte,
                        byte_len=byte_len,
                    ).to_dict()
                )

            self._fila, self._col = _avanzar_coordenadas(lexema, self._fila, self._col)
            pos = ultimo_accept

        # Compactar prefijo ya consumido
        if pos > 0:
            self._buf = self._buf[pos:]
            self._byte_positions = self._byte_positions[pos:]

        return tokens, errores

    def feed(self, chunk: bytes) -> tuple[list[dict], list[LexicalError]]:
        """Alimenta un bloque de bytes y devuelve (tokens_listos, errores_lexicos)."""
        if self._finished:
            raise RuntimeError("No se puede llamar feed() después de finish() sin reset()")
        errores = self._decode_chunk(chunk, final=False)
        tokens, scan_errors = self._scan_available(is_eof=False)
        errores.extend(scan_errors)
        return tokens, errores

    def finish(self) -> tuple[list[dict], list[LexicalError]]:
        """Cierra el flujo UTF-8, vacía el último token Maximal Munch y emite EOF."""
        if self._finished:
            return [], []
        self._finished = True
        errores = self._decode_chunk(b"", final=True)

        # Inyectar marcador lógico EOF_CHAR (sin incrementar bytes de entrada)
        eof_byte = self._last_decoded_byte
        self._buf += EOF_CHAR
        self._byte_positions.append(eof_byte)

        tokens, scan_errors = self._scan_available(is_eof=True)
        errores.extend(scan_errors)
        tokens.append(
            StreamToken(
                tipo="EOF",
                lexema="",
                fila=self._fila,
                col=self._col,
                byte_offset=eof_byte,
                byte_len=0,
            ).to_dict()
        )
        return tokens, errores


def tokenize_bytes_stream(
    chunks: Iterable[bytes],
    *,
    afd: Optional[AFD] = None,
    max_token_bytes: int = MAX_TOKEN_BYTES,
    include_ws: bool = False,
) -> tuple[list[dict], list[LexicalError]]:
    """Utilidad de conveniencia para tokenizar un iterable de chunks de bytes."""
    lexer = StreamingLexer(afd=afd, max_token_bytes=max_token_bytes, include_ws=include_ws)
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
