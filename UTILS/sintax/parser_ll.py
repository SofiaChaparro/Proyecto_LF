import re

GRAMMAR_JSON = """
A -> a
U -> a o b | T i
T -> a           |     b
Z -> a                b
L -> ε | a
J -> V
O -> LBRACE M RBRACE
I_opt -> COMMA I | ε
"""

def read_glc(input_glc: str) -> dict[str, list]:
    pattern = re.compile(r'^\s*([a-zA-Z_]\w*)\s*->\s*([^\s|]+(?:\s+[^\s|]+)*)(?:\s*\|\s*[^\s|]+(?:\s+[^\s|]+)*)*\s*$')

    glc = {}
    rules = input_glc.strip().split('\n')

    for i, rule in enumerate(rules, 1):
        rule = rule.strip()
        if not rule: # Ignorar líneas vacías
            continue

        # Validar la regla antes de procesarla
        if not pattern.match(rule):
            raise ValueError(f"Error sintáctico en la línea {i}: '{rule}' no es una regla BNF válida.")

        # Si es válida, la procesamos
        glc.update(read_rule(rule))

    return glc

def read_rule(rule: str) -> dict[str, list]:
    # split('->', 1) asegura que solo divida en la primera flecha que encuentre
    lhs, rhs = rule.split('->', 1)
    key = lhs.strip()

    # Separar las alternativas por el pipe
    alternatives = rhs.split('|')

    movs_list = []
    for alt in alternatives:
        # .split() sin argumentos maneja múltiples espacios, tabulaciones, etc.
        symbols = alt.split()

        # Si la alternativa estaba vacía (ej. "E -> | a" que ya atrapó la regex, pero por si acaso)
        if not symbols:
            movs_list.append(['ε'])
        else:
            movs_list.append(symbols)

    return {key: movs_list}
# %%
def detect_left_recursion(grammar: dict) -> list:
    """
    Detecta recursividad por la izquierda (directa e indirecta).
    Devuelve una lista de tuplas (NoTerminal, Explicacion) con los problemas encontrados.
    """
    problems = []
    non_terminals = set(grammar.keys())

    # 1. Detectar recursividad directa (A -> A ...)
    for nt, rules in grammar.items():
        for rule in rules:
            if rule and rule[0] == nt:
                problems.append((nt, f"Recursividad directa: {nt} -> {' '.join(rule)}"))

    # 2. Detectar recursividad indirecta (A -> B ..., B -> A ...)
    # Creamos un grafo donde A -> B si B es el primer símbolo de alguna regla de A
    graph = {nt: set() for nt in non_terminals}
    for nt, rules in grammar.items():
        for rule in rules:
            if rule and rule[0] in non_terminals:
                graph[nt].add(rule[0])

    # Función auxiliar DFS para buscar ciclos (si un nodo puede volver a sí mismo)
    def has_cycle(start_node, current_node, visited):
        if current_node in visited:
            return False
        visited.add(current_node)

        for neighbor in graph[current_node]:
            if neighbor == start_node:
                return True
            if has_cycle(start_node, neighbor, visited):
                return True
        return False

    for nt in non_terminals:
        # Evitar duplicar el reporte si ya es recursividad directa
        if any(p[0] == nt for p in problems):
            continue
        if has_cycle(nt, nt, set()):
            problems.append((nt, f"Recursividad indirecta detectada en el No Terminal: {nt}"))

    return problems


def detect_left_factoring(grammar: dict) -> list:
    """
    Detecta si es necesaria la factorización por la izquierda.
    Devuelve una lista de tuplas (NoTerminal, PrefijoComun, Regla1, Regla2).
    """
    problems = []

    for nt, rules in grammar.items():
        # Comparar cada par de reglas del mismo No Terminal
        for i in range(len(rules)):
            for j in range(i + 1, len(rules)):
                rule1 = rules[i]
                rule2 = rules[j]

                # Encontrar el prefijo común más largo
                prefix = []
                min_len = min(len(rule1), len(rule2))
                for k in range(min_len):
                    if rule1[k] == rule2[k]:
                        prefix.append(rule1[k])
                    else:
                        break

                # Si hay al menos 1 símbolo en común, necesita factorización
                if len(prefix) > 0:
                    problems.append((
                        nt,
                        ' '.join(prefix),
                        ' '.join(rule1),
                        ' '.join(rule2)
                    ))

    return problems

