# Fase 2 — Análisis sintáctico

Código: `schema_compiler/compiler/f2_syntactic/`
Archivos: `ll1_table.py`, `parser_ll1.py`, `ast_builder.py`, `syntatic_report.py` (JSON) · `parser_ll1_xsd.py`, `ast_builder_xsd.py`, `syntatic_report_xsd.py` (XSD)
Material de apoyo: `schema_compiler/grammar/` (`json_ll1.bnf`, `xml_ll1.bnf`), `UTILS/sintax/GLC.txt` (derivación de la gramática, de BNF a LL(1)).

El metalenguaje de un esquema es JSON (modo `json`) o XML (modo `xsd`). El parser descendente predictivo LL(1) es el mismo para ambos: solo cambian la gramática y su tabla. El AST existe solo en tiempo de compilación; el payload no pasa por esta fase.

## 1. Gramática libre de contexto

### JSON

Terminales (11): `LBRACE RBRACE LBRACKET RBRACKET COLON COMMA STRING NUMBER TRUE FALSE NULL`.
No terminales: `J V O M I I_opt P A E U U_opt`. Símbolo inicial: `J`.

```text
J     -> V
V     -> O | A | STRING | NUMBER | TRUE | FALSE | NULL
O     -> LBRACE M RBRACE
M     -> I | ε
I     -> P I_opt
I_opt -> COMMA I | ε
P     -> STRING COLON V
A     -> LBRACKET E RBRACKET
E     -> U | ε
U     -> V U_opt
U_opt -> COMMA U | ε
```

La forma original (`I -> P | P COMMA I`) no es LL(1), porque dos producciones empiezan con el mismo terminal. `I_opt` y `U_opt` aplican factorización por la izquierda. `UTILS/sintax/GLC.txt` guarda la gramática en sus tres formas (BNF con alternativas, BNF extendido y LL(1)).

### XML bien formado (modo XSD)

Terminales (9): `PI LT LT_SLASH GT SLASH_GT EQ NAME STRING TEXT`.
No terminales: `D PROLOG EPILOG E ATTRS ATTR TAIL CONTENT`. Símbolo inicial: `D`. La gramática está también en `grammar/xml_ll1.bnf`, y `tests/test_parser_xsd.py` comprueba que ese archivo coincide con la del parser.

```text
D       -> PROLOG E EPILOG
PROLOG  -> PI PROLOG | ε
EPILOG  -> PI EPILOG | ε
E       -> LT NAME ATTRS TAIL
ATTRS   -> ATTR ATTRS | ε
ATTR    -> NAME EQ STRING
TAIL    -> SLASH_GT | GT CONTENT LT_SLASH NAME GT
CONTENT -> TEXT CONTENT | E CONTENT | PI CONTENT | ε
```

Una instrucción de proceso (`<?xml ...?>`, `<?xml-stylesheet ...?>`, etc.) puede aparecer cualquier número de veces antes de la raíz (`PROLOG`), después de ella (`EPILOG`) y dentro del contenido de un elemento. Los comentarios los descarta el lexer y nunca llegan al parser.

La gramática es libre de contexto, así que no puede verificar que la etiqueta de cierre coincida con la de apertura. Esa comprobación la hace el constructor del AST (sección 5).

## 2. Conjuntos y tabla LL(1)

`ll1_table.py` calcula los anulables, `FIRST` y `FOLLOW` por punto fijo y construye la tabla. Si dos reglas caen en la misma celda, lanza `ValueError` con los conflictos. **Ninguna de las dos gramáticas tiene conflictos.**

### JSON

Anulables: `M`, `I_opt`, `E`, `U_opt`.

| Símbolo | FIRST | FOLLOW |
|---|---|---|
| `J` | `LBRACE LBRACKET STRING NUMBER TRUE FALSE NULL` | `$` |
| `V` | los 7 tokens que inician un valor | `$ COMMA RBRACE RBRACKET` |
| `U` | los 7 tokens que inician un valor | `RBRACKET` |
| `O`, `A` | `LBRACE` / `LBRACKET` | `$ COMMA RBRACE RBRACKET` |
| `M`, `I` | `STRING` (y `ε` en `M`) | `RBRACE` |
| `I_opt` | `COMMA`, `ε` | `RBRACE` |
| `P` | `STRING` | `COMMA RBRACE` |
| `E` | los 7 tokens de valor y `ε` | `RBRACKET` |
| `U_opt` | `COMMA`, `ε` | `RBRACKET` |

Tabla de análisis `M[X, a]` (las celdas vacías son error sintáctico):

