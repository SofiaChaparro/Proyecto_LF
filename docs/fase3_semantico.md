# Fase 3 — Análisis semántico del esquema

Código: `schema_compiler/compiler/f3_semantic/`
Archivos: `semantic.py`, `semantic_report.py` (JSON) · `semantic_xsd.py`, `semantic_report_xsd.py` (XSD)
Material de apoyo: `UTILS/semantic/class_metaschema.py`.

Entrada: el AST de la fase 2. Salida: una **representación intermedia (IR)** del esquema, la tabla de símbolos, la resolución de referencias, la clasificación de restricciones en tres niveles y el mapa de registros. La fase 4 construye el DPDA a partir de esa IR.

Un fallo en esta fase lanza `SemanticError` con mensaje, fila, columna y el puntero del nodo (`[Error Semántico fila:col en 'puntero'] …`). La API lo devuelve como error de la fase `semantic`.

## 1. Validación contra el meta-esquema

### JSON Schema (Draft 2020-12, subconjunto)

Palabras clave reconocidas (`META_SCHEMA_KEYWORDS`):

| Grupo | Palabras clave |
|---|---|
| Anotaciones | `$schema $id $comment title description default examples deprecated readOnly writeOnly` |
| Núcleo | `$defs $ref type const enum properties additionalProperties items minimum maximum exclusiveMinimum exclusiveMaximum multipleOf minLength maxLength required minItems maxItems minProperties maxProperties allOf anyOf oneOf not pattern uniqueItems dependentRequired` |

Una palabra clave fuera de la lista produce `Palabra clave no reconocida por el meta-esquema`. Tipos válidos de `type`: `null boolean object array number string integer`.

Comprobaciones por palabra clave:

- `enum`: arreglo no vacío y sin valores duplicados.
- `required`: arreglo de cadenas sin repetidos, máximo 64 (`MAX_REQUIRED_BITS`, por la máscara de bits).
- `multipleOf`: mayor que 0. `minLength`, `minItems` y similares: enteros ≥ 0.
- Rangos coherentes: `minimum > maximum`, `minItems > maxItems` o un intervalo numérico vacío son errores (`Rango insatisfacible`).
- `pattern`: debe ser una expresión regular **del lenguaje regular** (sin retroreferencias ni lookahead) que el compilador de AFD de la fase 4 pueda compilar con sus límites anti-ReDoS.
- `$ref`: solo referencias locales (`#/…`).

### XSD (subconjunto de XML Schema 1.0)

La validación se hace con dos tablas, `META_ATTRS` (atributos permitidos por elemento XSD) y `META_CHILDREN` (hijos permitidos por elemento XSD).

| Elemento XSD | Hijos permitidos |
|---|---|
| `schema` | `annotation element complexType simpleType` |
| `element` | `annotation complexType simpleType` |
| `complexType` | `annotation sequence choice all attribute` |
| `simpleType` | `annotation restriction` |
| `sequence`, `choice` | `annotation element sequence choice` |
| `all` | `annotation element` |
| `attribute` | `annotation simpleType` |
| `restriction` | `annotation` y las facetas |

Facetas soportadas: `enumeration pattern length minLength maxLength minInclusive maxInclusive minExclusive maxExclusive totalDigits fractionDigits`. Una tabla de aplicabilidad rechaza facetas que no corresponden al tipo base (por ejemplo `minLength` sobre `xs:boolean`).

Otras comprobaciones:

- La raíz debe ser `<schema>` y el espacio de nombres `http://www.w3.org/2001/XMLSchema` debe estar declarado con un prefijo.
- Una declaración global necesita `name` y no puede repetirse.
- `minOccurs > maxOccurs` es un error. Un valor de `enumeration` repetido, un `pattern` inválido, un atributo repetido en un tipo complejo y un elemento repetido dentro de `xs:all` también lo son.
- **Enumeraciones canónicas:** los duplicados se detectan por valor, no por texto. En tipos numéricos `1`, `1.0` y `+1` son el mismo valor, y en `boolean`, `1` y `true` (el equivalente de la comparación canónica de enumeraciones de JSON Schema).
- **`default` y `fixed`:** no pueden declararse a la vez, solo se admiten en elementos y atributos de tipo simple, y su valor se comprueba contra el tipo y las facetas con el mismo verificador que usa el validador (por ejemplo, `fixed="abc"` en un `xs:integer` es un error). Un atributo con `default` debe tener `use="optional"`.
- **Límite de `xs:all`:** como mucho 64 elementos (un bit por hijo en la máscara de presencia), igual que el máximo de 64 atributos obligatorios; con 65 es un error.
- Tipos predefinidos soportados, por categoría: cadenas (`string normalizedString token anyURI language NMTOKEN Name NCName ID IDREF`), numéricos (`integer long int short byte nonNegativeInteger positiveInteger decimal float double` y similares), fechas (`date dateTime time`) y `boolean`.
- **No soportado** (error explícito): `extension`, `simpleContent`, `mixed`, `union`, `list`, atributos globales.

## 2. Tabla de símbolos

Cada subesquema recibe un **puntero** único que lo identifica.

| Modo | Formato del puntero | Ejemplo |
|---|---|---|
| JSON | JSON Pointer (RFC 6901), con `~0` y `~1` para escapar | `#/properties/amount` |
| XSD | ruta de nodos con el nombre entre corchetes | `#/element[libro]/complexType/sequence/element[autor]` |

La tabla guarda, por puntero: el rol estructural (`Esquema Raíz`, `Propiedad`, `Elemento global`, `Tipo complejo anónimo`, `Modelo de contenido (sequence)`…), los tipos permitidos, si es destino de una referencia, la referencia que contiene y su posición (fila y columna). En el ejemplo "Contrato de servicios" hay 5 símbolos; en `libro.xsd`, 16.

## 3. Referencias y ciclos

### Resolución

| Modo | Referencias | Resolución |
|---|---|---|
| JSON | `$ref` a `#/...` (por ejemplo `#/$defs/Nodo`) | busca el puntero decodificado en la tabla; error si no existe |
| XSD | atributo `type` y atributo `ref` | resuelve el nombre contra los tipos y elementos globales; error `Referencia no resuelta: el tipo 'X' no existe` |

### Ciclos

Un ciclo es **productivo** si para volver a sí mismo debe consumir al menos un token, y **no productivo** si puede expandirse sin consumir nada.

- **JSON** (`detect_unproductive_cycles`): recorrido en profundidad. Las aristas que no consumen entrada (`$ref`, `allOf`, `anyOf`, `oneOf`, `not`) forman el grafo de ciclos épsilon: un ciclo ahí es un error (`Ciclo no productivo detectado (recursión sin consumir tokens)`). Las aristas que consumen entrada (`properties`, `items`, `additionalProperties`) se registran como recursión productiva válida, como un árbol.
- **XSD** (`detect_unproductive_cycles_xsd`): punto fijo de **productividad**. Un tipo es productivo si existe una forma finita de construir un documento válido. Un tipo cuya recursión es obligatoria (un elemento obligatorio de su mismo tipo) nunca termina y se rechaza. Si la recursión es opcional (`minOccurs="0"`) el tipo es productivo y se acepta.

El resultado distingue `resolved_refs`, `productive_cycles` y `has_unproductive_cycles`.

## 4. Clasificación de restricciones (Tier A / B / C)

La IR separa cada restricción según el mecanismo del DPDA que la ejecuta.

| Nivel | Mecanismo | Palabras clave JSON | Construcciones XSD |
|---|---|---|---|
| **A** — directas | estados y pila | `type const enum properties additionalProperties items minimum maximum exclusiveMinimum exclusiveMaximum multipleOf minLength maxLength` | `element attribute fixed restriction enumeration sequence` y las facetas `length`, `minLength`, `maxLength`, `min/maxInclusive`, `min/maxExclusive`, `totalDigits`, `fractionDigits` |
| **B** — registros y contadores | máscara de bits o contador en el marco de pila | `required` (máscara), `minItems`, `maxItems`, `minProperties`, `maxProperties` | `attribute use="required"` (máscara), `xs:all` (máscara), `minOccurs`/`maxOccurs` (contador) |
| **C** — no deterministas o no libres de contexto | producto de autómatas, AFD estático o verificación diferida | `allOf anyOf oneOf not pattern uniqueItems dependentRequired` | `pattern` (AFD estático), `choice` (alternativas del modelo de contenido), varios niveles de `pattern` (producto síncrono de AFD), recursión por referencia a tipo (marco de pila con estado de retorno) |