def compute_sets(grammar: dict, start_symbol: str):
    """
    Calcula los conjuntos Nullable, FIRST y FOLLOW para una gramática.
    """
    non_terminals = set(grammar.keys())

    def is_non_terminal(symbol):
        return symbol in non_terminals

    # ==========================================
    # 1. CÁLCULO DE NULLABLE
    # ==========================================
    nullable = {nt: False for nt in non_terminals}
    changed = True

    while changed:
        changed = False
        for nt, rules in grammar.items():
            if nullable[nt]: continue # Ya es True, no hace falta revisar
            for rule in rules:
                # Una regla es Nullable si es explícitamente ε o si todos sus símbolos son Nullable
                if rule == ['ε'] or (rule and all(is_non_terminal(s) and nullable[s] for s in rule)):
                    nullable[nt] = True
                    changed = True
                    break

    # ==========================================
    # 2. CÁLCULO DE FIRST
    # ==========================================
    first = {nt: set() for nt in non_terminals}
    changed = True

    while changed:
        changed = False
        for nt, rules in grammar.items():
            for rule in rules:
                if rule == ['ε']:
                    if 'ε' not in first[nt]:
                        first[nt].add('ε')
                        changed = True
                    continue

                # Analizar la secuencia de símbolos en la regla
                all_nullable = True
                for symbol in rule:
                    if not is_non_terminal(symbol):
                        # Es un terminal
                        if symbol not in first[nt]:
                            first[nt].add(symbol)
                            changed = True
                        all_nullable = False
                        break # Detenerse, ya encontramos el primer terminal
                    else:
                        # Es un No Terminal
                        new_elements = first[symbol] - {'ε'}
                        if not new_elements.issubset(first[nt]):
                            first[nt].update(new_elements)
                            changed = True

                        if 'ε' not in first[symbol]:
                            all_nullable = False
                            break # Detenerse, este No Terminal no puede ser vacío

                # Si toda la regla puede ser vacía, añadir ε a FIRST(nt)
                if all_nullable:
                    if 'ε' not in first[nt]:
                        first[nt].add('ε')
                        changed = True

    # ==========================================
    # 3. CÁLCULO DE FOLLOW
    # ==========================================
    follow = {nt: set() for nt in non_terminals}
    follow[start_symbol].add('$') # El símbolo inicial siempre tiene fin de archivo
    changed = True

    while changed:
        changed = False
        for nt, rules in grammar.items():
            for rule in rules:
                if rule == ['ε']: continue

                for i, symbol in enumerate(rule):
                    if is_non_terminal(symbol):
                        # Calcular el FIRST del resto de la regla (β en A -> α B β)
                        rest = rule[i+1:]
                        first_rest = set()
                        rest_is_nullable = True

                        if not rest:
                            rest_is_nullable = True
                        else:
                            for s in rest:
                                if not is_non_terminal(s):
                                    first_rest.add(s)
                                    rest_is_nullable = False
                                    break
                                else:
                                    first_rest.update(first[s] - {'ε'})
                                    if 'ε' not in first[s]:
                                        rest_is_nullable = False
                                        break
                            if rest_is_nullable:
                                first_rest.add('ε')

                        # Añadir FIRST(β) - {ε} a FOLLOW(symbol)
                        to_add = first_rest - {'ε'}
                        if not to_add.issubset(follow[symbol]):
                            follow[symbol].update(to_add)
                            changed = True

                        # Si β es Nullable (o no existe), añadir FOLLOW(nt) a FOLLOW(symbol)
                        if rest_is_nullable:
                            if not follow[nt].issubset(follow[symbol]):
                                follow[symbol].update(follow[nt])
                                changed = True

    return nullable, first, follow


