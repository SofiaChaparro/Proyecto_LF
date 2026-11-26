"""Carga en MongoDB los esquemas y casos de prueba de XSD (``tests/data/xsd``)."""

from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

DATA = ROOT_DIR / "tests" / "data" / "xsd"

SCHEMAS = {
    "libro": ("xsd-libro", "XSD — Libro (choice, atributos, pattern, maxOccurs)", ["xsd", "choice", "pattern", "occurs"]),
    "pedido": ("xsd-pedido", "XSD — Pedido (all, choice, enumeration, ref)", ["xsd", "all", "choice", "ref", "enumeration"]),
    "persona": ("xsd-persona", "XSD — Persona (tipos nombrados, recursión, rangos)", ["xsd", "recursion", "rangos", "pattern"]),
    "producto": ("xsd-producto", "XSD — Producto (simple: sequence, decimal, atributo)", ["xsd", "simple", "decimal"]),
    "saludo": ("xsd-saludo", "XSD — Saludo (simple: string con maxLength)", ["xsd", "simple", "maxLength"]),
    "edad": ("xsd-edad", "XSD — Edad (simple: integer con rango)", ["xsd", "simple", "rangos"]),
    "color": ("xsd-color", "XSD — Color (simple: enumeration)", ["xsd", "simple", "enumeration"]),
    "punto": ("xsd-punto", "XSD — Punto (simple: sequence de enteros)", ["xsd", "simple", "sequence"]),
    "usuario": ("xsd-usuario", "XSD — Usuario (simple: pattern y atributo boolean)", ["xsd", "simple", "pattern", "boolean"]),
}


_XML_PARTS = re.compile(r"<!--.*?-->|<!\[CDATA\[.*?\]\]>|<\?.*?\?>|<[^>]*>|[^<]+", re.S)


def pretty_xml(xml: str, step: str = "  ") -> str:
 
    parts = [p for p in _XML_PARTS.findall(xml) if p.strip() or not p.startswith(("\n", " ", "\t", "\r"))]
    lines: list[str] = []
    depth = 0
    i = 0
    while i < len(parts):
        tok = parts[i]
        ind = step * depth
        is_tag = tok.startswith("<") and not tok.startswith(("<!--", "<![CDATA[", "<?"))
        if not is_tag:
            lines.append(ind + tok if tok.startswith("<") else ind + tok.strip("\r\n"))
        elif tok.startswith("</"):
            depth = max(0, depth - 1)
            lines.append(step * depth + tok)
        elif tok.endswith("/>"):
            lines.append(ind + tok)
        else:
            nxt = parts[i + 1] if i + 1 < len(parts) else ""
            nxt2 = parts[i + 2] if i + 2 < len(parts) else ""
            if nxt.startswith("</"):
                lines.append(ind + tok + nxt)
                i += 1
            elif nxt and not nxt.startswith("<") and nxt2.startswith("</"):
                lines.append(ind + tok + nxt + nxt2)
                i += 2
            else:
                lines.append(ind + tok)
                depth += 1
        i += 1
    return "\n".join(lines)


def _cases(path: Path) -> list[tuple[str, str]]:
    out = []
    for block in path.read_text(encoding="utf-8").split("\n=====\n"):
        name, _, body = block.partition("\n")
        out.append((name.strip(), pretty_xml(body)))
    return out


# Esquemas de apoyo para las categorías D-F: no tienen archivo *_casos.txt.
EXTRA_SCHEMAS = {
    "bombeo": ("xsd-bombeo", "XSD — Bombeo u·v^k·x·y^k·z", ["xsd", "bombeo", "rendimiento"],
               "Esquema para pruebas de bombeo y casos extremos de tamaño."),
    "fuera_dpda": ("xsd-fuera-dpda", "XSD — Constructos fuera del DPDA (xs:any)", ["xsd", "unsupported", "any"],
                   "xs:any no forma parte del subconjunto XSD del DPDA; se reporta unsupported."),
}


def _pump_xml(k: int) -> str:
    v = "".join(f"<v>{i}</v>" for i in range(k))
    y = "".join(f"<y>{i}</y>" for i in range(k))
    return f"<bombeo><u>inicio</u>{v}<x>medio</x>{y}<z>fin</z></bombeo>"


