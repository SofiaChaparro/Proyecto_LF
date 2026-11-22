# Fases 5 a 7 en modo XSD — validadores nativos, comparación y banco de pruebas

El modo XSD llega ahora a las mismas funciones que JSON: validar con **C** y **Rust**, validar en **streaming** con Python, **comparar** backends, **generar código** y **payloads**, ver el **autómata** y ejecutar el **banco de pruebas**. Todo sale del mismo DPDA de la fase 4 (`WeightedDPDA`).

## 1. Qué hay y dónde

| Pieza | Archivo | Qué hace |
|---|---|---|
| Bajada a tablas | `compiler/f4_dpda/dpda_lowering_xsd.py` | Convierte el DPDA de XSD en tablas planas de enteros (`LoweredXsd`): transiciones, predicados, tipos simples, pool de cadenas y AFD de los `pattern`. |
| Emisor C | `compiler/f5_emitter/c_emitter_xsd.py` | Genera el fuente C99: tablas del DPDA, tablas del lexer XML y tablas Unicode, más el runtime. |
| Runtime C | `compiler/f5_emitter/c_runtime_xsd.c` | Lexer XML por tablas AFD, simulador del DPDA y validación de tipos simples. Sin `malloc`. |
| Emisor Rust | `compiler/f5_emitter/rust_emitter_xsd.py` | Igual que el de C, para Rust (`cdylib`). |
| Runtime Rust | `compiler/f5_emitter/rust_runtime_xsd.rs` | Port del runtime de C. |
| Streaming Python | `compiler/f6_runtime/streaming_validator_xsd.py` | Valida por bloques de bytes con `StreamingXmlLexer` y `XsdSimulator`, sin acumular tokens. |
| Simulador | `compiler/f4_dpda/dpda_simulator_xsd.py` | `XsdSimulator` (token a token) y `simulate_dpda_xsd` (referencia). |
| Generador de payloads | `compiler/f6_runtime/payload_generator_xsd.py` | XML válido a partir del esquema y mutaciones inválidas. |
| Baseline DOM | `compiler/f6_runtime/baseline_xsd.py` | `xmlschema` si está instalado; si no, `unavailable`. |
| Servicio | `api/services/compiler_xsd.py` | `CompiledXsdSchema`, con la misma interfaz que el de JSON. |

Los runtimes de C y Rust usan los **mismos AFD** que el lexer de Python: las tablas `config/xsd_lexer_contenido.json` y `config/xsd_lexer_etiqueta.json` se emiten tal cual, con la clasificación Unicode (`isalpha`/`isalnum` de Python) volcada como rangos. Así los tres validadores tokenizan igual.

## 2. Tablas que consume el runtime

```text
LoweredXsd
├── strings                pool de cadenas (nombres, claves, valores de enumeración, mensajes)
├── transitions            (src, token, clave, clase de clave, predicados, destino, op de pila, retorno, bit)
├── predicates             SIMPLE_TYPE · SIMPLE_EMPTY · CLOSE_NAME · REQ_ATTRS · ALL_REQUIRED · FAIL
├── specs                  tipo simple: base, facetas, enumeración, grupos de patrones
├── reqmaps / req_entries  máscaras de atributos obligatorios y de hijos de <all>
└── dfas                   AFD estáticos de los pattern (mismo formato que el backend de JSON)
```

Alfabeto de entrada del DPDA: `PI LT LT_SLASH GT SLASH_GT NAME EQ STRING TEXT EOF`. Operaciones de pila: `NONE`, `PUSH` (con marco `{retorno, nombre, máscara, máscara de <all>}`), `POP` y `UPDATE_MASK`. Los pesos son los de la fase 4: una violación de valor suma 1 y continúa; un error estructural detiene la simulación.

## 3. Cómo valida el runtime nativo (streaming por bloques)

`dpda_feed` procesa cada bloque en el momento: valida UTF-8, tokeniza y simula el DPDA. Maximal Munch solo retrocede hasta el último token aceptado, así que basta conservar el token en curso. El lexer es **reanudable**: si un bloque termina en medio de un token o de un carácter multibyte, guarda el estado del AFD y sigue en el bloque siguiente sin volver a leer lo anterior (costo lineal). Lo ya consumido se descarta de la ventana. `dpda_finish` solo cierra el flujo (EOF) y arma el veredicto. Es el mismo contrato que el backend de JSON, y el resultado no depende del tamaño de los bloques (verificado con bloques de 1, 3, 7 y 4096 bytes).


1. **Léxico.** Maximal Munch sobre el AFD del modo actual (contenido o etiqueta), con retroceso y el mismo modo pánico que el lexer de Python. Valida UTF-8 de punta a punta y las referencias a entidades (`&nbsp;`, `&` suelto, `&#0;`…).
2. **DPDA.** Cada token significativo (sin `WS`, `COMMENT`, `PI` ni `EOF`) entra al simulador. La selección de transición para `NAME` sigue la prioridad de Python: nombre exacto, nombre local sin prefijo, comodín de prefijo y sin clave.
3. **Veredicto.** Si hay un error léxico en cualquier parte, la etapa es `lexical` y el peso 1. Si no, se envía un `EOF` con la posición del último token y el resultado es `dpda`: aceptado solo con peso 0.
4. **Tipos simples.** Se validan la forma léxica del tipo predefinido y las facetas, en el mismo orden que Python: `fixed`, `enumeration`, `pattern`, longitudes y rangos y dígitos. Las comparaciones numéricas usan un decimal exacto equivalente a `decimal.Decimal`.

### Límites del backend nativo

