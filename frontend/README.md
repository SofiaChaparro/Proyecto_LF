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
        └── TabPayload.vue
```

## Alcance de esta versión

- `Esquema` permite editar el contenido y seleccionar el modo `JSON` o `XSD`.
- El botón `Convertir a XSD` permanece deshabilitado.
- `Análisis Léxico` consume `lexical` del backend: tokens, errores, conteos y resaltado por posición.
- `Análisis Sintáctico` consume `syntactic` del backend: resumen LL(1), diagnóstico de errores, explorador CST/AST y traza del analizador predictivo.
- `Análisis Semántico` consume `semantic` del backend: validación de meta-esquema, clasificación Tier A/B/C, registros y máscaras, tabla de símbolos y resolución de `$ref` con ciclos.
- `Valida payload contra el esquema` consume `automaton` y valida payloads mediante `POST /api/validate-payload`: editor JSON, resultado del DPDA ponderado, métricas del autómata, AFDs compilados, tabla de transiciones y especificación DOT.

## Producción

```bash
npm run build
npm run preview
```
