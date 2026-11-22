"""Fase 2 (XSD): reporte estructurado (LL(1) + CST -> AST) con la misma forma que el de JSON."""
from typing import Any

from compiler.f2_syntactic.ast_builder_xsd import XmlElement, XmlText, cst_to_ast_xsd
from compiler.f2_syntactic.parser_ll1 import LL1SyntaxError
from compiler.f2_syntactic.parser_ll1_xsd import parse_ll1_xsd
from compiler.f2_syntactic.syntatic_report import _serialize_cst


def _serialize_ast_xsd(node: Any, max_depth: int = 12, _depth: int = 0) -> dict[str, Any]:
    """Serializa el AST XML con sus propios tipos de nodo, sin disfrazarlo de JSON.

    * ``element``   : ``nombre``, ``atributos`` (lista de ``attribute``) y ``hijos`` en el
                      orden real del documento (elementos y texto mezclados).
    * ``attribute`` : ``nombre`` y ``valor`` (con su posición).
    * ``text``      : ``valor``.
    """
    if _depth >= max_depth:
        return {"tipo": "...", "truncado": True}

    if isinstance(node, XmlText):
        return {"tipo": "text", "fila": node.fila, "col": node.col, "valor": node.valor}

    atributos = [
        {
            "tipo": "attribute",
            "nombre": nombre,
            "valor": attr.valor,
            "fila": attr.fila,
            "col": attr.col,
        }
        for nombre, attr in node.atributos.items()
    ]
    return {
        "tipo": "element",
        "nombre": node.nombre,
        "fila": node.fila,
        "col": node.col,
        "atributos": atributos,
        "hijos": [_serialize_ast_xsd(h, max_depth, _depth + 1) for h in node.hijos],
    }


def analyze_syntactic_phase_xsd(parser_tokens: list[dict]) -> dict[str, Any]:
    """Ejecuta la Fase 2 (XSD) y devuelve el reporte estructurado."""
    try:
        cst_root, trace = parse_ll1_xsd(parser_tokens)
        ast_root: XmlElement = cst_to_ast_xsd(cst_root)
        return {
            "valid": True,
            "error": None,
            "trace_steps": len(trace),
            "trace": trace[:100],
            "cst": _serialize_cst(cst_root),
            "ast": _serialize_ast_xsd(ast_root),
            "_ast_root": ast_root,
        }
    except LL1SyntaxError as exc:
        return {
            "valid": False,
            "error": {
                "message": str(exc),
                "fila": exc.fila,
                "col": exc.col,
                "expected": exc.expected,
                "found": exc.found,
            },
            "trace_steps": 0,
            "trace": [],
            "cst": None,
            "ast": None,
            "_ast_root": None,
        }
