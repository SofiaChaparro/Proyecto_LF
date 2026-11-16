# UNICODE
- \u1234 
`
{
  "$schema": "http://json-schema.org/draft-07/schema#",
  "type": "object",
  "properties": {
    "name": { "type": "string" },
    "age": { "type": "integer", "minimum": 0 },
    "email": { "type": "string" },
    "\u12345asd": {"type":"string"},
    "asd": {"type":"string"}
  },
  "required": ["name", "email","\u12345asd"]
}
{
  "name": "John Doe",
  "age": 30,
  "email": "john@example.com",
  "ሴ5asd":"dadfa"
}
`

schema_compiler/
├── main.py                  # Punto de entrada y batería de pruebas
├── grammar/
│   └── json_ll1.bnf         # Tu GLC LL(1) de JSON (y luego xml_ll1.bnf)
└── compiler/
    ├── __init__.py
    ├── lexer.py             # Fase 1: Tu tokenizador JSON/XML
    ├── parser_ll1.py        # Fase 2: read_glc, compute_sets, build_parsing_table, parse_ll1
    ├── ast_builder.py       # Fase 2: Nodo, AstNode y cst_to_ast()
    └── semantic.py          # Fase 3: SchemaIR, SymbolTable, compile_schema_ast, ciclos
