# Fase 4 — Construcción del autómata ponderado

Código: `schema_compiler/compiler/f4_dpda/`
Archivos: `dpda_model.py`, `dpda_builder.py`, `dpda_optimizer.py`, `dpda_simulator.py`, `regex_afd.py`, `automaton_report.py` (JSON) · `dpda_builder_xsd.py`, `dpda_simulator_xsd.py`, `automaton_report_xsd.py` (XSD) · `dpda_lowering.py` (preparación para la fase 5).

Entrada: la IR de la fase 3. Salida: un `WeightedDPDA` minimizado, su reporte (métricas, grafo, DOT, AFD de los `pattern`) y el simulador que lo ejecuta sobre los tokens de un payload.

## 1. Definición formal

M = (Q, Σ, Γ, δ, q₀, Z₀, F, w) con pesos en el **semianillo tropical** (ℕ ∪ {∞}, min, +, ∞, 0).

| Elemento | En el código |
|---|---|
| **Q** — estados | `WeightedDPDA.states`: diccionario `id → etiqueta` (por ejemplo `#/properties/amount:OBJ_OPEN`) |
| **Σ** — alfabeto de entrada | tipos de token de la fase 1 (JSON: `LBRACE … NULL`, `EOF`; XSD: `LT NAME GT TEXT …`), más la clave de objeto en `key_match` |
| **Γ** — alfabeto de pila | marcos de pila. JSON: el estado de retorno. XSD: marco `{return_state, name, mask, all_mask}` por elemento abierto |
| **δ** — transiciones | lista de `Transition` con origen, token, `key_match`, `consume`, predicados, destino, operación de pila y peso |
| **q₀** | `initial_state` |
| **Z₀** — fondo de pila | pila vacía al inicio |
| **F** — estados finales | `accept_state`, con una transición `EOF` sobre sí mismo |
| **w** — peso | `base_weight` de cada transición más el `violation_weight` de cada predicado que falla |

Una `Transition` tiene los campos `src`, `token`, `key_match`, `consume` (si avanza la entrada), `predicates`, `dst`, `stack_op`, `stack_arg`, `base_weight` y `kill_by_comb`.

### Operaciones de pila (`StackOp`)

| Operación | Efecto |
|---|---|
| `NONE` | no toca la pila |
| `PUSH` | apila el estado de retorno (entrada a un objeto, arreglo o valor anidado) |
| `POP` | desapila y vuelve al estado de retorno |
| `UPDATE_MASK` | enciende un bit en el registro del marco |
| `INC_AND_PUSH` | incrementa el contador del marco y apila (elementos de un arreglo) |
| `RECORD_KEY` | recuerda la clave de objeto pendiente para el puntero del próximo `PUSH` |

## 2. Construcción composicional

`DPDABuilder.compile_node(ir)` compila un nodo del esquema y devuelve su estado de entrada. Cada nodo se compila una sola vez (los punteros ya compilados se reutilizan, lo que permite la recursión).

Decisión por tipo de nodo (JSON):

| Condición en la IR | Se compila como |
|---|---|
| `$ref` | el nodo destino |
| esquema booleano `true` | estado que **salta cualquier valor** (`skip_any`) |
| esquema booleano `false` | transiciones con peso base 1 hacia `skip_any` |
| `allOf`, `anyOf`, `oneOf`, `not` | combinador (sección 4) |
| `type: object` o estructura de objeto | `_compile_object` |
| `type: array` o estructura de arreglo | `_compile_array` |
| tipos primitivos, `const`, `enum`, restricciones de cadena o número | `_compile_primitive` |
| sin restricciones | `skip_any` |

- **Objeto:** estados `OBJ_OPEN`, `OBJ_FIRST_KEY`, `OBJ_COLON`, `OBJ_AFTER_VAL`. Cada propiedad del esquema tiene su transición `STRING[clave] → COLON → PUSH`. Una clave no declarada va al camino de propiedades adicionales (peso 1 si `additionalProperties` es `false`). Las transiciones de cierre `RBRACE` llevan predicados (`REQ_MASK`, `MIN_PROPS`, `MAX_PROPS`, `DEPENDENT_REQ`) y hacen `POP`.
- **Arreglo:** transiciones con `INC_AND_PUSH`; el cierre `RBRACKET` verifica `MIN_ITEMS`, `MAX_ITEMS` y `UNIQUE_ITEMS`.
- **Primitivo:** una transición por token permitido (`STRING`, `NUMBER`, `TRUE`, `FALSE`, `NULL`) con los predicados de valor, y `POP`.

### Predicados y costos

Cada predicado tiene un `cost`, que **ordena las comprobaciones de la más barata a la más cara** (fallo temprano).