def generate_markdown_table(grammar: dict, nullable: dict, first: dict, follow: dict) -> str:
    """
    Genera una tabla en formato Markdown con los resultados.
    """
    def fmt_set(s):
        if not s: return '∅'
        # Ordenar para que sea determinista. Poner 'ε' y '$' al final.
        sorted_s = sorted(list(s), key=lambda x: (x == 'ε', x == '$', x))
        return '{' + ', '.join(sorted_s) + '}'

    markdown = "| No Terminal | Nullable | FIRST | FOLLOW |\n"
    markdown += "| :--- | :---: | :--- | :--- |\n"

    for nt in sorted(grammar.keys()):
        is_nullable = "Sí" if nullable[nt] else "No"
        first_str = fmt_set(first[nt])
        follow_str = fmt_set(follow[nt])
        markdown += f"| **{nt}** | {is_nullable} | {first_str} | {follow_str} |\n"

    return markdown

def get_first_of_sequence(sequence: list, first: dict, non_terminals: set) -> set:
    """
    Calcula el conjunto FIRST para una secuencia de símbolos (lado derecho de una regla).
    """
    first_seq = set()

    if not sequence:
        return {'ε'}

    for symbol in sequence:
        if symbol not in non_terminals:
            # Es un terminal, lo agregamos y terminamos
            first_seq.add(symbol)
            break
        else:
            # Es un No Terminal, agregamos su FIRST (sin epsilon)
            first_seq.update(first[symbol] - {'ε'})

            # Si el No Terminal NO es Nullable, no podemos seguir mirando a la derecha
            if 'ε' not in first[symbol]:
                break
    else:
        # Si terminamos el bucle sin hacer 'break', significa que todos eran Nullable
        first_seq.add('ε')

    return first_seq


def build_parsing_table(grammar: dict, first: dict, follow: dict) -> tuple:
    """
    Construye la tabla de análisis sintáctico LL(1).
    Retorna una tupla: (tabla, lista_de_conflictos).
    """
    non_terminals = set(grammar.keys())

    # 1. Identificar todos los terminales (columnas de la tabla)
    terminals = set()
    for nt in non_terminals:
        terminals.update(first[nt] - {'ε'})
        terminals.update(follow[nt] - {'ε'})

    # Asegurarnos de que el fin de archivo '$' sea una columna
    terminals.add('$')

    # 2. Inicializar la tabla vacía: { "NoTerminal": { "Terminal": "Regla" } }
    table = {nt: {} for nt in non_terminals}
    conflicts = []

    # 3. Llenar la tabla
    for nt, rules in grammar.items():
        for rule in rules:
            # Obtener FIRST de la regla (lado derecho)
            first_rule = get_first_of_sequence(rule, first, non_terminals)

            # Caso A -> α, para cada 'a' en FIRST(α)
            for terminal in first_rule - {'ε'}:
                rule_str = f"{nt} -> {' '.join(rule)}"

                if terminal in table[nt]:
                    # ¡Conflicto! Ya había una regla en esta celda
                    existing_rule = table[nt][terminal]
                    if existing_rule != rule_str:
                        conflicts.append((nt, terminal, existing_rule, rule_str))
                else:
                    table[nt][terminal] = rule_str

            # Si α es Nullable (ε en FIRST), para cada 'b' en FOLLOW(nt)
            if 'ε' in first_rule:
                for terminal in follow[nt]:
                    rule_str = f"{nt} -> {' '.join(rule)}"

                    if terminal in table[nt]:
                        # ¡Conflicto!
                        existing_rule = table[nt][terminal]
                        if existing_rule != rule_str:
                            conflicts.append((nt, terminal, existing_rule, rule_str))
                    else:
                        table[nt][terminal] = rule_str

    return table, conflicts


