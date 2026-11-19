import re
from typing import Any, Optional

from compiler.f2_syntactic.ast_builder import AstNode, cst_to_ast
from compiler.f2_syntactic.parser_ll1 import parse_ll1, LL1SyntaxError


def _serialize_cst(node: Any, max_depth: int = 12, _depth: int = 0) -> dict[str, Any]:
    """Convierte un nodo del árbol de derivación (CST) a diccionario serializable."""
    if _depth >= max_depth:
        return {"simbolo": "...", "truncado": True}

    result: dict[str, Any] = {"simbolo": getattr(node, "simbolo", str(node))}

    token_data = getattr(node, "token_data", None)
    if isinstance(token_data, dict):
        result["token"] = token_data.get("token")
        result["lexema"] = token_data.get("lexema")
        result["fila"] = token_data.get("fila")
        result["col"] = token_data.get("col")

    hijos = getattr(node, "hijos", None) or []
    if hijos:
        result["hijos"] = [_serialize_cst(h, max_depth, _depth + 1) for h in hijos]

    return result


def _serialize_ast(node: AstNode, max_depth: int = 12, _depth: int = 0) -> dict[str, Any]:
    """Convierte un nodo del AST limpio a diccionario serializable."""
    if _depth >= max_depth:
        return {"tipo": "...", "truncado": True}

    base: dict[str, Any] = {
        "tipo": node.tipo,
        "fila": node.fila,
        "col": node.col,
    }
    if node.tipo in ("string", "number", "bool", "null"):
        base["valor"] = node.valor
    elif node.tipo == "array":
        base["elementos"] = [_serialize_ast(el, max_depth, _depth + 1) for el in node.valor]
    elif node.tipo == "object":
        base["propiedades"] = {
            k: _serialize_ast(val_ast, max_depth, _depth + 1)
            for k, (_, val_ast) in node.valor.items()
        }
    return base


def _extract_error_location(err: Exception) -> tuple[Optional[int], Optional[int]]:
    """Extrae (fila, col) desde atributos de la excepción o desde el mensaje 'fila:col'."""
    fila = getattr(err, "fila", None)
    col = getattr(err, "col", None)
    if fila is not None and col is not None:
        return fila, col

    match = re.search(r"(\d+):(\d+)", str(err))
    if match:
        return int(match.group(1)), int(match.group(2))
    return None, None

def analyze_syntactic_phase(parser_tokens: list[dict]) -> dict[str, Any]:
    """Ejecuta la Fase 2 (LL(1) + CST -> AST) y devuelve el reporte estructurado."""
    try:
        cst_root, trace = parse_ll1(parser_tokens)
        ast_root = cst_to_ast(cst_root)

        return {
            "valid": True,
            "error": None,
            "trace_steps": len(trace),
            "trace": trace[:100],
            "cst": _serialize_cst(cst_root),
            "ast": _serialize_ast(ast_root),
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
