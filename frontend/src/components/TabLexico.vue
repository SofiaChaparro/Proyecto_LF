<script setup>
import { ref } from 'vue'

const highlightedLines = [
  {
    number: 1,
    segments: [{ text: '{' }]
  },
  {
    number: 2,
    segments: [{ text: '  "contract_id": "CTR-2026-0042",' }]
  },
  {
    number: 3,
    segments: [{ text: '  "amount": 12500.50,' }]
  },
  {
    number: 4,
    segments: [{ text: '  "currency": "USD",' }]
  },
  {
    number: 5,
    segments: [
      { text: '  "active": ' },
      {
        text: 'tru',
        error: true,
        description: 'Literal booleano no reconocido en la línea 5'
      },
      { text: ',' }
    ]
  },
  {
    number: 6,
    segments: [{ text: '  "email": "ops@example.com",' }]
  },
  {
    number: 7,
    segments: [
      { text: '  "retries": ' },
      {
        text: '03',
        error: true,
        description: 'Número con cero inicial no permitido en la línea 7'
      },
      { text: ',' }
    ]
  },
  {
    number: 8,
    segments: [
      { text: '  "notes": "Pago pendiente por confirmar con el proveedor" ' },
      {
        text: '%',
        error: true,
        description: 'Carácter fuera del alfabeto de JSON en la línea 8'
      },
      { text: ',' }
    ]
  },
  {
    number: 9,
    segments: [{ text: '  "version": "1.0"' }]
  },
  {
    number: 10,
    segments: [{ text: '}' }]
  }
]

const tokens = [
  { token: '{', lexema: '{', fila: 1, col: 1 },
  { token: 'STRING', lexema: '"contract_id"', fila: 2, col: 3 },
  { token: ':', lexema: ':', fila: 2, col: 16 },
  { token: 'STRING', lexema: '"CTR-2026-0042"', fila: 2, col: 18 },
  { token: ',', lexema: ',', fila: 2, col: 33 },
  { token: 'STRING', lexema: '"amount"', fila: 3, col: 3 },
  { token: ':', lexema: ':', fila: 3, col: 11 },
  { token: 'NUMBER', lexema: '12500.50', fila: 3, col: 13 },
  { token: ',', lexema: ',', fila: 3, col: 21 },
  { token: 'STRING', lexema: '"currency"', fila: 4, col: 3 },
  { token: ':', lexema: ':', fila: 4, col: 13 },
  { token: 'STRING', lexema: '"USD"', fila: 4, col: 15 },
  { token: ',', lexema: ',', fila: 4, col: 20 },
  { token: 'STRING', lexema: '"active"', fila: 5, col: 3 },
  { token: ':', lexema: ':', fila: 5, col: 11 },
  { token: 'ERROR', lexema: 'tru', fila: 5, col: 13 },
  { token: ',', lexema: ',', fila: 5, col: 16 },
  { token: 'STRING', lexema: '"email"', fila: 6, col: 3 },
  { token: ':', lexema: ':', fila: 6, col: 10 },
  { token: 'STRING', lexema: '"ops@example.com"', fila: 6, col: 12 },
  { token: ',', lexema: ',', fila: 6, col: 29 },
  { token: 'STRING', lexema: '"retries"', fila: 7, col: 3 },
  { token: ':', lexema: ':', fila: 7, col: 12 },
  { token: 'ERROR', lexema: '03', fila: 7, col: 14 },
  { token: ',', lexema: ',', fila: 7, col: 16 },
  { token: 'STRING', lexema: '"notes"', fila: 8, col: 3 },
  { token: ':', lexema: ':', fila: 8, col: 10 },
  {
    token: 'STRING',
    lexema: '"Pago pendiente por confirmar con el proveedor"',
    fila: 8,
    col: 12
  },
  { token: 'ERROR', lexema: '%', fila: 8, col: 60 },
  { token: ',', lexema: ',', fila: 8, col: 61 },
  { token: 'STRING', lexema: '"version"', fila: 9, col: 3 },
  { token: ':', lexema: ':', fila: 9, col: 12 },
  { token: 'STRING', lexema: '"1.0"', fila: 9, col: 14 },
  { token: '}', lexema: '}', fila: 10, col: 1 },
  { token: 'EOF', lexema: 'EOF', fila: 10, col: 2 }
]

const tokenCount = tokens.length
const errorTokenCount = tokens.filter((token) => token.token === 'ERROR').length
const activeTokenIndex = ref(null)

