# Documentación técnica — DPDA ponderado sobre JSON Schema y XSD

Compilador que traduce un esquema (JSON Schema o un subconjunto de XSD) a un **autómata de pila determinista (DPDA) ponderado** y lo usa para validar payloads (JSON o XML) en una sola pasada.

Esta documentación sigue la estructura del proyecto: una carpeta de código por fase en `schema_compiler/compiler/` y un documento por fase aquí.

## Índice

| Fase | Documento | Carpeta de código | Estado |
|---|---|---|---|
| 1. Análisis léxico | [fase1_lexico.md](fase1_lexico.md) | `compiler/f1_lexical/` | Hecha (JSON y XSD) |
| 2. Análisis sintáctico | [fase2_sintactico.md](fase2_sintactico.md) | `compiler/f2_syntactic/` | Hecha (JSON y XSD) |
| 3. Análisis semántico | [fase3_semantico.md](fase3_semantico.md) | `compiler/f3_semantic/` | Hecha (JSON y XSD) |
| 4. Autómata ponderado | [fase4_dpda.md](fase4_dpda.md) | `compiler/f4_dpda/` | Hecha (JSON y XSD) |
| 5. Generación de código C/Rust | [fase5_7_xsd.md](fase5_7_xsd.md) (XSD) | `compiler/f5_emitter/` | Hecha en JSON (rama `extend/fs5-7`) y en XSD |
| 6. Validación en tiempo real | [fase5_7_xsd.md](fase5_7_xsd.md) (XSD) | `compiler/f6_runtime/` | Hecha en JSON y XSD; sin medición de memoria pico ni ciclos |
| 7. Aplicación web | [fase5_7_xsd.md](fase5_7_xsd.md) (XSD) | `api/`, `frontend/` | Parcial: API REST, WebSocket, banco de pruebas y pestañas; sin despliegue en la nube |

## Dos modos, un mismo pipeline

| | Modo `json` | Modo `xsd` |
|---|---|---|
| Esquema | JSON Schema (Draft 2020-12, subconjunto) | XML Schema 1.0 (subconjunto) |
| Payload | JSON | XML |
| Archivos de cada fase | `lexer.py`, `parser_ll1.py`, `semantic.py`, `dpda_builder.py`… | los mismos con sufijo `_xsd` |

Los archivos del modo XSD llevan el sufijo `_xsd` y viven junto a los de JSON, en la misma carpeta de fase. Los archivos de JSON no se modifican. Solo `api/services/pipeline.py` despacha por modo.

## Flujo de datos

```mermaid
flowchart LR
    S[Esquema] --> F1[Fase 1<br/>Léxico<br/>AFD + Maximal Munch]
    F1 -->|tokens| F2[Fase 2<br/>Sintáctico<br/>LL1 → CST → AST]
    F2 -->|AST| F3[Fase 3<br/>Semántico<br/>meta-esquema, símbolos,<br/>ciclos, Tier A/B/C]
    F3 -->|IR| F4[Fase 4<br/>DPDA ponderado<br/>construir, minimizar]
    P[Payload] --> L[Léxico del payload<br/>mismo AFD] --> SIM[Simulador DPDA]
    F4 --> SIM
    SIM --> R[accepted, peso tropical,<br/>stage, mensaje]
```

El **esquema** pasa por las cuatro fases. El **payload** solo pasa por el análisis léxico (con los mismos AFD) y por la simulación del DPDA, sin construir AST. El DPDA se cachea por texto de esquema (`lru_cache`).

La respuesta de validación indica en `stage` dónde terminó el proceso: `schema` (el esquema no compila), `lexical` (token inválido en el payload) o `dpda` (veredicto del autómata). Un payload se acepta solo si el DPDA lo acepta con **peso tropical 0**.

## API REST

| Método y ruta | Función |
|---|---|
| `POST /api/analyze` | Fases 1 a 4 del esquema. Cuerpo: `{"mode": "json" \| "xsd", "schema_text": "..."}`. |
| `POST /api/validate-payload` | Valida un payload. Cuerpo: `{"mode", "schema_text", "payload_text"}`. |
| `GET /api/test-suites` | Catálogo de casos de prueba (requiere MongoDB). |
| `GET /api/health` | Estado del servicio y de la base de datos. |

## Estructura del repositorio

```text
schema_compiler/
├── api/                      server.py, models.py, services/pipeline*.py, repositories/
├── compiler/
│   ├── f1_lexical/           afd.py, lexer.py, streaming_lexer.py, lexer_xsd.py, streaming_lexer_xsd.py
│   ├── f2_syntactic/         ll1_table.py, parser_ll1.py, ast_builder.py, syntatic_report.py (+ _xsd)
│   ├── f3_semantic/          semantic.py, semantic_report.py, semantic_xsd.py, semantic_report_xsd.py
│   └── f4_dpda/              dpda_model.py, dpda_builder.py, dpda_optimizer.py, dpda_simulator.py,
│                             regex_afd.py, dpda_lowering.py, automaton_report.py (+ _xsd)
├── config/                   json_lexer.json (AFD de unión de JSON),
│                             xsd_lexer_contenido.json y xsd_lexer_etiqueta.json (AFD de XML)
├── grammar/                  json_ll1.bnf, xml_ll1.bnf
└── scripts/                  build_afd_lexer.py, build_afd_lexer_xsd.py, conversor_afd.py, seed_test_suits.py
UTILS/                        AFD individuales, tablas de transición (.tex), GLC y ejemplos
frontend/                     Vue 3 + Vite
docs/                         esta documentación
```

## Ejecución local

```powershell
cd schema_compiler; .\.venv\Scripts\python.exe -m uvicorn api.server:app --reload --port 8000
```

```powershell
cd frontend; npm run dev
```

Frontend en `http://localhost:5173`, backend en `http://localhost:8000`. Para el catálogo de suites hace falta `MONGODB_URI` en `schema_compiler/.env`.

## Ejemplos de referencia usados en estos documentos

Los datos concretos (conteos de tokens, pasos de derivación, máscaras, estados) salen de ejecutar el pipeline real sobre:

- **JSON:** el esquema "Contrato de servicios" (`contract_id`, `amount`, `currency`, `active`).
- **XSD:** el esquema `libro.xsd` (`titulo`, `paginas`, `autor` 1..3, `choice` isbn/issn con `pattern`, atributos `codigo` y `estado` obligatorios).

## Limitaciones conocidas

- **XSD no soporta** `extension`, `simpleContent`, `mixed`, `union`, `list` ni atributos globales. Los espacios de nombres se comparan solo por nombre local.
- **Modelos de contenido XSD ambiguos** (violación de la regla UPA) se rechazan en la fase 4. La expansión de `minOccurs`/`maxOccurs` está limitada a 512 posiciones.
- **Despliegue en la nube y medición de memoria pico y ciclos por byte:** pendientes. El soporte de XSD en las fases 5 a 7 y sus límites están en [fase5_7_xsd.md](fase5_7_xsd.md).
