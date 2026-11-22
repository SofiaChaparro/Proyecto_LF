"""Genera las tablas de los AFD del lexer XML (modo XSD), igual que ``config/json_lexer.json``.

El lexer XML necesita dos AFD de unión porque XML es sensible al contexto:

  * ``config/xsd_lexer_contenido.json``  fuera de una etiqueta:
        LT, LT_SLASH, TEXT (texto y CDATA), PI, COMMENT, WS, EOF
  * ``config/xsd_lexer_etiqueta.json``   dentro de ``<...>``:
        NAME, EQ, GT, SLASH_GT, STRING, WS, EOF

Cada archivo contiene la tupla formal del AFD (Q, Σ, δ, q0, F) y ``finales_a_token``
(qué token reconoce cada estado final), y se carga con ``compiler.f1_lexical.afd.AFD``.

Alfabeto Σ = los 99 símbolos ASCII del AFD de JSON (``\\x04``, ``\\t``, ``\\n``, ``\\r`` y los
95 imprimibles) más tres símbolos abstractos para los caracteres no ASCII, de modo que el
texto y los nombres puedan llevar tildes, eñes o cualquier otro carácter Unicode:

  * ``U_LETRA``  : cualquier carácter no ASCII con ``str.isalpha()``
  * ``U_DIGITO`` : cualquier carácter no ASCII con ``str.isalnum()`` y no letra
  * ``U_OTRO``   : cualquier otro carácter fuera de Σ (símbolos, emojis, controles)

Uso (desde ``schema_compiler``)::

    python scripts/build_afd_lexer_xsd.py
"""

from __future__ import annotations

import sys
from pathlib import Path
from typing import Callable

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

import json  # noqa: E402

from compiler.f1_lexical.afd import AFD  # noqa: E402

EOF_CHAR = "\x04"
XML_WS = " \t\r\n"
CONFIG_DIR = ROOT_DIR / "config"

SIGMA_ASCII = [EOF_CHAR, "\t", "\n", "\r"] + [chr(c) for c in range(32, 127)]
# Carácter representativo de cada clase Unicode (solo se usa para evaluar la tabla).
SIMBOLOS_UNICODE = {"U_LETRA": "é", "U_DIGITO": "٣", "U_OTRO": "€"}
SIGMA = SIGMA_ASCII + list(SIMBOLOS_UNICODE)

Matcher = Callable[[str], bool]


def _lit(ch: str) -> Matcher:
    return lambda c: c == ch


def _is_ws(c: str) -> bool:
    return c in XML_WS


def _is_name_start(c: str) -> bool:
    return c.isalpha() or c in "_:"


def _is_name_char(c: str) -> bool:
    return c.isalnum() or c in "_:.-"


def _definicion_contenido() -> tuple[dict[str, list[tuple[Matcher, str]]], dict[str, str]]:
    d: dict[str, list[tuple[Matcher, str]]] = {
        "q0": [
            (_lit(EOF_CHAR), "EOF"),
            (_lit("<"), "LT"),
            (_is_ws, "W"),
            (lambda c: c != "<" and c != EOF_CHAR, "T"),
        ],
        "W": [
            (_is_ws, "W"),
            (lambda c: c != "<" and c != EOF_CHAR, "T"),
        ],
        "T": [(lambda c: c != "<" and c != EOF_CHAR, "T")],
        # '<' seguido de '/', '?', '!'
        "LT": [(_lit("/"), "LTS"), (_lit("?"), "P1"), (_lit("!"), "B1")],
        # <? ... ?>
        "P1": [(_lit("?"), "P2"), (lambda c: c != EOF_CHAR, "P1")],
        "P2": [(_lit(">"), "PI"), (_lit("?"), "P2"), (lambda c: c != EOF_CHAR, "P1")],
        # <!-- ... -->  y  <![CDATA[ ... ]]>
        "B1": [(_lit("-"), "C0"), (_lit("["), "D1")],
        "C0": [(_lit("-"), "C")],
        "C": [(_lit("-"), "C1"), (lambda c: c != EOF_CHAR, "C")],
        "C1": [(_lit("-"), "C2"), (lambda c: c != EOF_CHAR, "C")],
        "C2": [(_lit(">"), "COMMENT"), (_lit("-"), "C2"), (lambda c: c != EOF_CHAR, "C")],
        "D1": [(_lit("C"), "D2")],
        "D2": [(_lit("D"), "D3")],
        "D3": [(_lit("A"), "D4")],
        "D4": [(_lit("T"), "D5")],
        "D5": [(_lit("A"), "D6")],
        "D6": [(_lit("["), "CD")],
        "CD": [(_lit("]"), "CD1"), (lambda c: c != EOF_CHAR, "CD")],
        "CD1": [(_lit("]"), "CD2"), (lambda c: c != EOF_CHAR, "CD")],
        "CD2": [(_lit(">"), "CDATA"), (_lit("]"), "CD2"), (lambda c: c != EOF_CHAR, "CD")],
    }
    finales = {
        "EOF": "EOF", "LT": "LT", "LTS": "LT_SLASH", "W": "WS", "T": "TEXT",
        "PI": "PI", "COMMENT": "COMMENT", "CDATA": "TEXT",
    }
    return d, finales