| Predicado | Costo | Qué comprueba |
|---|---|---|
| `TYPE` | 1 | tipo del valor |
| `MIN_ITEMS`, `MAX_ITEMS`, `MIN_PROPS`, `MAX_PROPS` | 1 | límites de cardinalidad |
| `MIN_LEN`, `MAX_LEN`, `MIN`, `MAX`, `EX_MIN`, `EX_MAX` | 2 | longitud y rangos |
| `DEPENDENT_REQ` | 2 | `dependentRequired` |
| `CONST` | 3 | igualdad con la constante |
| `MULT_OF` | 4 | `multipleOf` |
| `ENUM` | 5 | pertenencia al `enum` |
| `PATTERN` | 20 | ejecución del AFD del patrón |
| `UNIQUE_ITEMS` | 50 | unicidad por hash de 64 bits (FNV-1a, hasta 256 ranuras) |

### Pesos y veredicto

- Una **violación de valor** (rango, patrón, `enum`, propiedad faltante, límite) suma su `violation_weight` (1) y la ejecución **continúa**, para reportar todas las violaciones.
- Un **error estructural** (token inesperado: tipo incorrecto, estructura rota, fin de entrada anticipado) **detiene** la simulación con peso + 1.
- El payload se **acepta** si el DPDA llega al estado de aceptación con **peso tropical 0**.

## 3. Verificación de determinismo

Un DPDA es determinista si no hay dos transiciones con la misma clave `(estado, token, key_match)`. `_check_determinism` (y `verify_determinism`, que lista cada conflicto con su destino) lo verifica sobre el autómata construido. El reporte lo expone en `deterministic`.

## 4. Combinadores (Tier C)

`allOf`, `anyOf`, `oneOf` y `not` se compilan como **producto síncrono** de las ramas: todas las ramas leen el mismo valor a la vez y cada predicado que falla marca la rama como muerta en una máscara de bits (`kill_by_comb`). Al cerrar el valor se evalúa el veredicto del combinador con la máscara de ramas vivas: `allOf` exige que todas sigan vivas, `anyOf` que quede al menos una, `oneOf` que quede exactamente una y `not` que no quede ninguna.

Límites de seguridad (`dpda_model.py`):

| Constante | Valor | Protege contra |
|---|---|---|
| `MAX_BRANCHES` | 8 | explosión de ramas por combinador |
| `MAX_COMBINATOR_DEPTH` | 8 | anidamiento de combinadores |
| `MAX_DPDA_STATES` | 4096 | explosión de estados |
| `MAX_RUNTIME_STACK_DEPTH` | 512 | desbordamiento de pila por anidamiento en el payload |

Superar un límite lanza `DPDACompilationError`. En modo XSD la API lo captura y lo devuelve como error de la fase `automaton`. En modo JSON `pipeline.py` no captura esta excepción, así que un esquema que supere un límite no produce una respuesta de error controlada. Es un punto pendiente de mejora.

## 5. Expresiones regulares: `pattern` como AFD estático

`regex_afd.py` compila un `pattern` a un `StaticDFA` por el camino Thompson (NFA) → construcción de subconjuntos (DFA) → compresión por clases de alfabeto. El payload se evalúa con una tabla de transiciones, en tiempo lineal y sin retroceso.

Mitigación de **ReDoS** en tiempo de compilación:

- límite de estados del NFA;
- límite de profundidad de anidamiento de grupos;
- límite de repeticiones de un cuantificador (`{n,m}`);
- límite de estados del DFA (evita la explosión al determinizar).

Un patrón que excede un límite, o que usa construcciones fuera del lenguaje regular, se rechaza con `RegexCompilationError`. La fase 3 ya lo detecta al validar un `pattern` de JSON Schema.

## 6. Minimización

Al terminar la construcción, `build` poda los estados inalcanzables desde `q₀`. Después `minimize_dpda` refina una partición de estados, empezando por `{estado de aceptación}` frente al resto, hasta que el número de grupos deja de crecer. Dos estados quedan en el mismo grupo si sus transiciones coinciden en token, `key_match`, `consume`, predicados, grupo de destino, operación de pila (con el grupo del estado de retorno), peso base y máscaras de ramas muertas. El reporte entrega las métricas antes y después:

| Ejemplo | Estados antes → después | Transiciones antes → después | AFD de `pattern` |
|---|---|---|---|
| JSON "Contrato de servicios" | 22 → 22 | 55 → 55 | 0 |
| XSD `libro.xsd` | 46 → 41 | 81 → 75 | 1 |

## 7. Modo XSD