function toggleToken(index) {
  activeTokenIndex.value = activeTokenIndex.value === index ? null : index
}
</script>

<template>
  <section class="lexical-view">
    <header class="view-heading">
      <div class="view-heading__text">
        <h2 class="view-title">Análisis Léxico</h2>
        <p class="view-description">
          El autómata finito determinista (AFD) recorre el texto de entrada y lo transforma en
          una secuencia de tokens. Es el primer filtro de seguridad del procesamiento.
        </p>
      </div>
      <span class="demo-badge">Vista de demostración</span>
    </header>

    <div class="lexical-grid">
      <section class="analysis-card analysis-card--wide" aria-labelledby="schema-errors-title">
        <header class="card-header">
          <div class="card-header__text">
            <h3 id="schema-errors-title" class="card-title">Esquema con errores</h3>
            <p class="card-subtitle">Fragmentos rechazados por el autómata durante el recorrido.</p>
          </div>
          <span class="card-count card-count--error">3 errores</span>
        </header>

        <div
          class="code-view"
          role="region"
          aria-label="Esquema de ejemplo con los errores léxicos resaltados"
          tabindex="0"
        >
          <div v-for="line in highlightedLines" :key="line.number" class="code-line">
            <span class="code-line__number" aria-hidden="true">{{ line.number }}</span>
            <code class="code-line__content"><span
              v-for="(segment, index) in line.segments"
              :key="`${line.number}-${index}`"
              class="code-token"
              :class="{ 'code-token--error': segment.error }"
              :title="segment.error ? segment.description : undefined"
            >{{ segment.text }}</span></code>
          </div>
        </div>

        <footer class="card-footer">
          <span class="legend-swatch" aria-hidden="true"></span>
          <span>Resaltado: fragmento con error léxico</span>
        </footer>
      </section>

      <section class="analysis-card token-card" aria-labelledby="tokens-title">
        <header class="card-header">
          <div class="card-header__text">
            <h3 id="tokens-title" class="card-title">Tokens emitidos</h3>
            <p class="card-subtitle">
              Selecciona una píldora para inspeccionar su lexema y su posición.
            </p>
          </div>
          <span class="card-count">
            {{ tokenCount }} tokens
            <span class="card-count__separator" aria-hidden="true">·</span>
            <span class="card-count__error">{{ errorTokenCount }} con error</span>
          </span>
        </header>

        <div class="token-inspector">
          <div class="token-inspector__bar">
            <span class="token-inspector__title">Inspector léxico</span>
            <span class="token-inspector__hint">Un token activo a la vez</span>
          </div>

          <div class="token-pills" role="group" aria-label="Tokens emitidos">
            <button
              v-for="(token, index) in tokens"
              :key="`${token.fila}-${token.col}-${index}`"
              class="token-pill"
              :class="{
                'token-pill--active': activeTokenIndex === index,
                'token-pill--error': token.token === 'ERROR'
              }"
              type="button"
              :aria-expanded="activeTokenIndex === index"
              :aria-label="`${token.token}, lexema ${token.lexema}, línea ${token.fila}, columna ${token.col}`"
              @click="toggleToken(index)"
            >
              <span class="token-pill__name">{{ token.token }}</span>
              <span class="token-pill__details" aria-hidden="true">
                <span class="token-pill__details-inner">
                  <span class="token-pill__divider">|</span>
                  <span class="token-pill__lexeme" :title="token.lexema">
                    {{ token.lexema }}
                  </span>
                  <span class="token-pill__meta">[{{ token.fila }}:{{ token.col }}]</span>
                </span>
              </span>
            </button>
          </div>

          <div class="token-inspector__footer">
            <span>Selección única. Vuelve a pulsar un token para colapsarlo.</span>
            <span class="token-inspector__active" aria-live="polite">
              {{
                activeTokenIndex === null
                  ? 'Ningún token activo'
                  : `Token activo: ${tokens[activeTokenIndex].token}`
              }}
            </span>
          </div>
        </div>
      </section>

      <section class="analysis-card result-card" aria-labelledby="result-title">
        <header class="card-header">
          <div class="card-header__text">
            <h3 id="result-title" class="card-title">Mensaje de resultado</h3>
            <p class="card-subtitle">Estados de referencia del análisis léxico.</p>
          </div>
        </header>

        <div class="result-stack">
          <div class="result-banner result-banner--error">
            <div class="result-banner__header">
              <span class="status-dot status-dot--error" aria-hidden="true"></span>
              <h4 class="result-banner__title">Error léxico detectado</h4>
              <span class="result-banner__tag">3 incidencias</span>
            </div>
            <p class="result-banner__text">
              El AFD rechazó la entrada en las líneas 5, 7 y 8. La secuencia de tokens no es
              válida para continuar con el análisis sintáctico.
            </p>
            <ul class="result-list">
              <li><code>tru</code> no es un literal booleano válido (línea 5).</li>
              <li><code>03</code> contiene un cero inicial no permitido (línea 7).</li>
              <li><code>%</code> no pertenece al alfabeto de JSON (línea 8).</li>
            </ul>
          </div>

          <div class="result-banner result-banner--success">
            <div class="result-banner__header">
              <span class="status-dot status-dot--success" aria-hidden="true"></span>
              <h4 class="result-banner__title">Ejecución sin errores</h4>
              <span class="result-banner__tag">Ejemplo de éxito</span>
            </div>
            <p class="result-banner__text">
              Una entrada válida produciría {{ tokenCount }} tokens y permitiría continuar hacia
              el análisis sintáctico con cero incidencias léxicas.
            </p>
          </div>
        </div>

        <p class="demo-note">
          Los datos mostrados son estáticos. Esta vista no ejecuta ningún análisis real.
        </p>
      </section>
    </div>
  </section>
