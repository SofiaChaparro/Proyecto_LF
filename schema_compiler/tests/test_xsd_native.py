"""Pruebas del modo XSD en las fases 4-6: C, Rust, Python (lotes y streaming) deben coincidir.

El simulador de referencia es ``evaluate_payload_with_xsd`` (Python, fase 4). Para cada payload se
compara (aceptado, peso tropical, etapa) entre los cuatro validadores: es la misma comprobación
diferencial con la que se desarrolló el backend nativo de XSD.
"""

from __future__ import annotations

import os
import random
import shutil
import unittest
from pathlib import Path
from xml.sax.saxutils import escape, quoteattr

from compiler.f4_dpda import dpda_builder  # noqa: F401  (evita el import circular f3 <-> f4)
from api.services.compiler import (
    compile_schema,
    generate_for_schema,
    validate_native,
    validate_python_batch,
    validate_stream,
)
from compiler.f4_dpda.automaton_report_xsd import evaluate_payload_with_xsd
from compiler.f5_emitter.rust_abi_runner import rustc_version

DATA = Path(__file__).resolve().parent / "data" / "xsd"
C_AVAILABLE = shutil.which(os.environ.get("CC", "gcc")) is not None
RUST_AVAILABLE = rustc_version() != "no instalado"
HEAD = '<?xml version="1.0"?><xs:schema xmlns:xs="http://www.w3.org/2001/XMLSchema">'


def _cases(path: Path) -> list[tuple[str, str]]:
    out = []
    for block in path.read_text(encoding="utf-8").split("\n=====\n"):
        name, _, body = block.partition("\n")
        out.append((name.strip(), body))
    return out


def _mutate(rng: random.Random, text: str) -> str:
    for _ in range(rng.randint(1, 3)):
        if not text:
            break
        i = rng.randrange(len(text))
        k = rng.random()
        if k < 0.25:
            text = text[:i] + text[i + 1:]
        elif k < 0.5:
            text = text[:i] + rng.choice(list("<>/=\"'& abxyz019-.:é€")) + text[i:]
        elif k < 0.7:
            j = rng.randrange(len(text))
            text = text[:i] + text[j:]
        elif k < 0.85:
            j = rng.randrange(len(text))
            i, j = min(i, j), max(i, j)
            text = text[:j] + text[i:j] + text[j:]
        else:
            text = text[:i] + rng.choice(["&amp;", "&nbsp;", "&#65;", "<?pi?>", "<![CDATA[x]]>", "999999", "-1", "true"]) + text[i:]
    return text


def _key(result: dict) -> tuple:
    return (result["accepted"], result["tropical_weight"], result["stage"])


def _simple_type(name: str, base: str, facets: dict) -> str:
    parts = []
    for key, value in facets.items():
        if key in ("enumeration", "pattern"):
            parts += [f"<xs:{key} value={quoteattr(v)}/>" for v in value]
        else:
            parts.append(f'<xs:{key} value="{value}"/>')
    return f'<xs:simpleType name="T_{name}"><xs:restriction base="xs:{base}">{"".join(parts)}</xs:restriction></xs:simpleType>'


# (nombre, tipo base, facetas, valores a probar)
SIMPLE_TYPES = [
    ("byte", "byte", {}, ["127", "128", "-128", "-129", "+5", "abc", ""]),
    ("unsignedLong", "unsignedLong", {}, ["18446744073709551615", "18446744073709551616", "-1"]),
    ("decimal_dig", "decimal", {"totalDigits": 5, "fractionDigits": 2}, ["123.45", "1234.5", "12.345", "0.5", ".5", "5.", "1e2"]),
    ("decimal_rango", "decimal", {"minInclusive": "0.5", "maxExclusive": "10"}, ["0.5", "10", "9.999", "0.49", "-0", " 3.5 "]),
    ("double", "double", {}, ["1e5", "INF", "-INF", "NaN", "abc", "+INF", ".5"]),
    ("date", "date", {}, ["2024-02-29", "2023-02-29", "2024-13-01", "0000-01-01", "2024-01-01Z", "2024-1-1"]),
    ("time", "time", {}, ["12:30:45", "24:00:00", "25:00:00", "12:30:45.5Z", "1:30:45"]),
    ("dateTime", "dateTime", {}, ["2024-02-29T12:30:45", "2024-02-30T12:30:45", "2024-01-01T25:00:00", "2024-01-01 12:00:00"]),
    ("boolean", "boolean", {}, ["true", "1", "TRUE", "yes", " false "]),
    ("NCName", "NCName", {}, ["abc", "1abc", "a:b", "_x", "ñandú", "a b"]),
    ("language", "language", {}, ["en", "en-US", "toolonglanguage", "en-", "es-419"]),
    ("token_len", "token", {"minLength": 3, "maxLength": 6}, ["  a   b  ", "abcd", "ab", "日本語"]),
    ("enum_dec", "decimal", {"enumeration": ["1", "2.50", "3"]}, ["1.0", "2.5", "3.00", "4", "1e0"]),
    ("pattern", "string", {"pattern": ["[A-Z]{2}-[0-9]{3}"]}, ["AB-123", "ab-123", "AB-1234", ""]),
    ("longitud", "string", {"length": 3}, ["abc", "ab", "é€x", "日本語", "😀😀"]),
]


def _types_schema() -> tuple[str, list[str]]:
    body = "".join(
        _simple_type(n, b, f)
        + f'<xs:element name="r_{n}"><xs:complexType><xs:sequence><xs:element name="v" type="T_{n}"/></xs:sequence>'
        f'<xs:attribute name="a" type="T_{n}"/></xs:complexType></xs:element>'
        for n, b, f, _ in SIMPLE_TYPES
    )
    docs: list[str] = []
    for name, _, _, values in SIMPLE_TYPES:
        for val in values:
            docs += [
                f"<r_{name} a={quoteattr(val)}><v>{escape(val)}</v></r_{name}>",
                f"<r_{name}><v>{escape(val)}</v></r_{name}>",
                f"<r_{name} a={quoteattr(val)}><v/></r_{name}>",
            ]
    return HEAD + body + "</xs:schema>", docs