| | LBRACE | RBRACE | LBRACKET | RBRACKET | COLON | COMMA | STRING | NUMBER | TRUE | FALSE | NULL | `$` |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| **J** | J→V | | J→V | | | | J→V | J→V | J→V | J→V | J→V | |
| **V** | V→O | | V→A | | | | V→STRING | V→NUMBER | V→TRUE | V→FALSE | V→NULL | |
| **O** | O→LBRACE M RBRACE | | | | | | | | | | | |
| **M** | | M→ε | | | | | M→I | | | | | |
| **I** | | | | | | | I→P I_opt | | | | | |
| **I_opt** | | I_opt→ε | | | | I_opt→COMMA I | | | | | | |
| **P** | | | | | | | P→STRING COLON V | | | | | |
| **A** | | | A→LBRACKET E RBRACKET | | | | | | | | | |
| **E** | E→U | | E→U | E→ε | | | E→U | E→U | E→U | E→U | E→U | |
| **U** | U→V U_opt | | U→V U_opt | | | | U→V U_opt | U→V U_opt | U→V U_opt | U→V U_opt | U→V U_opt | |
| **U_opt** | | | | U_opt→ε | | U_opt→COMMA U | | | | | | |

### XML

Anulables: `PROLOG`, `EPILOG`, `ATTRS`, `CONTENT`.

| Símbolo | FIRST | FOLLOW |
|---|---|---|
| `D` | `LT PI` | `$` |
| `PROLOG` | `PI ε` | `LT` |
| `EPILOG` | `PI ε` | `$` |
| `E` | `LT` | `$ LT LT_SLASH PI TEXT` |
| `ATTRS` | `NAME ε` | `GT SLASH_GT` |
| `ATTR` | `NAME` | `GT NAME SLASH_GT` |
| `TAIL` | `GT SLASH_GT` | `$ LT LT_SLASH PI TEXT` |
| `CONTENT` | `LT PI TEXT ε` | `LT_SLASH` |

| | PI | LT | LT_SLASH | GT | SLASH_GT | NAME | TEXT | `$` |
|---|---|---|---|---|---|---|---|---|
| **D** | D→PROLOG E EPILOG | D→PROLOG E EPILOG | | | | | | |
| **PROLOG** | PROLOG→PI PROLOG | PROLOG→ε | | | | | | |
| **EPILOG** | EPILOG→PI EPILOG | | | | | | | EPILOG→ε |
| **E** | | E→LT NAME ATTRS TAIL | | | | | | |
| **ATTRS** | | | | ATTRS→ε | ATTRS→ε | ATTRS→ATTR ATTRS | | |
| **ATTR** | | | | | | ATTR→NAME EQ STRING | | |
| **TAIL** | | | | TAIL→GT CONTENT LT_SLASH NAME GT | TAIL→SLASH_GT | | | |
| **CONTENT** | CONTENT→PI CONTENT | CONTENT→E CONTENT | CONTENT→ε | | | | CONTENT→TEXT CONTENT | |

## 3. Algoritmo del parser

`parse_ll1(tokens, tabla, start_symbol, no_terminales)` es el analizador predictivo con pila explícita, sin recursión:

1. Se descarta cualquier `EOF` previo y se agrega un token `$` con las coordenadas del último token.
2. La pila arranca como `$ S`. Mientras haya pila, se mira el tope `X` y el token actual `a`:
   - `X` terminal: si `X == a`, se hace *match* y se avanza. Si no, error `Se esperaba 'X'…`.
   - `X` no terminal: se consulta `M[X, a]`. Si la celda está vacía, error con la lista de tokens esperados (las claves de la fila). Si no, se reemplaza `X` por el lado derecho de la regla (en orden inverso).
3. Cada paso se registra en la traza con tres campos: `pila`, `entrada` (los próximos 8 tokens) y `accion` (`Aplicar R` o `Match T (lexema)`).
4. Al hacer *match* de `$` el análisis termina con éxito.

Los errores son `LL1SyntaxError` con `fila`, `col`, `expected` y `found`. El parser se detiene en el primer error. Cada nodo del CST guarda su símbolo, su padre, sus hijos y, en las hojas, el token.

Complejidad: tiempo O(n) en el número de tokens y espacio O(d) en la profundidad de anidamiento.

## 4. Árboles de derivación

**JSON — `{"a": 1}`** (derivación por la izquierda):

```text
J ⇒ V ⇒ O ⇒ LBRACE M RBRACE ⇒ LBRACE I RBRACE ⇒ LBRACE P I_opt RBRACE
  ⇒ LBRACE STRING COLON V I_opt RBRACE ⇒ LBRACE STRING COLON NUMBER I_opt RBRACE
  ⇒ LBRACE STRING COLON NUMBER RBRACE
```

```mermaid
graph TD
    J --> V1[V] --> O
    O --> LBRACE
    O --> M --> I
    O --> RBRACE
    I --> P
    I --> Iopt[I_opt] --> eps1[ε]
    P --> STRING
    P --> COLON
    P --> V2[V] --> NUMBER
```

**XML — `<a x="1"/>`:**