`dpda_builder_xsd.py` aplica la misma estructura de autómata a los esquemas XSD, con estas decisiones propias:

- **Estados = posiciones de Glushkov.** Cada elemento de un modelo de contenido (`sequence`, `choice`, `all`) es una posición. La transición entre posiciones es la etiqueta de apertura (`NAME`).
- **Marco de pila por elemento abierto:** `{return_state, name, mask, all_mask}`. `mask` es el registro de atributos obligatorios y `all_mask` el de hijos obligatorios de `xs:all`.
- **`minOccurs`/`maxOccurs` por desenrollado acotado:** una partícula con rango `m..n` se expande en `m` copias obligatorias seguidas de `n − m` copias opcionales anidadas. Con `maxOccurs="unbounded"` la última copia lleva cierre estrella (`*`). Cada copia es una posición nueva del autómata, con un tope de 512 posiciones por modelo de contenido (`MAX_CONTENT_POSITIONS`).
- **Regla UPA:** si desde una posición dos elementos distintos pueden aceptar la misma etiqueta, el modelo es ambiguo. Se rechaza con `DPDACompilationError`, porque el autómata dejaría de ser determinista.
- **Estados globales de cierre:** `q_close_name` (predicado `CLOSE_NAME`: la etiqueta de cierre debe coincidir con la del marco) y `q_close_gt` (`POP`).
- **Predicados propios de XSD:** `SIMPLE_TYPE`, `SIMPLE_EMPTY`, `CLOSE_NAME`, `REQ_ATTRS`, `ALL_REQUIRED`, `FAIL`. Los valores se validan por tipo predefinido y facetas; los `pattern` usan los mismos `StaticDFA`, envueltos como `^(patrón)$`.
- **Atributos ignorados:** los que empiezan por `xmlns`, `xsi:` y `xml:`.

En el simulador XSD, un token `NAME` elige transición por nombre exacto, luego por nombre local (sin prefijo) y luego por comodín de prefijo. Los mensajes llevan la ruta del elemento y la posición (`[fila:col en '/libro/paginas']`).

## 8. Simulación del payload

`evaluate_payload_with_dpda` (JSON) y `evaluate_payload_with_xsd` (XSD):

1. Análisis léxico del payload con los mismos AFD de la fase 1. Si hay un error léxico, termina con `stage = lexical`.
2. Se agrega un token `EOF` y se simula el DPDA sobre los tokens, con una sola pasada y la pila de marcos.
3. Respuesta: `accepted`, `tropical_weight`, `stage` (`schema`, `lexical` o `dpda`), `message`, `fila`, `col` y `tokens_evaluated`.

El tiempo es O(n) en el número de tokens y el espacio O(d) en la profundidad de anidamiento, acotado por `MAX_RUNTIME_STACK_DEPTH`. El DPDA compilado se cachea por texto de esquema, así que varios payloads sobre el mismo esquema no recompilan.

Ejemplos de veredictos (probados contra el servidor):

| Esquema y payload | Resultado |
|---|---|
| JSON, `{"nombre":"Ana","edad":130}` con `maximum: 120` | rechazado, peso 1: `130 > maximum(120.0)` |
| JSON, falta una propiedad obligatoria | rechazado, peso 1: `faltan propiedades obligatorias en '#': ['edad']` |
| JSON, `"edad":"x"` donde se espera entero | rechazado, peso 1: token inesperado `STRING` |
| XSD, `<paginas>9000</paginas>` con `maxInclusive 5000` | rechazado, peso 1 |
| XSD, falta el atributo `codigo` | rechazado, peso 1: `faltan atributos obligatorios: @codigo` |
| XSD, sin ningún `<autor>` (`minOccurs=1`) | rechazado, peso 1: se esperaba `NAME[autor]` |
| XSD, cuatro `<autor>` (`maxOccurs=3`) | rechazado, peso 1: token inesperado `autor` |

## 9. Salida de la fase

`build_automaton_phase` y `build_automaton_phase_xsd` devuelven el DPDA y un reporte con las mismas claves: `valid`, `deterministic`, `initial_state`, `accept_state`, `metrics`, `compiled_dfas` (id, patrón, estados y clases de alfabeto), `graph` (`nodes` y `edges`) y `dot` (especificación Graphviz). La pestaña "Valida payload" del frontend muestra las métricas, los AFD compilados, la tabla de transiciones δ y el DOT.

## 10. Preparación para la fase 5

`dpda_lowering.py` baja un `WeightedDPDA` a **tablas planas de enteros** (operandos resueltos a índices sobre pools constantes), pensadas como entrada de un emisor de C, Rust o WASM. El emisor de código no existe todavía.
