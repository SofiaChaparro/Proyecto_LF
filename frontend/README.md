# Interfaz DPDA sobre JSON Schema y XSD

Interfaz construida con Vue 3, Composition API, `<script setup>` y Vite. Consume el backend de análisis en FastAPI para ejecutar la fase léxica y habilitar las pestañas según la respuesta.

## Requisitos

- Node.js 18 o superior
- npm 9 o superior
- Backend de FastAPI en ejecución (por defecto en `http://localhost:8000`)

## Ejecución local

```bash
cd frontend
npm install
npm run dev
```

La aplicación estará disponible en `http://localhost:5173`.

## Configuración de la API

La URL del backend se define con la variable de entorno `VITE_API_URL`. Si no se define, se usa `http://localhost:8000`.

```bash
cp .env.example .env
```

```env
VITE_API_URL=http://localhost:8000
```

El backend debe permitir el origen del frontend mediante `CORS_ORIGINS`. Para ejecutarlo en local:

```bash
uvicorn api.server:app --reload --port 8000
```

## Flujo de análisis

1. La pestaña `Esquema` inicia activa y el resto bloqueadas.
2. Al pulsar `Iniciar`, se envía `POST /api/analyze` con `{ "mode": "json", "schema_text": "<contenido>" }`.
3. La interfaz actualiza `unlockedTabs` con `unlocked_tabs` de la respuesta.
4. Si la fase léxica es válida, la pestaña `Análisis Léxico` se habilita y se abre automáticamente.
5. La pestaña `Análisis Léxico` muestra el esquema analizado, los tokens emitidos y el resultado real del backend.
6. El estado de la solicitud aparece junto al botón `Iniciar`; si `success` es `false`, se muestra `error.message`.

## Suites de prueba

La pestaña `Esquema` carga `GET /api/test-suites` al montarse. El catálogo se filtra por el modo activo (`JSON` o `XSD`) y permite buscar por nombre, slug o etiquetas.

1. Al seleccionar una suite se inyecta su `schema_text` en el editor, se sincroniza el modo con `suite.format` y se muestran sus metadatos y payloads enlazados.
2. La selección no ejecuta `POST /api/analyze` ni avanza de pestaña; el análisis sigue siendo una acción explícita con `Iniciar`.
3. Si se edita el esquema después de seleccionar una suite, la suite permanece vinculada y aparece el aviso `Esquema editado respecto al caso base`.
4. `Limpiar selección` desvincula la suite sin borrar el contenido del editor.
5. En `Valida payload contra el esquema`, la suite activa muestra sus payloads agrupados por `valid` e `invalid`. Al elegir uno se carga su `payload_text`, se muestra la expectativa y las notas, pero no se ejecuta `POST /api/validate-payload` automáticamente.
6. Si el catálogo no se puede cargar, el editor sigue disponible y aparece `Suites de prueba no disponibles` con la acción `Reintentar`.

## Estructura

```text
frontend/
├── index.html
├── package.json
├── vite.config.js
├── .env.example
├── README.md
└── src/
    ├── main.js
    ├── App.vue
    ├── api/
    │   └── analysisApi.js
    ├── constants/
    │   └── tabs.js
    ├── stores/
    │   └── analysisStore.js
    ├── utils/
    │   └── lexicalHighlights.js
    ├── styles/
    │   └── global.css
    └── components/
        ├── Header.vue
        ├── TabsContainer.vue
        ├── TabEsquema.vue
        ├── TabLexico.vue
        ├── TabSintactico.vue
        ├── TabSemantico.vue
        ├── TabPayload.vue
        ├── SchemaSuiteSelector.vue
        └── LinkedPayloadSelector.vue
```

## Alcance de esta versión

- `Esquema` permite editar el contenido y seleccionar el modo `JSON` o `XSD`.
- `Esquema` incluye un selector de suites de prueba con búsqueda, metadatos, etiquetas y estados de carga, error y reintento.
- El botón `Convertir a XSD` permanece deshabilitado.
- `Análisis Léxico` consume `lexical` del backend: tokens, errores, conteos y resaltado por posición.
- `Análisis Sintáctico` consume `syntactic` del backend: resumen LL(1), diagnóstico de errores, explorador CST/AST y traza del analizador predictivo.
- `Análisis Semántico` consume `semantic` del backend: validación de meta-esquema, clasificación Tier A/B/C, registros y máscaras, tabla de símbolos y resolución de `$ref` con ciclos.
- `Valida payload contra el esquema` consume `automaton` y valida payloads mediante `POST /api/validate-payload`: editor JSON, resultado del DPDA ponderado, métricas del autómata, AFDs compilados, tabla de transiciones y especificación DOT.
- `Valida payload contra el esquema` muestra los payloads enlazados de la suite activa, agrupados por clasificación y con su etapa esperada.

## Producción

```bash
npm run build
npm run preview
```