</template>

<style scoped>
.lexical-view {
  display: flex;
  flex-direction: column;
  gap: 20px;
}

.view-heading {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 20px;
}

.view-heading__text {
  min-width: 0;
}

.view-title {
  margin: 0;
  font-size: 1.15rem;
  font-weight: 650;
  letter-spacing: -0.01em;
}

.view-description {
  max-width: 720px;
  margin: 5px 0 0;
  color: var(--color-text-secondary);
  font-size: 0.83rem;
}

.demo-badge {
  flex: 0 0 auto;
  padding: 3px 9px;
  background-color: var(--color-surface-muted);
  border: 1px solid var(--color-border);
  border-radius: 999px;
  color: var(--color-text-muted);
  font-size: 0.67rem;
  font-weight: 600;
  letter-spacing: 0.03em;
  white-space: nowrap;
}

.lexical-grid {
  display: grid;
  grid-template-columns: minmax(0, 1.35fr) minmax(300px, 0.9fr);
  gap: 18px;
  align-items: stretch;
}

.analysis-card {
  display: flex;
  min-width: 0;
  flex-direction: column;
  overflow: hidden;
  background-color: var(--color-surface);
  border: 1px solid var(--color-border);
  border-radius: var(--radius-md);
}

.analysis-card--wide {
  grid-column: 1 / -1;
}

.card-header {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 14px;
  padding: 14px 16px;
  background-color: var(--color-surface-muted);
  border-bottom: 1px solid var(--color-border);
}

.card-header__text {
  min-width: 0;
}

.card-title {
  margin: 0;
  font-size: 0.9rem;
  font-weight: 650;
}

.card-subtitle {
  margin: 2px 0 0;
  color: var(--color-text-muted);
  font-size: 0.74rem;
}

.card-count {
  flex: 0 0 auto;
  padding: 2px 7px;
  background-color: var(--color-surface);
  border: 1px solid var(--color-border);
  border-radius: 999px;
  color: var(--color-text-secondary);
  font-family: var(--font-mono);
  font-size: 0.64rem;
  white-space: nowrap;
}

.card-count--error {
  background-color: #fef2f2;
  border-color: #fecaca;
  color: #dc2626;
}

.card-count__separator {
  color: var(--color-text-muted);
}

.card-count__error {
  display: inline-block;
  padding: 0 5px;
  background-color: #fef2f2;
  border-radius: 4px;
  color: #dc2626;
  font-weight: 600;
}

.code-view {
  flex: 1;
  overflow: auto;
  padding: 14px 0;
  background-color: #fbfcfd;
  font-family: var(--font-mono);
  font-size: 0.8rem;
  line-height: 1.75;
}

.code-line {
  display: flex;
  min-width: max-content;
  padding-right: 18px;
}

.code-line__number {
  flex: 0 0 42px;
  padding-right: 13px;
  color: var(--color-text-muted);
  text-align: right;
  user-select: none;
}

.code-line__content {
  padding-left: 14px;
  border-left: 1px solid var(--color-border);
  color: #2b3742;
  font-family: inherit;
  white-space: pre;
}