def _definicion_etiqueta() -> tuple[dict[str, list[tuple[Matcher, str]]], dict[str, str]]:
    d: dict[str, list[tuple[Matcher, str]]] = {
        "q0": [
            (_lit(EOF_CHAR), "EOF"),
            (_is_ws, "W"),
            (_is_name_start, "N"),
            (_lit("="), "EQ"),
            (_lit(">"), "GT"),
            (_lit("/"), "SL"),
            (_lit('"'), "SD1"),
            (_lit("'"), "SS1"),
        ],
        "W": [(_is_ws, "W")],
        "N": [(_is_name_char, "N")],
        "SL": [(_lit(">"), "SLGT")],
        "SD1": [(_lit('"'), "SD2"), (lambda c: c not in ("<", EOF_CHAR, "\n", "\r"), "SD1")],
        "SS1": [(_lit("'"), "SS2"), (lambda c: c not in ("<", EOF_CHAR, "\n", "\r"), "SS1")],
    }
    finales = {
        "EOF": "EOF", "W": "WS", "N": "NAME", "EQ": "EQ", "GT": "GT",
        "SLGT": "SLASH_GT", "SD2": "STRING", "SS2": "STRING",
    }
    return d, finales


def construir_afd(
    definicion: dict[str, list[tuple[Matcher, str]]], finales: dict[str, str]
) -> AFD:
    """Expande los predicados de carácter a una tabla δ explícita (estado, símbolo) -> estado."""
    estados = set(definicion) | set(finales)
    for transiciones in definicion.values():
        estados.update(destino for _, destino in transiciones)

    delta: dict[tuple[str, str], str] = {}
    for estado in sorted(definicion):
        for simbolo in SIGMA:
            caracter = SIMBOLOS_UNICODE.get(simbolo, simbolo)
            for matcher, destino in definicion[estado]:
                if matcher(caracter):
                    delta[(estado, simbolo)] = destino
                    break

    return AFD(
        Q=estados,
        sigma=SIGMA,
        delta=delta,
        q0="q0",
        F=set(finales),
        finales_a_token=finales,
    )


def _guardar(afd: AFD, path: Path, descripcion: str) -> None:
    data = afd.to_dict()
    data["descripcion"] = descripcion
    data["clases_unicode"] = {
        "U_LETRA": "carácter no ASCII con str.isalpha()",
        "U_DIGITO": "carácter no ASCII con str.isalnum() que no es letra",
        "U_OTRO": "cualquier otro carácter fuera de Σ",
    }
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")


def main() -> int:
    CONFIG_DIR.mkdir(exist_ok=True)
    trabajos = (
        ("xsd_lexer_contenido.json", _definicion_contenido(),
         "AFD de unión del lexer XML fuera de las etiquetas (modo contenido)."),
        ("xsd_lexer_etiqueta.json", _definicion_etiqueta(),
         "AFD de unión del lexer XML dentro de <...> (modo etiqueta)."),
    )
    for nombre, (definicion, finales), descripcion in trabajos:
        afd = construir_afd(definicion, finales)
        destino = CONFIG_DIR / nombre
        _guardar(afd, destino, descripcion)
        print(
            f"{nombre}: |Q|={len(afd.Q)} |F|={len(afd.F)} |Σ|={len(afd.sigma)} "
            f"|δ|={len(afd.delta)} tokens={sorted(set(finales.values()))}"
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
