import json
import unittest
from typing import Iterator

from compiler.f1_lexical.lexer import analyze_lexical_phase
from compiler.f1_lexical.streaming_lexer import (
    StreamingLexer,
    tokenize_bytes_stream,
)


def _iter_chunks(data: bytes, chunk_size: int) -> Iterator[bytes]:
    for i in range(0, len(data), chunk_size):
        yield data[i : i + chunk_size]


class TestStreamingLexer(unittest.TestCase):
    SAMPLE_PAYLOAD = json.dumps(
        {
            "contrato_id": "CTR-2026-00981",
            "empresa": "AndesTech - Bogota",
            "monto_total": 125430.75,
            "exponente_negativo": -3.14e-10,
            "activo": True,
            "suspendido": False,
            "observaciones": None,
            "clausulas": [
                {"codigo": "CL-01", "texto": "Linea 1\nLinea 2\t\"entrecomillado\""},
                {"codigo": "CL-02", "unicode_escape": "\u00e1\u00e9\u00ed\u00f3\u00fa\ud83d\ude80"},
            ],
        },
        ensure_ascii=True,
        indent=2,
    )

    def test_paridad_batch_vs_streaming_multiples_chunk_sizes(self) -> None:
        """
        Verifica igualdad exacta de tokens, lexemas, fila, columna y byte_offset
        partiendo el JSON en chunks de 1, 3, 17, 64, 1024 bytes y bloque único.
        """
        batch_res = analyze_lexical_phase(self.SAMPLE_PAYLOAD)
        self.assertTrue(batch_res["valid"], f"Errores en batch: {batch_res['errors']}")
        expected_tokens = batch_res["_parser_tokens"]

        raw_bytes = self.SAMPLE_PAYLOAD.encode("utf-8")

        for chunk_size in (1, 3, 17, 64, 1024, len(raw_bytes)):
            with self.subTest(chunk_size=chunk_size):
                stream_tokens, stream_errors = tokenize_bytes_stream(
                    _iter_chunks(raw_bytes, chunk_size)
                )
                self.assertEqual(stream_errors, [])
                self.assertEqual(stream_tokens[-1]["token"], "EOF")
                self.assertEqual(stream_tokens[-1]["byte_offset"], len(raw_bytes))

                significant = stream_tokens[:-1]
                self.assertEqual(len(significant), len(expected_tokens))

                for got, exp in zip(significant, expected_tokens):
                    self.assertEqual(got["token"], exp["token"])
                    self.assertEqual(got["lexema"], exp["lexema"])
                    self.assertEqual(got["fila"], exp["fila"])
                    self.assertEqual(got["col"], exp["col"])
                    sliced = raw_bytes[
                        got["byte_offset"] : got["byte_offset"] + got["byte_len"]
                    ].decode("utf-8")
                    self.assertEqual(sliced, got["lexema"])

    def test_corte_en_medio_de_escape_y_paridad_rechazo_fuera_de_universo(self) -> None:
        """
        1) Corta secuencias de escape JSON (\\u00e1, \\\", \\\\) byte a byte entre chunks.
        2) Verifica paridad exacta con el lexer batch al rechazar caracteres fuera de 0x20..0x7E.
        """
        payload_escaped = r'{"tag":"Bogot\u00e1 \"ok\" \\ fin"}'
        raw = payload_escaped.encode("utf-8")
        tokens, errors = tokenize_bytes_stream(_iter_chunks(raw, 1))
        self.assertEqual(errors, [])
        str_tokens = [t for t in tokens if t["token"] == "STRING"]
        self.assertEqual([t["lexema"] for t in str_tokens], ['"tag"', r'"Bogot\u00e1 \"ok\" \\ fin"'])

        # Paridad batch vs streaming con carácter fuera de UNIVERSE_PRINTABLE (0x20..0x7E)
        outside_universe = '{"tag":"ok\u2014fin"}'
        batch_out = analyze_lexical_phase(outside_universe)
        stream_toks, stream_errs = tokenize_bytes_stream(
            _iter_chunks(outside_universe.encode("utf-8"), 2)
        )
        self.assertFalse(batch_out["valid"])
        self.assertEqual(len(stream_errs), batch_out["error_count"])
        self.assertEqual(stream_errs[0].lexema, batch_out["errors"][0]["lexema"])

    def test_frontera_literales_en_borde_de_chunk(self) -> None:
        """
        Verifica que un literal partido entre chunks ('0' seguido de '3', o 'true' seguido de 'X')
        detecte la frontera inválida igual que en modo batch.
        """
        _, errs_num = tokenize_bytes_stream([b'{"x": 0', b'3}'])
        self.assertEqual(len(errs_num), 1)
        self.assertIn("03", errs_num[0].lexema)

        _, errs_bool = tokenize_bytes_stream([b'{"x": true', b'X}'])
        self.assertEqual(len(errs_bool), 1)
        self.assertIn("trueX", errs_bool[0].lexema)

    def test_utf8_invalido_y_truncado_al_eof(self) -> None:
        """Verifica recuperación controlada ante bytes UTF-8 corruptos o truncados al final."""
        corrupt = b'{"a": "ok\xff"} '
        _, errs = tokenize_bytes_stream([corrupt])
        self.assertGreaterEqual(len(errs), 1)
        self.assertIn("UTF-8", errs[0].mensaje)

        truncated = b'{"a": "\xf0\x9f'
        _, errs_trunc = tokenize_bytes_stream([truncated])
        self.assertGreaterEqual(len(errs_trunc), 1)

    def test_limite_anti_dos_max_token_bytes(self) -> None:
        """Verifica que una cadena sin cerrar que supere max_token_bytes dispare corte inmediato."""
        lexer = StreamingLexer(max_token_bytes=32)
        _, errs = lexer.feed(b'{"boom": "' + b"A" * 64)
        self.assertEqual(len(errs), 1)
        self.assertIn("excede el límite máximo de 32 bytes", errs[0].mensaje)

    def test_reset_y_reutilizacion_instancia(self) -> None:
        """Verifica que reset() reinicia coordenadas y offsets a 0 sin fugas de estado."""
        lexer = StreamingLexer()
        t1, e1 = lexer.feed(b'{"k": 1}')
        t1_end, e1_end = lexer.finish()
        self.assertEqual(e1 + e1_end, [])

        lexer.reset()
        self.assertEqual(lexer.current_position, (1, 1, 0))
        t2, e2 = lexer.feed(b'{"k": 2}')
        t2_end, e2_end = lexer.finish()
        self.assertEqual(e2 + e2_end, [])
        self.assertEqual([t["lexema"] for t in (t1 + t1_end)[:-1]], ["{", '"k"', ":", "1", "}"])
        self.assertEqual([t["lexema"] for t in (t2 + t2_end)[:-1]], ["{", '"k"', ":", "2", "}"])
        self.assertEqual(t2[0]["byte_offset"], 0)


if __name__ == "__main__":
    unittest.main(verbosity=2)
