# Fase 1 — Análisis léxico

Código: `schema_compiler/compiler/f1_lexical/`
Archivos: `afd.py`, `lexer.py`, `streaming_lexer.py` (JSON) · `lexer_xsd.py`, `streaming_lexer_xsd.py` (XSD)
Material de apoyo: `UTILS/lexer/` (AFD individuales, tablas de transición en LaTeX, ejemplos), `schema_compiler/config/json_lexer.json` (AFD de unión).

## 1. Alfabeto

El texto de entrada se decodifica como UTF-8 y se le agrega un símbolo de fin de entrada `EOF = \x04`.

**JSON — Σ (99 símbolos):** los 95 caracteres ASCII imprimibles (`0x20`–`0x7E`), `\t`, `\n`, `\r` y `EOF`. Un carácter fuera de Σ no tiene transición en el AFD y se trata como error léxico.

Dentro de Σ se usan estas clases de caracteres:

| Clase | Símbolos | Se usa en |
|---|---|---|
| `ws` | espacio, `\t`, `\n`, `\r` | WS |
| `d₁` | `1`…`9` | NUMBER |
| `0` | `0` | NUMBER |
| `e` / `E` | `e`, `E` | NUMBER |
| `Σ_q` | `"` | STRING |
| `Σ_e` | `\` | STRING |
| `Σ_c` | `/ n r t` | STRING (escapes simples) |
| `Σ_cf` | `b f` | STRING (escape simple y dígito hexadecimal) |
| `Σ_H` | `0-9`, `a c d e`, `A-F` | STRING (dígitos hexadecimales de `\uXXXX`) |
| `Σ_u` | `u` | STRING |
| `Σ_o` | el resto de Σ (66 imprimibles, `\t`, `\n`, `\r`, `EOF`) | STRING |

Las clases se definen en `UTILS/lexer/AFD_Def/*_lexer.json`.

**XSD/XML:** el esquema XSD es un documento XML, así que usa el lexer XML. Su Σ son los mismos 99 símbolos ASCII más tres clases para los caracteres no ASCII (ver la sección 6). Un nombre empieza con letra, `_` o `:` y continúa con letras, dígitos, `_ : . -`.

## 2. Delimitadores

| Modo | Delimitadores | Para qué sirven |
|---|---|---|
| JSON | espacio, `\t`, `\n`, `\r`, `{`, `}`, `[`, `]`, `:`, `,`, `EOF` | Frontera de un literal (`NUMBER`, `TRUE`, `FALSE`, `NULL`) y punto de sincronización del modo pánico |
| XML (etiqueta) | espacio, `\t`, `\r`, `\n`, `>`, `<`, `=`, `/`, `EOF` | Punto de sincronización del modo pánico |

En JSON, un literal que quede pegado a un carácter que no es delimitador (por ejemplo `03` o `truex`) se rechaza aunque el AFD haya aceptado un prefijo.

## 3. Tokens

### JSON — 13 tipos

| Token | Lexema | Tipo de AFD |
|---|---|---|
| `LBRACE` `RBRACE` | `{` `}` | símbolo único |
| `LBRACKET` `RBRACKET` | `[` `]` | símbolo único |
| `COLON` `COMMA` | `:` `,` | símbolo único |
| `STRING` | cadena entre comillas con escapes | AFD de 7 estados + error |
| `NUMBER` | entero, decimal o notación científica | AFD de 9 estados + error |
| `TRUE` `FALSE` `NULL` | `true` `false` `null` | AFD lineal |
| `WS` | espacios en blanco | AFD de 2 estados |
| `EOF` | fin de entrada | AFD de 2 estados |

`WS` y `EOF` se descartan antes de la fase 2. El parser recibe 11 terminales.

### XML — 12 tipos, en dos modos

El lexer XML alterna entre dos AFD de unión:

| Modo | Tokens |
|---|---|
| Contenido (fuera de una etiqueta) | `LT` (`<`), `LT_SLASH` (`</`), `TEXT` (texto y `CDATA`), `PI` (`<?…?>`), `COMMENT` (`<!--…-->`), `WS`, `EOF` |
| Etiqueta (dentro de `<…>`) | `NAME`, `EQ` (`=`), `GT` (`>`), `SLASH_GT` (`/>`), `STRING` (valor entre `"` o `'`), `WS`, `EOF` |

El cambio de modo ocurre al emitir `LT` o `LT_SLASH` (pasa a modo etiqueta) y `GT` o `SLASH_GT` (vuelve a modo contenido). El parser recibe 9 terminales: se descartan `WS`, `COMMENT` y `EOF`. `PI` y `TEXT` (incluido `CDATA`) se conservan.

## 4. Gramáticas regulares de los tokens

Gramáticas lineales por la derecha equivalentes a cada AFD. `d` = `1…9`, `D` = `0…9`.

```text
WS      -> ' ' WS | '\t' WS | '\n' WS | '\r' WS | ' ' | '\t' | '\n' | '\r'

TRUE    -> t T1        T1 -> r T2        T2 -> u T3        T3 -> e
FALSE   -> f F1        F1 -> a F2        F2 -> l F3        F3 -> s F4        F4 -> e
NULL    -> n N1        N1 -> u N2        N2 -> l N3        N3 -> l

NUMBER  -> '-' N1 | 0 N2 | d N3
N1      -> 0 N2 | d N3
N2      -> ε | '.' N4 | (e|E) N6                      (estado final)
N3      -> ε | D N3 | '.' N4 | (e|E) N6               (estado final)
N4      -> D N5
N5      -> ε | D N5 | (e|E) N6                        (estado final)
N6      -> (+|-) N7 | D N8
N7      -> D N8
N8      -> ε | D N8                                   (estado final)

STRING  -> '"' S1
S1      -> '"' | '\' S2 | c S1          c = cualquier símbolo de Σ_H, Σ_c, Σ_cf, Σ_u, Σ_o
S2      -> (Σ_c | Σ_cf | '"' | '\') S1 | u S3
S3      -> h S4        S4 -> h S5        S5 -> h S6        S6 -> h S1          h = dígito hexadecimal
```

Expresiones regulares equivalentes:

| Token | Expresión regular |
|---|---|
| NUMBER | `-?(0\|[1-9][0-9]*)(\.[0-9]+)?([eE][+-]?[0-9]+)?` |
| STRING | `"([^"\\]\|\\(["\\/bfnrt]\|u[0-9a-fA-F]{4}))*"` |
| NAME (XML) | `[A-Za-z_:][A-Za-z0-9_:.-]*` |
| STRING (XML) | `"[^"<\r\n]*"` \| `'[^'<\r\n]*'` |

En el AFD de JSON, el interior de una cadena acepta cualquier símbolo de Σ, incluidos `\t` y `\n`. Una cadena sin cerrar no produce token y cae en el modo pánico.

## 5. Diagramas de los AFD de tokens

Los estados finales llevan `*`; `q_e` es el estado de error (trampa) y no se dibuja.

### NUMBER

```mermaid
stateDiagram-v2
    [*] --> q0
    q0 --> N1: '-'
    q0 --> N2: '0'
    q0 --> N3: d (1-9)
    N1 --> N2: '0'
    N1 --> N3: d
    N2 --> N4: '.'
    N2 --> N6: e, E
    N3 --> N3: D (0-9)
    N3 --> N4: '.'
    N3 --> N6: e, E
    N4 --> N5: D
    N5 --> N5: D
    N5 --> N6: e, E
    N6 --> N7: '+', '-'
    N6 --> N8: D
    N7 --> N8: D
    N8 --> N8: D
    state "N2*" as N2
    state "N3*" as N3
    state "N5*" as N5
    state "N8*" as N8
```

### STRING

```mermaid
stateDiagram-v2
    [*] --> q0
    q0 --> q1: '"'
    q1 --> q1: cualquier símbolo distinto de '"' y '\'
    q1 --> qf: '"'
    q1 --> q2: '\'
    q2 --> q1: '"' '\' / b f n r t
    q2 --> q3: 'u'
    q3 --> q4: hex
    q4 --> q5: hex
    q5 --> q6: hex
    q6 --> q1: hex
    state "qf*" as qf
```

### Literales `true`, `false`, `null`

```mermaid
stateDiagram-v2
    [*] --> q0
    q0 --> T1: t
    T1 --> T2: r
    T2 --> T3: u
    T3 --> T4: e
    state "T4*" as T4
```

`false` (`q0 → F1 → … → F5*` con `f a l s e`) y `null` (`q0 → N1 → N2 → N3 → N4*` con `n u l l`) son idénticos con sus letras.

### XML (etiqueta)

```mermaid
stateDiagram-v2
    [*] --> q0
    q0 --> W: espacio
    q0 --> N: letra, '_' o ':'
    q0 --> EQ: '='
    q0 --> GT: '>'
    q0 --> SL: '/'
    SL --> SLGT: '>'
    q0 --> SD1: '"'
    SD1 --> SD1: distinto de '"', '<', salto de línea
    SD1 --> SD2: '"'
    q0 --> SS1: "'"
    SS1 --> SS2: "'"
    W --> W: espacio
    N --> N: letra, dígito, _ : . -
```

Los estados finales son `W` (→ `WS`), `N` (→ `NAME`), `EQ`, `GT`, `SLGT` (→ `SLASH_GT`), `SD2` y `SS2` (→ `STRING`). El AFD de contenido reconoce además `<?…?>`, `<!--…-->` y `<![CDATA[…]]>` con estados propios.

## 6. AFD de unión (tablas en `config/`)

### JSON

`config/json_lexer.json` es la unión de los AFD individuales, generada por `scripts/build_afd_lexer.py`.

| Componente | Valor |
|---|---|
| Estados | 42 |
| Estados finales | 19 |
| Alfabeto | 99 símbolos |
| Transiciones | 4158 (42 × 99, la tabla es completa) |
| Estado de error | `q_e` (y `q_e_1` desde `q0`) |

Los estados llevan el prefijo del AFD de origen: `A0` WS, `A1` TRUE, `A2` FALSE, `A3` NULL, `A4` NUMBER, `A5` STRING, `A6` EOF, `A7` `{`, `A8` `}`, `A9` `[`, `A10` `]`, `A11` `,`, `A12` `:`.

### XML (modo XSD)

El lexer XML usa el mismo mecanismo que JSON: cada AFD es una tupla formal (Q, Σ, δ, q0, F) guardada en un archivo de `config/` y cargada con la clase `AFD` de `afd.py`. Los archivos incluyen `finales_a_token` (qué token reconoce cada estado final). Como XML cambia de contexto, hay dos tablas:

| Archivo | Modo | Q | F | Σ | δ | Tokens |
|---|---|---|---|---|---|---|
| `config/xsd_lexer_contenido.json` | fuera de `<...>` | 25 | 8 | 102 | 1122 | `LT LT_SLASH TEXT PI COMMENT WS EOF` |
| `config/xsd_lexer_etiqueta.json` | dentro de `<...>` | 12 | 8 | 102 | 334 | `NAME EQ GT SLASH_GT STRING WS EOF` |

- **Alfabeto Σ (102 símbolos):** los mismos 99 símbolos ASCII que el AFD de JSON, más tres símbolos abstractos para los caracteres no ASCII: `U_LETRA` (`str.isalpha()`), `U_DIGITO` (`str.isalnum()` que no es letra) y `U_OTRO` (cualquier otro). Así, `ñandú`, `José` o un emoji se reconocen como texto o como nombre sin listar el alfabeto Unicode completo. Esto es una ventaja sobre el AFD de JSON, que solo admite ASCII.
- **δ parcial:** solo aparecen las transiciones definidas. La ausencia de transición equivale al estado de error y activa el modo pánico, igual que en JSON.
- **`AFDXml`** (`lexer_xsd.py`) extiende `AFD` con `simbolo(c)`, que traduce cada carácter a su símbolo de Σ, y `paso(estado, c)`, que consulta δ.
- **Generación:** `python scripts/build_afd_lexer_xsd.py` regenera las dos tablas. Lo prueba `tests/test_lexer_xsd_afd.py`, que comprueba que los archivos coinciden con el generador.

Las tablas se verificaron contra la implementación anterior del lexer (con funciones en lugar de tablas) con 30 000 entradas aleatorias, que incluían tildes, emojis, comentarios y `CDATA` sin cerrar, y con los esquemas XSD de ejemplo: los tokens, los errores y sus posiciones fueron idénticos.

## 7. Algoritmo

1. **Maximal Munch.** Desde la posición actual el lexer recorre el AFD y recuerda el último estado final alcanzado. Al bloquearse, emite el token más largo.
2. **Clasificación.** Cada estado final está asociado a un tipo de token.
3. **Frontera de literal** (solo JSON): se rechaza un literal seguido de un carácter que no es delimitador.
4. **Modo pánico.** Si no hay token válido, el fragmento inválido se consume hasta el siguiente delimitador y se registra un `LexicalError` (lexema, fila, columna, longitud). Una cadena sin cerrar se consume hasta el salto de línea o el fin de entrada. El análisis continúa para reportar todos los errores.
5. **Coordenadas.** Cada token lleva `fila`, `col` y `pos`.

Salida de `analyze_lexical_phase`: `valid`, `total_tokens`, `significant_tokens`, `error_count`, `errors`, `preview_tokens` (con `WS` y `EOF` consecutivos comprimidos) y los tokens para el parser (uso interno).

## 8. Entidades XML

El lexer XML decodifica en el valor de texto y de atributo las cinco entidades predefinidas (`&lt; &gt; &amp; &quot; &apos;`) y las referencias numéricas (`&#65;`, `&#x41;`). No se expanden entidades definidas por el usuario.

Además, `analyze_lexical_phase_xsd` valida cada referencia (no las de `CDATA`) y rechaza con un error léxico, con su fila y columna, una entidad no definida (`&nbsp;`), un `&` suelto o sin `;` y una referencia numérica que no es un carácter XML (`&#0;`, `&#xD800;`, `&#99999999999;`). Esa comprobación se hace sobre los tokens ya reconocidos y no forma parte de las tablas del AFD. El lexer en streaming no la aplica, porque no decodifica entidades.

## 9. Lexer en streaming

`StreamingLexer` (JSON) y `StreamingXmlLexer` (XML) reciben el documento por bloques de bytes:

- `feed(chunk)` procesa un bloque y devuelve los tokens ya completos; `finish()` vacía el resto.
- Decodifica UTF-8 de forma incremental, sin romper un carácter multibyte entre bloques.
- Si un token no está completo al final de un bloque, espera al siguiente. `MAX_TOKEN_BYTES = 65536` acota el tamaño de un token.

## 10. Ejemplo real

Esquema JSON "Contrato de servicios" (13 líneas): **112 tokens, 71 significativos, 0 errores**. Primeros tokens:

| Token | Lexema | Fila:Col |
|---|---|---|
| `LBRACE` | `{` | 1:1 |
| `WS` | `\n  ` | 1:2 |
| `STRING` | `"$schema"` | 2:3 |
| `COLON` | `:` | 2:12 |
| `STRING` | `"https://json-schema.org/draft/2020-12/schema"` | 2:14 |
| `COMMA` | `,` | 2:60 |

Esquema XSD `libro.xsd`: **299 tokens, 225 significativos, 0 errores**. Primeros tokens: `PI` (`<?xml version="1.0"?>`), `LT`, `NAME` (`xs:schema`), `NAME` (`xmlns:xs`), `EQ`, `STRING`, …

Un error léxico (por ejemplo `<edad $>`) se reporta como `Fragmento léxico inválido '$'` con fila y columna, y la validación termina con `stage = lexical`.
