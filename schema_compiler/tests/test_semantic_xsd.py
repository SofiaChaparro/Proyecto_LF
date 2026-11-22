"""Pruebas de la fase 3 (XSD): enumeraciones canónicas, default/fixed y límite de hijos de <all>."""

from __future__ import annotations

import unittest

from compiler.f4_dpda import dpda_builder  # noqa: F401  (evita el import circular f3 <-> f4)
from api.services.compiler import compile_schema

HEAD = '<?xml version="1.0"?><xs:schema xmlns:xs="http://www.w3.org/2001/XMLSchema">'


def _schema(body: str) -> str:
    return HEAD + body + "</xs:schema>"


def _enum(base: str, values: list[str]) -> str:
    items = "".join(f'<xs:enumeration value="{v}"/>' for v in values)
    return _schema(
        f'<xs:element name="x"><xs:simpleType><xs:restriction base="xs:{base}">{items}'
        "</xs:restriction></xs:simpleType></xs:element>"
    )


def _all(n: int) -> str:
    kids = "".join(f'<xs:element name="e{i}" type="xs:int"/>' for i in range(n))
    return _schema(f'<xs:element name="r"><xs:complexType><xs:all>{kids}</xs:all></xs:complexType></xs:element>')


class TestSemanticoXsd(unittest.TestCase):
    def assertRechaza(self, text: str, fragmento: str) -> None:
        with self.assertRaises(Exception) as ctx:
            compile_schema(text, "xsd")
        self.assertIn(fragmento, str(ctx.exception))

    def assertCompila(self, text: str) -> None:
        compile_schema(text, "xsd")

    def test_enumeracion_numerica_canonica(self) -> None:
        self.assertRechaza(_enum("decimal", ["1", "1.0"]), "valores duplicados")
        self.assertRechaza(_enum("integer", ["1", "+1"]), "valores duplicados")
        self.assertRechaza(_enum("boolean", ["true", "1"]), "valores duplicados")
        self.assertRechaza(_enum("string", ["a", "a"]), "valores duplicados")
        self.assertCompila(_enum("decimal", ["1", "2"]))
        self.assertCompila(_enum("string", ["a", "A"]))

    def test_default_y_fixed_deben_cumplir_el_tipo(self) -> None:
        elem = lambda attrs, t="xs:integer": _schema(f'<xs:element name="x" type="{t}" {attrs}/>')  # noqa: E731
        self.assertCompila(elem('fixed="5"'))
        self.assertCompila(elem('default="7"'))
        self.assertRechaza(elem('fixed="abc"'), "'fixed' no es válido")
        self.assertRechaza(elem('default="1" fixed="1"'), "'default' y 'fixed' a la vez")
        restringido = (
            '<xs:simpleType name="p"><xs:restriction base="xs:integer"><xs:maxInclusive value="10"/>'
            '</xs:restriction></xs:simpleType><xs:element name="x" type="p" default="99"/>'
        )
        self.assertRechaza(_schema(restringido), "'default' no es válido")
        con_patron = (
            '<xs:simpleType name="p"><xs:restriction base="xs:string"><xs:pattern value="[A-Z]{3}"/>'
            '</xs:restriction></xs:simpleType><xs:element name="x" type="p" default="%s"/>'
        )
        self.assertCompila(_schema(con_patron % "ABC"))
        self.assertRechaza(_schema(con_patron % "abc"), "'default' no es válido")
        self.assertRechaza(
            _schema('<xs:element name="x" fixed="a"><xs:complexType><xs:sequence/></xs:complexType></xs:element>'),
            "solo se permite en elementos de tipo simple",
        )

    def test_default_y_fixed_en_atributos(self) -> None:
        attr = lambda extra: _schema(  # noqa: E731
            '<xs:element name="x"><xs:complexType>'
            f'<xs:attribute name="a" type="xs:int" {extra}/></xs:complexType></xs:element>'
        )
        self.assertCompila(attr('default="3"'))
        self.assertRechaza(attr('use="required" default="3"'), 'use="optional"')
        self.assertRechaza(attr('fixed="x"'), "'fixed' no es válido")

    def test_limite_de_64_hijos_en_all(self) -> None:
        self.assertCompila(_all(64))
        self.assertRechaza(_all(65), "Más de 64 elementos en <all>")


if __name__ == "__main__":
    unittest.main()
