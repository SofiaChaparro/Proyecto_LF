from compiler.f1_lexical.lexer import tokenizar_con_recuperacion
from compiler.f2_syntactic.parser_ll1 import read_glc, compute_sets, build_parsing_table, parse_ll1
from compiler.f2_syntactic.ast_builder import cst_to_ast
from compiler.f3_semantic.semantic import SymbolTable, compile_schema_ast, detect_unproductive_cycles, SemanticError
from compiler.f4_dpda.dpda_builder import DPDABuilder, verify_determinism, minimize_dpda, simulate_dpda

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

# Inicializamos la tabla LL(1) una sola vez
grammar = read_glc(JSON_GRAMMAR)
_, first, follow = compute_sets(grammar, "J")
ll1_table, conflicts = build_parsing_table(grammar, first, follow)
assert len(conflicts) == 0, f"Conflictos LL(1): {conflicts}"
no_terminales = set(grammar.keys())


def compilar_esquema(schema_text: str):
    # Fase 1: Léxico (filtramos espacios y EOF si tu lexer lo emite)
    raw_tokens = tokenize_json(schema_text)
    tokens = [
        {**t, "token": t["token"].upper()}
        for t in raw_tokens
        if t["token"].upper() not in ("WS", "EOF")
    ]

    # Fase 2: Sintáctico LL(1) -> CST -> AST
    exito, traza, cst_raiz = parse_ll1(tokens, ll1_table, "J", no_terminales)
    if not exito:
        ultimo_paso = traza[-1][2]
        raise SyntaxError(f"Error sintáctico en esquema: {ultimo_paso}")

    ast_raiz = cst_to_ast(cst_raiz)

    # Fase 3: Semántico -> Tabla de símbolos -> Resolución -> Ciclos
    symtab = SymbolTable()
    ir_raiz = compile_schema_ast(ast_raiz, "#", symtab)
    symtab.resolve_all_refs()
    detect_unproductive_cycles(ir_raiz)

    return ir_raiz, symtab


# ==============================================================================
# CASO 1: Esquema válido completo (Tiers A, B, C, $defs/$ref y recursión válida)
# ==============================================================================
SCHEMA_VALIDO = """
{
  "$defs": {
    "Categoria": {
      "type": "object",
      "required": ["nombre"],
      "properties": {
        "nombre": { "type": "string", "minLength": 3 },
        "subcategorias": {
          "type": "array",
          "items": { "$ref": "#/$defs/Categoria" }
        }
      }
    }
  },
  "type": "object",
  "required": ["id", "precio", "categoria"],
  "properties": {
    "id": { "type": "string", "pattern": "^PRD-[0-9]{4}$" },
    "precio": { "type": "number", "minimum": 0.01 },
    "etiquetas": { "type": "array", "uniqueItems": true, "minItems": 1 },
    "categoria": { "$ref": "#/$defs/Categoria" }
  }
}
"""

# ==============================================================================
# CASO 2: Error de meta-esquema ('required' recibe string en vez de array)
# ==============================================================================
SCHEMA_ERROR_META = """
{
  "type": "object",
  "required": "id",
  "properties": {
    "id": { "type": "integer" }
  }
}
"""

# ==============================================================================
# CASO 3: Referencia rota ($ref inexistente)
# ==============================================================================
SCHEMA_ERROR_REF = """
{
  "type": "object",
  "properties": {
    "usuario": { "$ref": "#/$defs/UsuarioFantasma" }
  }
}
"""

# ==============================================================================
# CASO 4: Ciclo no productivo (A -> B -> A sin consumir tokens)
# ==============================================================================
SCHEMA_ERROR_CICLO = """
{
  "$defs": {
    "NodoA": { "$ref": "#/$defs/NodoB" },
    "NodoB": { "allOf": [ { "$ref": "#/$defs/NodoA" } ] }
  },
  "$ref": "#/$defs/NodoA"
}
"""