```text
D ⇒ PROLOG E EPILOG ⇒ E EPILOG ⇒ LT NAME ATTRS TAIL EPILOG
  ⇒ LT NAME ATTR ATTRS TAIL EPILOG ⇒ LT NAME NAME EQ STRING ATTRS TAIL EPILOG
  ⇒ LT NAME NAME EQ STRING TAIL EPILOG ⇒ LT NAME NAME EQ STRING SLASH_GT EPILOG
  ⇒ LT NAME NAME EQ STRING SLASH_GT
```

```mermaid
graph TD
    D --> PROLOG --> epsP[ε]
    D --> E
    D --> EPILOG --> epsE[ε]
    E --> LT
    E --> NAME1[NAME a]
    E --> ATTRS
    E --> TAIL
    ATTRS --> ATTR
    ATTRS --> ATTRS2[ATTRS] --> epsA[ε]
    ATTR --> NAME2[NAME x]
    ATTR --> EQ
    ATTR --> STRING
    TAIL --> SLASH_GT
```

Para el esquema "Contrato de servicios" el parser hace **165 pasos**; para `libro.xsd`, **414 pasos**. Los primeros pasos del esquema JSON:

| Pila | Entrada | Acción |
|---|---|---|
| `$ J` | `LBRACE STRING COLON STRING …` | Aplicar `J -> V` |
| `$ V` | `LBRACE STRING COLON STRING …` | Aplicar `V -> O` |
| `$ O` | `LBRACE STRING COLON STRING …` | Aplicar `O -> LBRACE M RBRACE` |
| `$ RBRACE M LBRACE` | `LBRACE STRING COLON STRING …` | Match `LBRACE ({)` |
| `$ RBRACE M` | `STRING COLON STRING COMMA …` | Aplicar `M -> I` |

La pestaña "Análisis Sintáctico" del frontend muestra la traza completa y un explorador del CST y del AST.

## 5. CST → AST

### JSON (`ast_builder.py`)

`AstNode(tipo, valor, fila, col)` con `tipo` en `object`, `array`, `string`, `number`, `bool`, `null`:

- `object`: `valor` es un diccionario clave → `AstNode`.
- `array`: `valor` es una lista de `AstNode`.
- `string`: se decodifica con `json.loads` (escapes `\n`, `\uXXXX`).
- `number`: `float` si el lexema tiene `.`, `e` o `E`; si no, `int`.

Si una cadena mal formada llega a esta etapa se lanza `CstError`.

### XML (`ast_builder_xsd.py`)

Tres dataclasses: `XmlElement` (nombre, atributos, hijos, fila, col), `XmlAttr` y `XmlText`. Aquí se comprueban las reglas que la gramática no puede expresar, con `LL1SyntaxError`:

- la etiqueta de cierre debe coincidir con la de apertura;
- no puede haber dos atributos con el mismo nombre en un elemento.

Las instrucciones de proceso (`PI`) del prólogo, del epílogo y del contenido no entran al AST. El valor del texto y de los atributos pasa por la decodificación de entidades de la fase 1.

**Referencias a entidades.** La fase 1 valida las referencias del texto y de los valores de atributo (no las de `CDATA`) y las reporta como errores léxicos con su posición exacta. Solo existen `&lt; &gt; &amp; &quot; &apos;` y las referencias numéricas (`&#65;`, `&#x41;`). Se rechazan:

| Caso | Ejemplo |
|---|---|
| Entidad no definida | `&nbsp;`, `&copy;` |
| `&` suelto o sin `;` | `Tom & Jerry`, `&amp` |
| Número que no es un carácter XML | `&#0;`, `&#xD800;`, `&#99999999999;` |

Las instrucciones de proceso tampoco las valida el DPDA: al validar un payload se descartan antes de simular, así que pueden aparecer en cualquier parte del documento.

## 6. Salida de la fase

`analyze_syntactic_phase` y `analyze_syntactic_phase_xsd` devuelven las mismas claves: `valid`, `error`, `trace_steps`, `trace`, `cst`, `ast` y la raíz del AST para la fase 3 (uso interno). El CST y el AST se serializan con profundidad máxima 12 para el frontend. En modo XSD el AST se serializa con sus propios tipos de nodo, que el explorador del frontend pinta de forma distinta:

| Tipo | Campos | Cómo se ve |
|---|---|---|
| `element` | `nombre`, `atributos` (lista de `attribute`), `hijos` en el orden del documento, `fila`, `col` | `element <libro>` |
| `attribute` | `nombre`, `valor`, `fila`, `col` | `attribute codigo="L1"` |
| `text` | `valor`, `fila`, `col` | `text "contenido"` |

Los hijos conservan el orden real del documento, incluidos los elementos repetidos, sin índices añadidos. En el explorador, los atributos de un elemento aparecen primero y después sus hijos.