| Límite | Valor | Motivo |
|---|---|---|
| Tamaño del documento (C) | Sin tope propio (solo `max_bytes`) | El documento se consume por bloques; en memoria queda únicamente una ventana deslizante. Se validaron documentos de más de 15 MiB. |
| Ventana deslizante (C) | 4 MiB (`XSD_WIN_MAX`) | Tope de **un solo token** (texto, valor de atributo, comentario, CDATA). Si se excede: error de recurso «Token demasiado largo para la ventana de streaming». |
| Valor de un nodo de texto o atributo | 1 MiB | Buffer estático de decodificación de entidades. |
| Profundidad de pila | 512 | Igual que el backend de JSON. |
| Nombres de elementos abiertos | 128 KiB en total | Pool de nombres de la pila (los nombres se copian al abrir el elemento porque la ventana se descarta). |
| Dígitos Unicode en `xs:integer` | Solo ASCII | Python acepta `\d` Unicode; los nativos, solo `0-9`. |

## 4. API

Todos los endpoints de las fases 5 a 7 aceptan `mode: "json" | "xsd"` (por defecto `json`), o toman el formato del esquema guardado cuando se envía `schema_slug`. La excepción es `/api/generate-payloads`, donde `mode` ya significa modo de generación (`valid`/`invalid`/`mixed`): allí el formato va en `schema_format`.

| Endpoint | Con XSD |
|---|---|
| `POST /api/compile` | resumen del DPDA y compilación de C y Rust |
| `POST /api/validate` | `backend`: `c`, `rust`, `python` (streaming) o `all` |
| `POST /api/validate/stream` | streaming de Python por bloques |
| `POST /api/generate-code` | fuente C o Rust del esquema, y compilación opcional |
| `POST /api/generate-payloads` | payloads válidos e inválidos (`schema_format: "xsd"`) |
| `POST /api/automaton` | métricas, grafo, DOT y tablas planas |
| `POST /api/compare` | C, Rust, Python (streaming y lotes) y baseline DOM |
| `/ws/validate` | progreso por bloques (C) con `mode: "xsd"` |
| `/api/tests/*` y `/ws/tests` | el ejecutor compila cada caso con el formato de su esquema (`schemas.format`) |

Ejemplo:

```json
POST /api/validate
{ "mode": "xsd", "schema_text": "<xs:schema ...>", "payload_text": "<libro ...>", "backend": "all" }
```

## 5. Banco de pruebas

El ejecutor (`api/services/test_runner.py`) ya no marca XSD como "no soportado". Un caso con `format: "xsd"` y un esquema con `format: "xsd"` se ejecuta con C, Rust, Python o todos, y guarda el registro en `test_runs` con las mismas métricas que JSON (`elapsed_ns`, `ns_per_byte`, `tokens`, `transitions`, `max_stack`).

Los esquemas y casos de ejemplo están en `schema_compiler/tests/data/xsd/` (`libro`, `pedido` y `persona`, cada uno con su archivo `_casos.txt`).

## 6. Verificación

Se desarrolló con **pruebas diferenciales**: el simulador de Python es la referencia y los cuatro validadores (C, Rust, streaming y lotes) deben dar el mismo `(aceptado, peso, etapa)`.

| Prueba | Payloads | Diferencias |
|---|---|---|
| Casos de ejemplo de 3 esquemas (la suite se redujo a 15; la verificación se hizo con los 37 originales) | 37 | 0 |
| Mutaciones al azar de los casos de ejemplo (etiquetas rotas, entidades, Unicode, valores) | más de 7 500 | 0 |
| 44 tipos simples con sus facetas (enteros acotados, decimales, fechas, nombres, enumeraciones, patrones) | 2 526 (882 aceptados) | 0 |
| Payloads válidos e inválidos creados por el generador | 3 200 (1 600 aceptados) | 0 |
| Streaming de Python frente a lotes, con bloques de 1, 3 y 4096 bytes | más de 2 400 | 0 |

`tests/test_xsd_native.py` repite una versión reducida de estas pruebas, y los esquemas de ejemplo están en `tests/data/xsd/`. Hay que tener `gcc` y `rustc` en el `PATH`.

## 7. Limitaciones y pendientes

- **Alcance del XSD:** el de las fases 1 a 4 (sin `extension`, `simpleContent`, `mixed`, `union`, `list`, `group`, `attributeGroup`, `xs:any`, `xs:unique`/`xs:key`). Un esquema fuera de ese alcance falla en la fase 3, igual que en el modo normal.
- **Baseline DOM:** requiere `xmlschema` (y `jsonschema` para JSON); ambos están en `requirements.txt`. Se mide parsear el XML, alinear espacios de nombres y validarlo: la compilación del esquema (varios segundos en la primera llamada) se cachea fuera de la medición. `xmlschema` es estricto con el `targetNamespace` y el DPDA compara nombres locales, así que antes de validar se califica la raíz del payload con el `targetNamespace` del esquema (todos los elementos si `elementFormDefault="qualified"`); un payload que ya declara su `xmlns` no se modifica. Con los 20 casos de ejemplo el DOM y el DPDA coinciden en todos; con 750 payloads mutados difieren en 2 (0,3 %): un texto partido por una sección CDATA dentro de un elemento simple (el DPDA lo rechaza) y una declaración `<?xml ...?>` mal formada (el DPDA acepta cualquier instrucción de proceso).
- **Memoria pico y ciclos por byte:** siguen sin medirse en los backends nativos, como en JSON.
- **Suites en MongoDB:** los esquemas XSD de ejemplo no están cargados en la base de datos; el banco de pruebas necesita esquemas con `format: "xsd"` y casos enlazados a ellos.