@unittest.skipUnless(C_AVAILABLE and RUST_AVAILABLE, "se necesitan gcc y rustc")
class TestXsdNativo(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.schemas = {}
        for name in ("libro", "pedido", "persona"):
            text = (DATA / f"{name}.xsd").read_text(encoding="utf-8")
            cls.schemas[name] = (compile_schema(text, "xsd"), _cases(DATA / f"{name}_casos.txt"))
        types_text, cls.type_docs = _types_schema()
        cls.types = compile_schema(types_text, "xsd")

    def _assert_all_agree(self, compiled, payload: str) -> None:
        reference = _key(evaluate_payload_with_xsd(compiled.dpda, payload))
        got = {
            "c": _key(validate_native(compiled, payload, backend="c")),
            "rust": _key(validate_native(compiled, payload, backend="rust")),
            "python_stream": _key(validate_stream(compiled, payload, chunk_size=3).to_dict()),
            "python_batch": _key(validate_python_batch(compiled, payload)),
        }
        for backend, key in got.items():
            self.assertEqual(key, reference, f"{backend} difiere de la referencia en {payload[:120]!r}")

    @unittest.skipUnless(C_AVAILABLE, "gcc no disponible")
    def test_c_streaming_no_depende_del_tamano_de_bloque(self) -> None:
        """El runtime C consume por bloques: el veredicto es el mismo con bloques de 1 byte o de una vez."""
        rng = random.Random(21)
        for name, (compiled, cases) in self.schemas.items():
            payloads = [body for _, body in cases] + [_mutate(rng, rng.choice(cases)[1]) for _ in range(40)]
            payloads += [cases[0][1].replace("Don", "Dóñ€😀"), cases[0][1] + "é"]
            for payload in payloads:
                whole = _key(validate_native(compiled, payload, backend="c", chunk_size=1 << 20))
                for chunk in (1, 3, 7):
                    with self.subTest(esquema=name, chunk=chunk, payload=payload[:40]):
                        self.assertEqual(_key(validate_native(compiled, payload, backend="c", chunk_size=chunk)), whole)
        # UTF-8 inválido y truncado, partidos en bloques de 1 byte
        compiled, cases = self.schemas["libro"]
        good = cases[0][1].encode("utf-8")
        for raw in (good.replace(b"Don", b"D\xff\xfen"), good + b"\xe2\x82"):
            for chunk in (1, 5):
                result = validate_native(compiled, raw, backend="c", chunk_size=chunk)
                self.assertEqual((result["accepted"], result["stage"]), (False, "lexical"))

    def test_casos_de_ejemplo_coinciden_con_lo_esperado(self) -> None:
        for name, (compiled, cases) in self.schemas.items():
            for title, payload in cases:
                with self.subTest(esquema=name, caso=title):
                    expected = title.upper().startswith("VALIDO")
                    for backend in ("c", "rust", "python"):
                        self.assertEqual(validate_native(compiled, payload, backend=backend)["accepted"], expected, backend)

    def test_payloads_mutados_coinciden_en_los_cuatro_validadores(self) -> None:
        rng = random.Random(7)
        for name, (compiled, cases) in self.schemas.items():
            base = [body for _, body in cases]
            for _ in range(150):
                payload = _mutate(rng, rng.choice(base))
                with self.subTest(esquema=name):
                    self._assert_all_agree(compiled, payload)

    def test_tipos_simples_y_facetas_coinciden(self) -> None:
        for payload in self.type_docs:
            with self.subTest(payload=payload[:80]):
                self._assert_all_agree(self.types, payload)

    def test_generador_produce_validos_aceptados_e_invalidos_rechazados(self) -> None:
        for name, (compiled, _) in self.schemas.items():
            valid = generate_for_schema(compiled, count=40, seed=5, mode="valid")
            invalid = generate_for_schema(compiled, count=40, seed=6, mode="invalid")
            for item in valid:
                with self.subTest(esquema=name, tipo="valido"):
                    self.assertTrue(validate_native(compiled, item.payload_text, backend="c")["accepted"])
            for item in invalid:
                with self.subTest(esquema=name, tipo="invalido"):
                    self.assertFalse(validate_native(compiled, item.payload_text, backend="c")["accepted"])

    def test_fuente_c_no_usa_memoria_dinamica(self) -> None:
        source = self.schemas["libro"][0].c_source()
        for forbidden in ("malloc(", "calloc(", "realloc(", "free("):
            self.assertNotIn(forbidden, source)

    def test_instrucciones_de_proceso_y_entidades(self) -> None:
        compiled = self.schemas["libro"][0]
        base = _cases(DATA / "libro_casos.txt")[0][1]
        ok_cases = [f'<?xml version="1.0"?><?pi a?>{base}', base + "<?fin?>", base.replace("<titulo>", "<?x?><titulo>")]
        for payload in ok_cases:
            with self.subTest(payload=payload[:50]):
                self._assert_all_agree(compiled, payload)
                self.assertTrue(validate_native(compiled, payload, backend="c")["accepted"])
        for payload in (base.replace("Don Quijote", "Don&nbsp;Quijote"), base.replace("Don Quijote", "Tom & Jerry")):
            with self.subTest(payload=payload[:50]):
                result = validate_native(compiled, payload, backend="c")
                self.assertFalse(result["accepted"])
                self.assertEqual(result["stage"], "lexical")


if __name__ == "__main__":
    unittest.main()