def generate_table_markdown(grammar: dict, table: dict) -> str:
    """
    Genera la tabla LL(1) en formato Markdown.
    """
    non_terminals = sorted(grammar.keys())

    # Recolectar todas las columnas (terminales) presentes en la tabla
    columns = set()
    for nt in non_terminals:
        columns.update(table[nt].keys())
    columns = sorted(list(columns))

    # Encabezado
    md = "| No Terminal | " + " | ".join(columns) + " |\n"
    md += "| :--- | " + " | ".join([":---:" for _ in columns]) + " |\n"

    # Filas
    for nt in non_terminals:
        row = [f"**{nt}**"]
        for col in columns:
            rule = table[nt].get(col, "")
            # Acortar la regla para que quepa mejor en la tabla
            row.append(rule if rule else "-")
        md += "| " + " | ".join(row) + " |\n"

    return md

class Nodo:
    def __init__(self, simbolo, padre=None, token_data=None):
        self.simbolo = simbolo
        self.padre = padre
        self.hijos = []
        self.token_data = token_data  # {"token": ..., "lexema": ..., "fila": ..., "col": ...}

    def __repr__(self):
        if self.token_data:
            return f"Nodo({self.simbolo}: {self.token_data['lexema']})"
        return f"Nodo({self.simbolo})"

def parse_ll1(tokens: list[dict], tabla: dict, start_symbol: str, no_terminales: set):
    pila = ['$', start_symbol]
    # Añadimos el marcador EOF manteniendo el formato de diccionario
    entrada = tokens + [{'token': '$', 'lexema': '$', 'fila': -1, 'col': -1}]
    puntero = 0
    traza = []

    raiz = Nodo(start_symbol)
    pila_nodos = [None, raiz]
    exito = False

    while len(pila) > 0:
        X = pila[-1]
        token_actual = entrada[puntero]
        a = token_actual['token']  # Tipo de token para consultar la tabla LL(1)

        pila_str = " ".join(pila)
        entrada_str = " ".join(t['token'] for t in entrada[puntero:])

        if X not in no_terminales:
            if X == a:
                accion = f"Match {a} ({token_actual['lexema']})"
                traza.append((pila_str, entrada_str, accion))
                pila.pop()
                nodo_hoja = pila_nodos.pop()
                if nodo_hoja is not None:
                    nodo_hoja.token_data = token_actual  # Adjuntamos lexema, fila y col al árbol
                puntero += 1

                if X == '$':
                    exito = True
                    break
            else:
                accion = f"Error línea {token_actual['fila']}: se esperaba {X}, se encontró {a}"
                traza.append((pila_str, entrada_str, accion))
                break

        # CASO 2: Expansión de No Terminales
        else:
            regla = tabla.get(X, {}).get(a)

            if regla:
                accion = f"Aplicar {regla}"
                traza.append((pila_str, entrada_str, accion))

                pila.pop()
                nodo_actual = pila_nodos.pop()

                # Extraer el lado derecho de la regla (ej. "X -> Y Z" -> ["Y", "Z"])
                rhs = regla.split('->')[1].strip().split()

                if rhs == ['ε']:
                    # Si es epsilon, creamos un nodo hijo con 'ε'
                    hijo = Nodo('ε', padre=nodo_actual)
                    nodo_actual.hijos.append(hijo)
                else:
                    # Apilar en orden INVERSO
                    for simbolo in reversed(rhs):
                        pila.append(simbolo)
                        # Creamos el nodo hijo y lo empujamos a la pila de nodos
                        hijo = Nodo(simbolo, padre=nodo_actual)
                        nodo_actual.hijos.insert(0, hijo) # Insertar al inicio para mantener orden
                        pila_nodos.append(hijo)
            else:
                accion = f"Error: no hay regla para {X} con {a}"
                traza.append((pila_str, entrada_str, accion))
                break

    return exito, traza, raiz


def generate_trace_markdown(traza: list) -> str:
    """
    Genera la tabla de la traza en formato Markdown.
    """
    md = "| Stack | Input | Rule / Action |\n"
    md += "| :--- | :--- | :--- |\n"

    for pila, entrada, accion in traza:
        md += f"| `{pila}` | `{entrada}` | `{accion}` |\n"

    return md
