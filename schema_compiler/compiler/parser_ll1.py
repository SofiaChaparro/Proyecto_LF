from functools import lru_cache
from typing import Optional

from compiler.ll1_table import build_parsing_table, compute_sets, read_glc

# Pega aquí exactamente la misma gramática BNF que usas en main.py para mantener compatibilidad con ast_builder.py
JSON_GRAMMAR = """
J -> V
V -> O | A | STRING | NUMBER | TRUE | FALSE | NULL
O -> LBRACE M RBRACE
M -> I | ε
I -> P I_opt
I_opt -> COMMA I | ε
P -> STRING COLON V
A -> LBRACKET E RBRACKET
E -> U | ε
U -> V U_opt
U_opt -> COMMA U | ε
"""
START_SYMBOL = "J"


class LL1SyntaxError(Exception):
    def __init__(self, message: str, fila: int, col: int, expected: list[str], found: str):
        super().__init__(f"[Error Sintáctico {fila}:{col}] {message}")
        self.fila = fila
        self.col = col
        self.expected = expected
        self.found = found


class Nodo:
    def __init__(self, simbolo: str, padre: Optional["Nodo"] = None, token_data: Optional[dict] = None):
        self.simbolo = simbolo
        self.padre = padre
        self.hijos: list["Nodo"] = []
        self.token_data = token_data

    def __repr__(self) -> str:
        if self.token_data:
            return f"Nodo({self.simbolo}: {self.token_data['lexema']})"
        return f"Nodo({self.simbolo})"


@lru_cache(maxsize=1)
def get_json_ll1_table() -> tuple[dict[str, dict[str, str]], set[str]]:
    """Construye y cachea la tabla LL(1) una sola vez en memoria."""
    grammar = read_glc(JSON_GRAMMAR)
    _, first, follow = compute_sets(grammar, START_SYMBOL)
    table, conflicts = build_parsing_table(grammar, first, follow)
    if conflicts:
        raise ValueError(f"La gramática JSON tiene conflictos LL(1): {conflicts}")
    return table, set(grammar.keys())


def parse_ll1(
    tokens: list[dict],
    tabla: Optional[dict] = None,
    start_symbol: str = START_SYMBOL,
    no_terminales: Optional[set[str]] = None,
) -> tuple[Nodo, list[dict]]:
    """
    Ejecuta el análisis sintáctico LL(1).
    Devuelve (raiz_cst, traza) o lanza LL1SyntaxError con fila y columna exactas.
    """
    if tabla is None or no_terminales is None:
        tabla, no_terminales = get_json_ll1_table()

    # Filtrar cualquier EOF previo y anexar '$' con coordenadas del final del archivo
    clean_tokens = [t for t in tokens if t.get("token") not in ("EOF", "$")]
    last_tok = clean_tokens[-1] if clean_tokens else {"fila": 1, "col": 1}
    entrada = clean_tokens + [
        {"token": "$", "lexema": "EOF", "fila": last_tok["fila"], "col": last_tok["col"]}
    ]

    pila = ["$", start_symbol]
    raiz = Nodo(start_symbol)
    pila_nodos: list[Optional[Nodo]] = [None, raiz]
    traza: list[dict] = []
    puntero = 0

    while pila:
        X = pila[-1]
        tok = entrada[puntero]
        a = tok["token"]

        pila_preview = " ".join(pila[-8:])
        entrada_preview = " ".join(t["token"] for t in entrada[puntero : puntero + 8])

        if X not in no_terminales:
            if X == a:
                traza.append({
                    "pila": pila_preview,
                    "entrada": entrada_preview,
                    "accion": f"Match {a} ({tok['lexema']})",
                })
                pila.pop()
                nodo_hoja = pila_nodos.pop()
                if nodo_hoja is not None:
                    nodo_hoja.token_data = tok
                puntero += 1
                if X == "$":
                    return raiz, traza
            else:
                msg = f"Se esperaba '{X}', pero se encontró '{a}' ({tok['lexema']!r})"
                raise LL1SyntaxError(msg, tok["fila"], tok["col"], expected=[X], found=a)
        else:
            regla = tabla.get(X, {}).get(a)
            if not regla:
                esperados = sorted(tabla.get(X, {}).keys())
                msg = f"Token inesperado '{a}' ({tok['lexema']!r}); se esperaba alguno de: {', '.join(esperados)}"
                raise LL1SyntaxError(msg, tok["fila"], tok["col"], expected=esperados, found=a)

            traza.append({
                "pila": pila_preview,
                "entrada": entrada_preview,
                "accion": f"Aplicar {regla}",
            })
            pila.pop()
            nodo_actual = pila_nodos.pop()
            rhs = regla.split("->", 1)[1].strip().split()

            if rhs == ["ε"]:
                nodo_actual.hijos.append(Nodo("ε", padre=nodo_actual))
            else:
                hijos = [Nodo(sim, padre=nodo_actual) for sim in rhs]
                nodo_actual.hijos = hijos
                for sim, hijo in zip(reversed(rhs), reversed(hijos)):
                    pila.append(sim)
                    pila_nodos.append(hijo)

    raise LL1SyntaxError("Fin de entrada inesperado", last_tok["fila"], last_tok["col"], expected=[], found="EOF")
