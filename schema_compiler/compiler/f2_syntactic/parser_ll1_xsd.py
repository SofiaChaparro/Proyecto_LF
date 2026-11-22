"""Fase 2 (XSD): gramática LL(1) de XML y análisis predictivo (reutiliza el motor parse_ll1)."""
from functools import lru_cache

from compiler.f2_syntactic.ll1_table import build_parsing_table, compute_sets, read_glc
from compiler.f2_syntactic.parser_ll1 import LL1SyntaxError, Nodo, parse_ll1

# Una instrucción de proceso (<?...?>, incluida la declaración <?xml ...?>) puede aparecer
# cualquier número de veces antes de la raíz (PROLOG), después de ella (EPILOG) y dentro del
# contenido de un elemento. Los comentarios los descarta el lexer y nunca llegan al parser.
XSD_GRAMMAR = """
D -> PROLOG E EPILOG
PROLOG -> PI PROLOG | ε
EPILOG -> PI EPILOG | ε
E -> LT NAME ATTRS TAIL
ATTRS -> ATTR ATTRS | ε
ATTR -> NAME EQ STRING
TAIL -> SLASH_GT | GT CONTENT LT_SLASH NAME GT
CONTENT -> TEXT CONTENT | E CONTENT | PI CONTENT | ε
"""
START_SYMBOL_XSD = "D"


@lru_cache(maxsize=1)
def get_xsd_ll1_table() -> tuple[dict[str, dict[str, str]], set[str]]:
    """Construye y cachea la tabla LL(1) de XML una sola vez en memoria."""
    grammar = read_glc(XSD_GRAMMAR)
    _, first, follow = compute_sets(grammar, START_SYMBOL_XSD)
    table, conflicts = build_parsing_table(grammar, first, follow)
    if conflicts:
        raise ValueError(f"La gramática XML tiene conflictos LL(1): {conflicts}")
    return table, set(grammar.keys())


def parse_ll1_xsd(tokens: list[dict]) -> tuple[Nodo, list[dict]]:
    tabla, no_terminales = get_xsd_ll1_table()
    return parse_ll1(tokens, tabla=tabla, start_symbol=START_SYMBOL_XSD, no_terminales=no_terminales)


__all__ = ["XSD_GRAMMAR", "START_SYMBOL_XSD", "get_xsd_ll1_table", "parse_ll1_xsd", "LL1SyntaxError", "Nodo"]
