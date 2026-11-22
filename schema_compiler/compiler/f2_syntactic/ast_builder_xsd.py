"""Fase 2 (XSD): conversión CST -> AST de un documento XML."""
from dataclasses import dataclass, field
from typing import Optional, Union

from compiler.f1_lexical.lexer_xsd import valor_atributo_xml, valor_texto_xml
from compiler.f2_syntactic.parser_ll1 import LL1SyntaxError, Nodo


@dataclass
class XmlAttr:
    nombre: str
    valor: str
    fila: int        # posición del nombre del atributo
    col: int
    valor_fila: int
    valor_col: int


@dataclass
class XmlText:
    valor: str
    fila: int
    col: int
    tipo: str = "text"


@dataclass
class XmlElement:
    nombre: str
    atributos: dict[str, XmlAttr]
    hijos: list[Union["XmlElement", XmlText]]
    fila: int
    col: int
    tipo: str = "element"


def _syntax_error(msg: str, td: dict) -> LL1SyntaxError:
    return LL1SyntaxError(msg, td["fila"], td["col"], expected=[], found=td["token"])


def _build_element(e: Nodo) -> XmlElement:
    # E -> LT NAME ATTRS TAIL
    lt_td = e.hijos[0].token_data
    name_td = e.hijos[1].token_data
    nombre = name_td["lexema"]

    atributos: dict[str, XmlAttr] = {}
    attrs_node = e.hijos[2]
    while attrs_node.hijos and attrs_node.hijos[0].simbolo != "ε":
        attr = attrs_node.hijos[0]          # ATTR -> NAME EQ STRING
        k_td = attr.hijos[0].token_data
        v_td = attr.hijos[2].token_data
        if k_td["lexema"] in atributos:
            raise _syntax_error(f"Atributo duplicado '{k_td['lexema']}' en <{nombre}>", k_td)
        atributos[k_td["lexema"]] = XmlAttr(
            k_td["lexema"], valor_atributo_xml(v_td["lexema"]),
            k_td["fila"], k_td["col"], v_td["fila"], v_td["col"],
        )
        attrs_node = attrs_node.hijos[1]

    elem = XmlElement(nombre, atributos, [], lt_td["fila"], lt_td["col"])
    tail = e.hijos[3]
    if tail.hijos[0].simbolo == "SLASH_GT":
        return elem

    # TAIL -> GT CONTENT LT_SLASH NAME GT
    close_td = tail.hijos[3].token_data
    if close_td["lexema"] != nombre:
        raise _syntax_error(
            f"La etiqueta de cierre </{close_td['lexema']}> no coincide con <{nombre}> "
            f"abierta en {lt_td['fila']}:{lt_td['col']}",
            close_td,
        )

    content = tail.hijos[1]
    while content.hijos and content.hijos[0].simbolo != "ε":
        first = content.hijos[0]
        if first.simbolo == "TEXT":
            td = first.token_data
            elem.hijos.append(XmlText(valor_texto_xml(td["lexema"]), td["fila"], td["col"]))
        elif first.simbolo == "PI":
            pass  # una instrucción de proceso no es contenido del elemento: no entra al AST
        else:
            elem.hijos.append(_build_element(first))
        content = content.hijos[1]
    return elem


def cst_to_ast_xsd(raiz: Nodo) -> XmlElement:
    """D -> PROLOG E EPILOG: devuelve el elemento raíz del documento (las PI no entran al AST)."""
    return _build_element(raiz.hijos[1])


def text_of(elem: XmlElement) -> str:
    return "".join(h.valor for h in elem.hijos if isinstance(h, XmlText))