SCHEMA_AVANZADO = r"""
{
  "type": "object",
  "required": ["version", "rol", "codigo", "contacto"],
  "properties": {
    "version": { "const": "2.0" },
    "rol": { "enum": ["ADMIN", "EDITOR", "LECTOR"] },
    "codigo": { "type": "string", "pattern": "^PRD-[0-9]{4}$" },
    "contacto": {
      "anyOf": [
        { "type": "object", "required": ["email"], "properties": { "email": { "type": "string", "pattern": "^[a-z]+@[a-z]+\\.[a-z]{2,}$" } } },
        { "type": "object", "required": ["telefono"], "properties": { "telefono": { "type": "string", "pattern": "^[0-9]{10}$" } } }
      ]
    }
  }
}
"""

PAYLOAD_AVANZADO_OK = """
{
  "version": "2.0",
  "rol": "ADMIN",
  "codigo": "PRD-2026",
  "contacto": { "telefono": "3001234567" }
}
"""

PAYLOAD_AVANZADO_FAIL = """
{
  "version": "1.0",
  "rol": "INVITADO",
  "codigo": "PRD-2026",
  "contacto": { "email": "correo-sin-arroba" }
}
"""

if __name__ == "__main__":
    print("--- PRUEBA 1: Esquema válido ---")
    ir, symtab = compilar_esquema(SCHEMA_VALIDO)
    ir_avanzado, symtab_avanzado = compilar_esquema(SCHEMA_AVANZADO)
    print("Compilación exitosa. Punteros indexados:", list(symtab.schemas_by_pointer.keys()))
    print("Tier B (máscara required raíz):", bin(ir.tier_b.required_target_mask))
    print("Tier C (pattern en id):", ir.tier_a.properties["id"].tier_c.pattern)

    for nombre, caso in [
        ("PRUEBA 2 (Meta-esquema)", SCHEMA_ERROR_META),
        ("PRUEBA 3 ($ref roto)", SCHEMA_ERROR_REF),
        ("PRUEBA 4 (Ciclo infinito)", SCHEMA_ERROR_CICLO),
    ]:
        print(f"\n--- {nombre} ---")
        try:
            compilar_esquema(caso)
            print("FALLO: Debió lanzar SemanticError")
        except SemanticError as e:
            print("Capturado correctamente ->", e)

    # Al final de if __name__ == "__main__":
    print("\n--- FASE 4: Construcción del DPDA Ponderado ---")
    builder = DPDABuilder()
    dpda_raw = builder.build(ir_avanzado)
    print("Antes de minimizar:", dpda_raw.summary())

    errores_det = verify_determinism(dpda_raw)
    assert not errores_det, f"Errores de determinismo: {errores_det}"
    print("Verificación de determinismo δ: OK")

    dpda_min = minimize_dpda(dpda_raw)
    print("Después de minimizar:", dpda_min.summary())

    PAYLOAD_OK = """
    {
      "id": "PRD-2026",
      "precio": 49.99,
      "etiquetas": ["electronica", "oferta"],
      "categoria": {
        "nombre": "Tecnologia",
        "subcategorias": [
          { "nombre": "Computadores", "subcategorias": [] }
        ]
      }
    }
    """

    PAYLOAD_INVALIDO = """
    {
      "id": "MAL-12",
      "precio": 0.0,
      "categoria": {
        "subcategorias": []
      }
    }
    """

    for nombre, payload in [("Payload Válido", PAYLOAD_AVANZADO_OK), ("Payload Inválido", PAYLOAD_AVANZADO_FAIL)]:
        toks = [
            {**t, "token": t["token"].upper()}
            for t in tokenize_json(payload)
            if t["token"].upper() not in ("WS", "EOF")
        ]
        aceptado, peso, msg = simulate_dpda(dpda_min, toks)
        print(f"{nombre}: aceptado={aceptado}, peso_tropical={peso} -> {msg}")
