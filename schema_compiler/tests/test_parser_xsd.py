"""Pruebas de la fase 2 (XSD): gramática LL(1) de XML, instrucciones de proceso y entidades."""

from __future__ import annotations

import unittest
from pathlib import Path

from compiler.f1_lexical.lexer_xsd import analyze_lexical_phase_xsd
from compiler.f2_syntactic.ll1_table import build_parsing_table, compute_sets, read_glc
from compiler.f2_syntactic.parser_ll1_xsd import XSD_GRAMMAR
from compiler.f2_syntactic.syntatic_report_xsd import analyze_syntactic_phase_xsd

BNF = Path(__file__).resolve().parent.parent / "grammar" / "xml_ll1.bnf"


def _fase_1_y_2(xml: str) -> tuple[bool, str, dict | None]:
    """(válido, etapa donde falló o 'ok', AST)."""
    lex = analyze_lexical_phase_xsd(xml)
    if not lex["valid"]:
        return False, "léxico: " + lex["errors"][0]["mensaje"], None
    sin = analyze_syntactic_phase_xsd(lex["_parser_tokens"])
    if not sin["valid"]:
        return False, "sintáctico: " + sin["error"]["message"], None
    return True, "ok", sin["ast"]


class TestGramatica(unittest.TestCase):
    def test_gramatica_ll1_sin_conflictos(self) -> None:
        gramatica = read_glc(XSD_GRAMMAR)
        _, first, follow = compute_sets(gramatica, "D")
        _, conflictos = build_parsing_table(gramatica, first, follow)
        self.assertEqual(conflictos, [])

    def test_archivo_bnf_coincide_con_la_gramatica_del_parser(self) -> None:
        self.assertEqual(
            read_glc(BNF.read_text(encoding="utf-8")),
            read_glc(XSD_GRAMMAR),
        )


class TestInstruccionesDeProceso(unittest.TestCase):
    def test_validos(self) -> None:
        casos = [
            '<?xml version="1.0"?><a/>',
            '<?xml version="1.0"?><?xml-stylesheet href="a.xsl"?><a/>',
            "<?a?><?b?><?c?><a/>",
            "<a/><?fin?>",
            "<a/><?x?><?y?>",
            "<a><?x?><b/><?y?>texto</a>",
            "<!-- a --><a/><!-- b -->",
        ]
        for xml in casos:
            with self.subTest(xml=xml):
                self.assertEqual(_fase_1_y_2(xml)[:2], (True, "ok"))

    def test_invalidos(self) -> None:
        for xml in ('<?xml version="1.0"?>', "hola<a/>", "<a/><b/>", "<a></b>", '<a x="1" x="2"/>'):
            with self.subTest(xml=xml):
                self.assertFalse(_fase_1_y_2(xml)[0])

    def test_las_pi_no_entran_al_ast(self) -> None:
        _, _, ast = _fase_1_y_2("<?x?><a><?y?><b/>t</a><?z?>")
        self.assertEqual([(h["tipo"], h.get("nombre") or h.get("valor")) for h in ast["hijos"]],
                         [("element", "b"), ("text", "t")])


class TestEntidades(unittest.TestCase):
    def test_referencias_validas(self) -> None:
        for xml in (
            '<a x="&lt;&amp;&gt;&quot;&apos;">&#65;&#x42;&#x1F600;</a>',
            "<a><![CDATA[Tom & Jerry &nbsp;]]></a>",
        ):
            with self.subTest(xml=xml):
                self.assertEqual(_fase_1_y_2(xml)[:2], (True, "ok"))

    def test_referencias_invalidas_son_error_lexico_con_posicion(self) -> None:
        casos = {
            "<a>hola&nbsp;mundo</a>": ("&nbsp;", 1, 8),
            '<a x="&copy;"/>': ("&copy;", 1, 7),
            "<a>Tom & Jerry</a>": ("&", 1, 8),
            "<a>&amp</a>": ("&", 1, 4),
            "<a>&#99999999999;</a>": ("&#99999999999;", 1, 4),
            "<a>&#0;</a>": ("&#0;", 1, 4),
            "<a>&#xD800;</a>": ("&#xD800;", 1, 4),
        }
        for xml, (lexema, fila, col) in casos.items():
            with self.subTest(xml=xml):
                lex = analyze_lexical_phase_xsd(xml)
                self.assertFalse(lex["valid"])
                error = lex["errors"][0]
                self.assertEqual((error["lexema"], error["fila"], error["col"]), (lexema, fila, col))


if __name__ == "__main__":
    unittest.main()