.code-token--error {
  padding: 0 2px;
  background-color: var(--color-error-bg);
  border-bottom: 2px solid var(--color-error);
  border-radius: 2px 2px 0 0;
  color: var(--color-error-strong);
  font-weight: 650;
}

.card-footer {
  display: flex;
  align-items: center;
  gap: 8px;
  padding: 9px 16px;
  background-color: var(--color-surface-muted);
  border-top: 1px solid var(--color-border);
  color: var(--color-text-muted);
  font-size: 0.7rem;
}

.legend-swatch {
  display: inline-block;
  width: 16px;
  height: 9px;
  background-color: var(--color-error-bg);
  border-bottom: 2px solid var(--color-error);
  border-radius: 1px;
}

.token-inspector {
  display: flex;
  flex: 1;
  flex-direction: column;
  margin: 16px;
  overflow: hidden;
  background-color: #f8fafc;
  border: 1px solid #e2e8f0;
  border-radius: 8px;
}

.token-inspector__bar {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  padding: 9px 14px;
  background-color: #f8fafc;
  border-bottom: 1px solid #e2e8f0;
}

.token-inspector__title {
  color: #64748b;
  font-family: var(--font-mono);
  font-size: 0.66rem;
  font-weight: 650;
  letter-spacing: 0.08em;
  text-transform: uppercase;
}

.token-inspector__hint {
  color: #64748b;
  font-size: 0.66rem;
  white-space: nowrap;
}

.token-pills {
  display: flex;
  flex: 1;
  flex-wrap: wrap;
  align-items: center;
  align-content: flex-start;
  gap: 6px;
  min-height: 160px;
  padding: 16px 14px;
}

.token-pill {
  display: inline-flex;
  align-items: center;
  max-width: 100%;
  padding: 4px 9px;
  background-color: #ffffff;
  border: 1px solid #cbd5e1;
  border-radius: 999px;
  color: #1e293b;
  font-family: var(--font-mono);
  font-size: 0.71rem;
  line-height: 1.45;
  white-space: nowrap;
  transition:
    background-color 220ms cubic-bezier(0.4, 0, 0.2, 1),
    border-color 220ms cubic-bezier(0.4, 0, 0.2, 1),
    color 220ms cubic-bezier(0.4, 0, 0.2, 1);
}

.token-pill:hover:not(.token-pill--active):not(.token-pill--error) {
  background-color: #ffffff;
  border-color: #94a3b8;
  color: #1e293b;
}

.token-pill:focus-visible {
  outline: 2px solid #3b82f6;
  outline-offset: 2px;
}

.token-pill--error {
  background-color: #fef2f2;
  border-color: #fca5a5;
  color: #b91c1c;
}

.token-pill--error .token-pill__name {
  color: #b91c1c;
}

.token-pill--active {
  background-color: #eff6ff;
  border-color: #3b82f6;
  box-shadow: none;
}

.token-pill__name {
  flex: 0 0 auto;
  font-weight: 650;
  letter-spacing: 0.02em;
}

.token-pill--active .token-pill__name {
  color: #1d4ed8;
}

.token-pill__details {
  display: grid;
  grid-template-columns: minmax(0, 0fr);
  min-width: 0;
  opacity: 0;
  transition:
    grid-template-columns 220ms cubic-bezier(0.4, 0, 0.2, 1),
    opacity 160ms cubic-bezier(0.4, 0, 0.2, 1),
    margin-left 220ms cubic-bezier(0.4, 0, 0.2, 1);
}

.token-pill--active .token-pill__details {
  grid-template-columns: minmax(0, 1fr);
  margin-left: 7px;
  opacity: 1;
}

.token-pill__details-inner {
  display: flex;
  align-items: center;
  gap: 6px;
  min-width: 0;
  overflow: hidden;
  white-space: nowrap;
}

.token-pill__divider {
  color: #cbd5e1;
}

.token-pill__lexeme {
  display: inline-block;
  flex: 0 1 auto;
  min-width: 0;
  max-width: min(400px, 30ch);
  overflow: hidden;
  color: #334155;
  text-overflow: ellipsis;
  vertical-align: bottom;
  white-space: nowrap;
}

.token-pill__meta {
  flex: 0 0 auto;
  color: #334155;
  font-size: 0.66rem;
  opacity: 0.92;
}

