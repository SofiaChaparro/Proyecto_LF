from dataclasses import dataclass
from typing import Any
from compiler.f2_syntactic.parser_ll1 import Nodo

@dataclass
class AstNode:
    tipo: str       # 'object', 'array', 'string', 'number', 'bool', 'null'
    valor: Any      # dict para object, list para array, primitivo para el resto
    fila: int
    col: int

class CstError(ValueError):
    """Error al convertir el CST a AST: nodo/token inesperado."""
    pass

def cst_to_ast(nodo: Nodo) -> AstNode:
    if nodo.simbolo == 'J':
        return cst_to_ast(nodo.hijos[0])

    if nodo.simbolo == 'V':
        hijo = nodo.hijos[0]
        if hijo.simbolo in ('O', 'A'):
            return cst_to_ast(hijo)
        td = hijo.token_data
        lex = td['lexema']
        if hijo.simbolo == 'STRING':
            val = lex[1:-1]  # Quitar comillas externas (en Fase 3 decodificar escapes)
            return AstNode('string', val, td['fila'], td['col'])
        elif hijo.simbolo == 'NUMBER':
            val = float(lex) if ('.' in lex or 'e' in lex.lower()) else int(lex)
            return AstNode('number', val, td['fila'], td['col'])
        elif hijo.simbolo in ('TRUE', 'FALSE'):
            return AstNode('bool', hijo.simbolo == 'TRUE', td['fila'], td['col'])
        elif hijo.simbolo == 'NULL':
            return AstNode('null', None, td['fila'], td['col'])
        raise CstError(
                    f"Token inesperado dentro de V: {hijo.simbolo!r} "
                    f"(fila={td['fila']}, col={td['col']})"
                )

    if nodo.simbolo == 'O':
        # O -> LBRACE M RBRACE
        lbrace_td = nodo.hijos[0].token_data
        m_node = nodo.hijos[1]
        props = {}
        if m_node.hijos[0].simbolo != 'ε':
            curr_i = m_node.hijos[0]  # I -> P I_opt
            while True:
                p_node = curr_i.hijos[0]  # P -> STRING COLON V
                key_td = p_node.hijos[0].token_data
                key_str = key_td['lexema'][1:-1]
                val_ast = cst_to_ast(p_node.hijos[2])
                props[key_str] = (key_td, val_ast)  # Guardamos fila/col de la clave y su AST

                i_opt = curr_i.hijos[1]
                if i_opt.hijos[0].simbolo == 'ε':
                    break
                curr_i = i_opt.hijos[1]  # Siguiente I
        return AstNode('object', props, lbrace_td['fila'], lbrace_td['col'])

    if nodo.simbolo == 'A':
        # A -> LBRACKET E RBRACKET
        lbrack_td = nodo.hijos[0].token_data
        e_node = nodo.hijos[1]
        items = []
        if e_node.hijos[0].simbolo != 'ε':
            curr_u = e_node.hijos[0]  # U -> V U_opt
            while True:
                items.append(cst_to_ast(curr_u.hijos[0]))
                u_opt = curr_u.hijos[1]
                if u_opt.hijos[0].simbolo == 'ε':
                    break
                curr_u = u_opt.hijos[1]
        return AstNode('array', items, lbrack_td['fila'], lbrack_td['col'])
    raise CstError(f"Símbolo no manejado en CST: {nodo.simbolo!r}")