Resultado para los ejemplos:

| Ejemplo | Tier A | Tier B | Tier C |
|---|---|---|---|
| JSON "Contrato de servicios" | 8 (`type`, `properties`, `minimum`, …) | 1 (`required`, máscara `0b111`) | 0 |
| XSD `libro.xsd` | 16 | 3 (atributos obligatorios `0b11`, contador `autor` 1..3, contador `resumen` 0..1) | 2 (`choice` de 2 ramas y `pattern` de `isbn`) |

## 5. Mapa de registros y máscaras de bits

Cada propiedad (o atributo) obligatorio recibe un bit según su orden de declaración. El marco de pila lleva un registro entero. Al aparecer la propiedad se enciende su bit con un OR. Al cerrar el objeto, el registro debe valer la **máscara objetivo**: si es distinto, falta alguna obligatoria. La comprobación es una sola comparación de enteros, independiente del número de propiedades.

JSON "Contrato de servicios", `required: ["contract_id", "amount", "currency"]`:

| Bit | Propiedad | Máscara OR | Decimal |
|---|---|---|---|
| 0 | `contract_id` | `0b001` | 1 |
| 1 | `amount` | `0b010` | 2 |
| 2 | `currency` | `0b100` | 4 |

Máscara objetivo: `0b111` (7).

XSD `libro.xsd`, atributos obligatorios del `complexType` de `libro`:

| Bit | Atributo | Máscara OR | Decimal |
|---|---|---|---|
| 0 | `codigo` | `0b01` | 1 |
| 1 | `estado` | `0b10` | 2 |

Máscara objetivo: `0b11` (3).

Los **contadores** (`minItems`/`maxItems` en JSON, `minOccurs`/`maxOccurs` en XSD) aparecen en el mismo mapa como bloques sin bits, con sus límites. En XSD, `xs:all` genera un bloque con una máscara de sus hijos obligatorios. El bloque se muestra en la pestaña "Asignación de Registros y Máscaras de Bits".

## 6. Anotaciones del contrato

- **JSON:** las palabras clave de anotación del esquema raíz (`$schema`, `title`, `description`…). El campo `dialect` toma el valor de `$schema` o `JSON Schema Draft 2020-12 (inferido)`.
- **XSD:** el texto de `xs:annotation/xs:documentation` y `xs:appinfo` del esquema raíz, más los atributos `targetNamespace`, `elementFormDefault`, `attributeFormDefault` y `version` de `<xs:schema>`. El `dialect` es `XML Schema 1.0 (XSD, subconjunto)`.

Ejemplo `libro.xsd`: `documentation = "Contrato de libros de una biblioteca"`, `appinfo = "v1"`, `targetNamespace = "urn:biblioteca"`, `version = "1.0"`.

## 7. Salida de la fase

`analyze_semantic_phase` y `analyze_semantic_phase_xsd` devuelven las mismas claves: `valid`, `error`, `meta_schema` (`dialect`, `annotations`, `keywords_audited`), `symbol_table`, `references_and_cycles`, `tier_classification` (`tier_a`, `tier_b`, `tier_c`), `register_map` y la IR raíz para la fase 4 (uso interno).

## 8. Orden de importación

Hay una dependencia circular histórica entre `f3_semantic.semantic` y `f4_dpda` (el análisis de `pattern` usa el compilador de AFD de la fase 4). Para evitar el error de importación circular, hay que importar primero el módulo de la fase 4 (`regex_afd` o `dpda_builder`) y después el de la fase 3. Los módulos `_xsd` ya respetan ese orden.