.token-inspector__footer {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  padding: 8px 14px;
  border-top: 1px solid #e2e8f0;
  color: #64748b;
  font-size: 0.65rem;
}

.token-inspector__active {
  color: #64748b;
  white-space: nowrap;
}

.result-card {
  justify-content: flex-start;
}

.result-stack {
  display: flex;
  flex: 1;
  flex-direction: column;
  gap: 12px;
  padding: 16px;
}

.result-banner {
  padding: 14px 15px;
  border: 1px solid;
  border-radius: 8px;
}

.result-banner--error {
  background-color: var(--color-error-bg);
  border-color: var(--color-error-border);
}

.result-banner--success {
  background-color: var(--color-success-bg);
  border-color: var(--color-success-border);
}

.result-banner__header {
  display: flex;
  align-items: center;
  gap: 8px;
}

.status-dot {
  display: inline-block;
  flex: 0 0 8px;
  width: 8px;
  height: 8px;
  border-radius: 50%;
}

.status-dot--error {
  background-color: var(--color-error);
}

.status-dot--success {
  background-color: var(--color-success);
}

.result-banner__title {
  margin: 0;
  font-size: 0.82rem;
  font-weight: 650;
}

.result-banner--error .result-banner__title {
  color: var(--color-error-strong);
}

.result-banner--success .result-banner__title {
  color: var(--color-success);
}

.result-banner__tag {
  margin-left: auto;
  padding: 1px 6px;
  border: 1px solid currentColor;
  border-radius: 999px;
  font-size: 0.6rem;
  font-weight: 600;
  opacity: 0.75;
  white-space: nowrap;
}

.result-banner--error .result-banner__tag {
  color: var(--color-error);
}

.result-banner--success .result-banner__tag {
  color: var(--color-success);
}

.result-banner__text {
  margin: 8px 0 0;
  color: var(--color-text-secondary);
  font-size: 0.77rem;
}

.result-banner--error .result-banner__text {
  color: var(--color-error-strong);
}

.result-list {
  margin: 9px 0 0;
  padding-left: 18px;
  color: var(--color-error-strong);
  font-size: 0.75rem;
}

.result-list li + li {
  margin-top: 4px;
}

.result-list code {
  padding: 0 3px;
  background-color: rgba(255, 255, 255, 0.55);
  border-radius: 3px;
  font-family: var(--font-mono);
  font-size: 0.72rem;
  font-weight: 650;
}

.result-banner--success .result-banner__text {
  color: var(--color-success);
}

.demo-note {
  margin: 0;
  padding: 11px 16px;
  background-color: var(--color-surface-muted);
  border-top: 1px solid var(--color-border);
  color: var(--color-text-muted);
  font-size: 0.7rem;
}

@media (max-width: 980px) {
  .lexical-grid {
    grid-template-columns: minmax(0, 1fr);
  }

  .analysis-card--wide {
    grid-column: auto;
  }
}

@media (max-width: 640px) {
  .view-heading {
    flex-direction: column;
    gap: 10px;
  }

  .card-header {
    flex-direction: column;
    gap: 8px;
  }

  .card-count {
    align-self: flex-start;
  }

  .code-view {
    overflow-x: hidden;
    font-size: 0.73rem;
  }

  .code-line {
    min-width: 0;
  }

  .code-line__content {
    min-width: 0;
    overflow-wrap: anywhere;
    white-space: pre-wrap;
  }

  .token-inspector {
    margin: 12px;
  }

  .token-inspector__hint {
    display: none;
  }

  .token-pill {
    font-size: 0.68rem;
  }

  .token-pill--active {
    flex: 1 1 100%;
    flex-wrap: wrap;
    align-items: flex-start;
    row-gap: 4px;
    white-space: normal;
  }

  .token-pill--active .token-pill__details {
    grid-template-columns: minmax(0, 1fr);
    width: 100%;
    margin-top: 2px;
    margin-left: 0;
  }

  .token-pill--active .token-pill__details-inner {
    flex-wrap: wrap;
    row-gap: 4px;
    white-space: normal;
  }

  .token-pill__lexeme {
    max-width: min(240px, 30ch);
  }

  .token-pill__meta {
    margin-left: auto;
  }

  .token-inspector__footer {
    align-items: flex-start;
    flex-direction: column;
    gap: 3px;
  }

  .token-inspector__active {
    white-space: normal;
  }

  .result-stack {
    padding: 12px;
  }

  .result-banner__tag {
    display: none;
  }
}
</style>
