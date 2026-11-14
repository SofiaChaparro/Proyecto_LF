<script setup>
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
      { text: '  "notes": "Pago pendiente" ' },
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
  { line: 1, type: 'Llave de apertura', value: '{', state: 'ok' },
  { line: 2, type: 'Cadena', value: '"contract_id"', state: 'ok' },
  { line: 2, type: 'Dos puntos', value: ':', state: 'ok' },
  { line: 2, type: 'Cadena', value: '"CTR-2026-0042"', state: 'ok' },
  { line: 2, type: 'Coma', value: ',', state: 'ok' },
  { line: 3, type: 'Cadena', value: '"amount"', state: 'ok' },
  { line: 3, type: 'Dos puntos', value: ':', state: 'ok' },
  { line: 3, type: 'Número', value: '12500.50', state: 'ok' },
  { line: 3, type: 'Coma', value: ',', state: 'ok' },
  { line: 4, type: 'Cadena', value: '"currency"', state: 'ok' },
  { line: 4, type: 'Dos puntos', value: ':', state: 'ok' },
  { line: 4, type: 'Cadena', value: '"USD"', state: 'ok' },
  { line: 4, type: 'Coma', value: ',', state: 'ok' },
  { line: 5, type: 'Cadena', value: '"active"', state: 'ok' },
  { line: 5, type: 'Dos puntos', value: ':', state: 'ok' },
  { line: 5, type: 'Error léxico', value: 'tru', state: 'error' },
  { line: 5, type: 'Coma', value: ',', state: 'ok' },
  { line: 6, type: 'Cadena', value: '"email"', state: 'ok' },
  { line: 6, type: 'Dos puntos', value: ':', state: 'ok' },
  { line: 6, type: 'Cadena', value: '"ops@example.com"', state: 'ok' },
  { line: 6, type: 'Coma', value: ',', state: 'ok' },
  { line: 7, type: 'Cadena', value: '"retries"', state: 'ok' },
  { line: 7, type: 'Dos puntos', value: ':', state: 'ok' },
  { line: 7, type: 'Error léxico', value: '03', state: 'error' },
  { line: 7, type: 'Coma', value: ',', state: 'ok' },
  { line: 8, type: 'Cadena', value: '"notes"', state: 'ok' },
  { line: 8, type: 'Dos puntos', value: ':', state: 'ok' },
  { line: 8, type: 'Cadena', value: '"Pago pendiente"', state: 'ok' },
  { line: 8, type: 'Error léxico', value: '%', state: 'error' },
  { line: 8, type: 'Coma', value: ',', state: 'ok' },
  { line: 9, type: 'Cadena', value: '"version"', state: 'ok' },
  { line: 9, type: 'Dos puntos', value: ':', state: 'ok' },
  { line: 9, type: 'Cadena', value: '"1.0"', state: 'ok' },
  { line: 10, type: 'Llave de cierre', value: '}', state: 'ok' },
  { line: 10, type: 'Fin de entrada', value: 'EOF', state: 'ok' }
]

const tokenCount = tokens.length
const errorTokenCount = tokens.filter((token) => token.state === 'error').length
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
            <p class="card-subtitle">Correspondencia entre posición, tipo y valor.</p>
          </div>
          <span class="card-count">
            {{ tokenCount }} tokens
            <span class="card-count__separator" aria-hidden="true">·</span>
            {{ errorTokenCount }} con error
          </span>
        </header>

        <div class="token-scroll" tabindex="0">
          <table class="token-table">
            <caption class="sr-only">
              Tokens emitidos durante el análisis léxico de ejemplo
            </caption>
            <thead>
              <tr>
                <th scope="col">Línea</th>
                <th scope="col">Tipo</th>
                <th scope="col">Valor</th>
                <th scope="col">Estado</th>
              </tr>
            </thead>
            <tbody>
              <tr
                v-for="(token, index) in tokens"
                :key="`${token.line}-${index}`"
                :class="{ 'token-row--error': token.state === 'error' }"
              >
                <td class="token-line">{{ token.line }}</td>
                <td>{{ token.type }}</td>
                <td><code class="token-value">{{ token.value }}</code></td>
                <td>
                  <span
                    class="token-status"
                    :class="
                      token.state === 'error' ? 'token-status--error' : 'token-status--ok'
                    "
                  >
                    {{ token.state === 'error' ? 'Error' : 'Válido' }}
                  </span>
                </td>
              </tr>
            </tbody>
          </table>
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
  background-color: var(--color-error-bg);
  border-color: var(--color-error-border);
  color: var(--color-error);
}

.card-count__separator {
  color: var(--color-text-muted);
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

.token-scroll {
  flex: 1;
  max-height: 420px;
  overflow: auto;
  scrollbar-width: thin;
  scrollbar-color: var(--color-border-strong) transparent;
}

.token-table {
  width: 100%;
  min-width: 500px;
  border-collapse: collapse;
  font-size: 0.76rem;
}

.token-table th {
  position: sticky;
  top: 0;
  z-index: 1;
  padding: 8px 12px;
  background-color: var(--color-surface-muted);
  border-bottom: 1px solid var(--color-border);
  color: var(--color-text-muted);
  font-size: 0.64rem;
  font-weight: 650;
  letter-spacing: 0.05em;
  text-align: left;
  text-transform: uppercase;
  white-space: nowrap;
}

.token-table td {
  padding: 6px 12px;
  border-bottom: 1px solid var(--color-border);
  color: var(--color-text-secondary);
  vertical-align: middle;
}

.token-table tbody tr:last-child td {
  border-bottom: 0;
}

.token-row--error {
  background-color: #fdf6f6;
}

.token-row--error td {
  color: var(--color-error-strong);
}

.token-line {
  width: 54px;
  font-family: var(--font-mono);
  font-size: 0.7rem;
  text-align: right;
}

.token-value {
  color: var(--color-text);
  font-family: var(--font-mono);
  font-size: 0.72rem;
  white-space: nowrap;
}

.token-row--error .token-value {
  color: var(--color-error-strong);
  font-weight: 650;
}

.token-status {
  display: inline-block;
  padding: 1px 6px;
  border: 1px solid var(--color-border);
  border-radius: 999px;
  font-size: 0.62rem;
  font-weight: 600;
  white-space: nowrap;
}

.token-status--ok {
  background-color: var(--color-surface-muted);
  color: var(--color-text-muted);
}

.token-status--error {
  background-color: var(--color-error-bg);
  border-color: var(--color-error-border);
  color: var(--color-error-strong);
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

  .token-scroll {
    max-height: 360px;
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
    font-size: 0.73rem;
  }

  .token-table {
    min-width: 0;
  }

  .token-table th,
  .token-table td {
    padding-right: 8px;
    padding-left: 8px;
  }

  .token-table th:nth-child(4),
  .token-table td:nth-child(4) {
    display: none;
  }

  .result-stack {
    padding: 12px;
  }

  .result-banner__tag {
    display: none;
  }
}
</style>
