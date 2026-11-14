# Interfaz DPDA sobre JSON Schema y XSD

Maqueta de interfaz construida con Vue 3, Composition API, `<script setup>` y Vite. No incluye lógica de análisis ni conexión con el backend.

## Requisitos

- Node.js 18 o superior
- npm 9 o superior

## Ejecución local

```bash
cd frontend
npm install
npm run dev
```

La aplicación estará disponible en `http://localhost:5173`.

Para generar una versión de producción:

```bash
npm run build
npm run preview
```

## Estructura

```text
frontend/
├── index.html
├── package.json
├── vite.config.js
├── README.md
└── src/
    ├── main.js
    ├── App.vue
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

- La pestaña `Esquema` está activa al iniciar y contiene un editor de texto editable.
- El modo `XSD` y el botón `Convertir a XSD` están deshabilitados.
- El botón `Iniciar` es clicable, pero no ejecuta ninguna acción.
- La pestaña `Análisis Léxico` contiene tres secciones estáticas de solo lectura con datos de ejemplo.
- Las pestañas `Análisis Sintáctico` y `Análisis Semántico` están deshabilitadas.
- La pestaña `Valida payload contra el esquema` muestra un contenedor reservado sin lógica.
