"""Pruebas del lexer XML (modo XSD) basado en tablas AFD, como el lexer de JSON."""

from __future__ import annotations

import importlib.util
import unittest
from pathlib import Path

from compiler.f1_lexical.afd import AFD
from compiler.f1_lexical.lexer_xsd import (
    AFD_CONTENIDO_PATH,
    AFD_ETIQUETA_PATH,
    _AFD_CONTENIDO,
    _AFD_ETIQUETA,
    analyze_lexical_phase_xsd,
    tokenizar_xml_con_recuperacion,
)
from compiler.f1_lexical.streaming_lexer_xsd import tokenize_xml_bytes_stream

SCRIPT = Path(__file__).resolve().parent.parent / "scripts" / "build_afd_lexer_xsd.py"
SIMBOLOS_UNICODE = {"U_LETRA", "U_DIGITO", "U_OTRO"}


def _tipos(texto: str) -> list[tuple[str, str]]:
    tokens, errores = tokenizar_xml_con_recuperacion(texto + "\x04")
    assert not errores, errores
    return [(t.tipo, t.lexema) for t in tokens if t.tipo not in ("WS", "EOF")]


class TestTablasAFD(unittest.TestCase):
    def test_son_afd_formales_cargados_desde_config(self) -> None:
        for afd, ruta in ((_AFD_CONTENIDO, AFD_CONTENIDO_PATH), (_AFD_ETIQUETA, AFD_ETIQUETA_PATH)):
            self.assertIsInstance(afd, AFD)
            self.assertTrue(Path(ruta).exists())
            self.assertIn(afd.q0, afd.Q)
            self.assertTrue(afd.F <= afd.Q)
            # cada estado final reconoce exactamente un tipo de token
            self.assertEqual(set(afd.finales_a_token), afd.F)
            # δ es una función: cada (estado, símbolo) tiene a lo sumo un destino por construcción
            for (estado, simbolo), destino in afd.delta.items():
                self.assertIn(estado, afd.Q)
                self.assertIn(simbolo, afd.sigma)
                self.assertIn(destino, afd.Q)

    def test_alfabeto_ascii_mas_clases_unicode(self) -> None:
        for afd in (_AFD_CONTENIDO, _AFD_ETIQUETA):
            ascii_sigma = {s for s in afd.sigma if s not in SIMBOLOS_UNICODE}
            self.assertEqual(len(ascii_sigma), 99)  # mismos 99 símbolos que el AFD de JSON
            self.assertTrue(SIMBOLOS_UNICODE <= afd.sigma)

    def test_tokens_de_cada_modo(self) -> None:
        self.assertEqual(
            set(_AFD_CONTENIDO.finales_a_token.values()),
            {"LT", "LT_SLASH", "TEXT", "PI", "COMMENT", "WS", "EOF"},
        )
        self.assertEqual(
            set(_AFD_ETIQUETA.finales_a_token.values()),
            {"NAME", "EQ", "GT", "SLASH_GT", "STRING", "WS", "EOF"},
        )

    def test_las_tablas_coinciden_con_el_generador(self) -> None:
        """Si alguien edita a mano config/*.json o el generador, deben seguir iguales."""
        spec = importlib.util.spec_from_file_location("build_afd_lexer_xsd", SCRIPT)
        generador = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(generador)
        for afd, (definicion, finales) in (
            (_AFD_CONTENIDO, generador._definicion_contenido()),
            (_AFD_ETIQUETA, generador._definicion_etiqueta()),
        ):
            esperado = generador.construir_afd(definicion, finales)
            self.assertEqual(afd.Q, esperado.Q)
            self.assertEqual(afd.F, esperado.F)
            self.assertEqual(afd.delta, esperado.delta)
            self.assertEqual(afd.finales_a_token, esperado.finales_a_token)


class TestTokenizacion(unittest.TestCase):
    def test_elemento_con_atributo(self) -> None:
        self.assertEqual(
            _tipos('<a x="1">hola</a>'),
            [("LT", "<"), ("NAME", "a"), ("NAME", "x"), ("EQ", "="), ("STRING", '"1"'),
             ("GT", ">"), ("TEXT", "hola"), ("LT_SLASH", "</"), ("NAME", "a"), ("GT", ">")],
        )

    def test_unicode_en_texto_y_nombres(self) -> None:
        tokens = _tipos('<ñandú año="José">Ñu 😀</ñandú>')
        self.assertIn(("NAME", "ñandú"), tokens)
        self.assertIn(("NAME", "año"), tokens)
        self.assertIn(("STRING", '"José"'), tokens)
        self.assertIn(("TEXT", "Ñu 😀"), tokens)

    def test_pi_comentario_y_cdata(self) -> None:
        tokens = _tipos('<?xml version="1.0"?><!-- c --><a><![CDATA[<x>]]></a>')
        self.assertEqual(tokens[0][0], "PI")
        self.assertIn(("TEXT", "<![CDATA[<x>]]>"), tokens)

    def test_error_lexico_con_posicion(self) -> None:
        resultado = analyze_lexical_phase_xsd("<a $>")
        self.assertFalse(resultado["valid"])
        error = resultado["errors"][0]
        self.assertEqual((error["lexema"], error["fila"], error["col"]), ("$", 1, 4))

    def test_streaming_coincide_con_lexer_completo(self) -> None:
        texto = '<?xml version="1.0"?>\n<ñ a="é">x &amp; y<!-- c --><b/></ñ>\n'
        base, _ = tokenizar_xml_con_recuperacion(texto + "\x04")
        esperado = [(t.tipo, t.lexema) for t in base if t.tipo not in ("WS", "COMMENT", "EOF")]
        raw = texto.encode("utf-8")
        for tamano in (1, 2, 3, 7, 64):
            with self.subTest(tamano=tamano):
                bloques = [raw[i:i + tamano] for i in range(0, len(raw), tamano)]
                tokens, errores = tokenize_xml_bytes_stream(bloques)
                self.assertEqual(errores, [])
                obtenido = [(t["token"], t["lexema"]) for t in tokens if t["token"] not in ("WS", "COMMENT", "EOF")]
                self.assertEqual(obtenido, esperado)


if __name__ == "__main__":
    unittest.main()