def _extra_cases(TestCaseIn) -> list:
    """Casos XSD de las categorías D (soporte declarado), E (bombeo) y F (extremos)."""

    def case(slug, schema_slug, name, category, kind, payload, valid, *, stage="dpda", k=1, tags=(), notes=""):
        return TestCaseIn(
            slug=slug, schema_slug=schema_slug, name=name, category=category, format="xsd",
            backend="c", kind=kind, expected_valid=valid, expected_stage=stage,
            payload_text=payload, k=k, tags=["xsd", *tags], notes=notes,
        )

    return [
        # D: fuera del DPDA / soporte declarado
        case("d-fuera-any", "xsd-fuera-dpda", "Fuera del DPDA — xs:any", "D", "unsupported",
             "<raiz><cualquiera>x</cualquiera></raiz>", True, stage="unsupported", tags=["any"],
             notes="xs:any no está en el subconjunto XSD; se espera unsupported."),
        case("d-soportado-choice", "xsd-libro", "Soportado — choice con issn", "D", "valid",
             '<libro codigo="L9" estado="prestado"><titulo>T</titulo><paginas>5</paginas>'
             "<autor>A</autor><issn>2049-3630</issn></libro>", True, tags=["choice", "soportado"]),
        # E: bombeo
        *(
            case(f"e-pump-k-{k}", "xsd-bombeo", f"Bombeo u-v^{k}-x-y^{k}-z", "E", "pump",
                 _pump_xml(k), True, k=k, tags=["pump", "rendimiento"])
            for k in (4, 64)
        ),
        # F: extremos
        case("f-lista-grande", "xsd-bombeo", "Extremo — 5000 elementos repetidos", "F", "extreme",
             _pump_xml(5000), True, tags=["size", "unbounded"]),
        case("f-cadena-larga", "xsd-saludo", "Extremo — cadena larga inválida por maxLength", "F", "extreme",
             f"<saludo>{'x' * 20000}</saludo>", False, tags=["string", "maxLength"]),
    ]


def build_documents():
    from api.repositories.case_repo import TestCaseIn
    from api.repositories.test_suite_repo import PayloadDocumentIn, SchemaDocumentIn

    schemas, cases, payloads = [], [], []
    for key, (slug, title, tags, description) in EXTRA_SCHEMAS.items():
        schemas.append(
            SchemaDocumentIn(
                slug=slug, name=title, format="xsd", tags=tags, description=description,
                schema_text=(DATA / f"{key}.xsd").read_text(encoding="utf-8"),
            )
        )
    cases.extend(_extra_cases(TestCaseIn))
    for key, (slug, title, tags) in SCHEMAS.items():
        schemas.append(
            SchemaDocumentIn(
                slug=slug, name=title, format="xsd", tags=tags,
                description=f"Esquema XSD de ejemplo '{key}' con casos válidos, inválidos y malformados.",
                schema_text=(DATA / f"{key}.xsd").read_text(encoding="utf-8"),
            )
        )
        for index, (name, body) in enumerate(_cases(DATA / f"{key}_casos.txt"), start=1):
            valid = name.upper().startswith("VALIDO")
            lexical = "lexico" in name.lower()
            cases.append(
                TestCaseIn(
                    slug=f"{key}-{index:02d}", schema_slug=slug,
                    name=name.capitalize(),
                    category="A" if valid else ("C" if lexical else "B"),
                    format="xsd", backend="c",
                    kind="valid" if valid else ("malformed" if lexical else "invalid"),
                    expected_valid=valid,
                    expected_stage="lexer" if lexical else "dpda",
                    payload_text=body,
                    tags=["xsd", key],
                    notes="Caso de ejemplo de XSD (tests/data/xsd).",
                )
            )
            payloads.append(
                PayloadDocumentIn(
                    slug=f"{key}-{index:02d}", schema_slug=slug,
                    name=name.capitalize(),
                    kind="valid" if valid else "invalid",
                    expected_valid=valid,
                    expected_stage="lexer" if lexical else "dpda",
                    payload_text=body,
                    notes="Payload de referencia de XSD (tests/data/xsd).",
                )
            )
    return schemas, cases, payloads


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--apply", action="store_true", help="escribe en MongoDB (por defecto solo muestra el plan)")
    args = parser.parse_args()

    schemas, cases, payloads = build_documents()
    print(f"Esquemas XSD: {len(schemas)} | casos: {len(cases)} | payloads: {len(payloads)}")
    for s in schemas:
        n = sum(1 for c in cases if c.schema_slug == s.slug)
        print(f"  {s.slug:14} {n:2} casos | {s.name}")
    if not args.apply:
        print("\n(No se escribió nada. Usa --apply para cargarlos en MongoDB.)")
        return 0

    from api.repositories.case_repo import ensure_case_indexes, upsert_case
    from api.repositories.test_suite_repo import ensure_test_suite_indexes, upsert_payload, upsert_schema

    ensure_test_suite_indexes()
    ensure_case_indexes()
    for s in schemas:
        upsert_schema(s)
    for c in cases:
        upsert_case(c)
    for pl in payloads:
        upsert_payload(pl)
    print(f"\nCargados {len(schemas)} esquemas, {len(cases)} casos y {len(payloads)} payloads.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
