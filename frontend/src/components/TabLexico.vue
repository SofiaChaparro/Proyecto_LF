<script setup>
import { computed, ref, watch } from 'vue'
import { useAnalysisStore } from '../stores/analysisStore'
import { buildHighlightedLines } from '../utils/lexicalHighlights'

const { state } = useAnalysisStore()

const lexical = computed(() => state.analysisData?.lexical ?? null)
const tokens = computed(() => lexical.value?.preview_tokens ?? [])
const errors = computed(() => lexical.value?.errors ?? [])
const highlightedLines = computed(() =>
  buildHighlightedLines(state.analyzedSchemaText, errors.value)
)

const totalTokens = computed(() => lexical.value?.total_tokens ?? 0)
const significantTokens = computed(() => lexical.value?.significant_tokens ?? 0)
const errorCount = computed(() => lexical.value?.error_count ?? errors.value.length)
const isSuccess = computed(() => Boolean(lexical.value?.valid))
const hasAnalysis = computed(() => Boolean(lexical.value))

const errorPositions = computed(
  () => new Set(errors.value.map((error) => `${error.fila}:${error.col}`))
)

function isErrorToken(token) {
  return (
    token.token.toUpperCase().includes('ERROR') ||
    errorPositions.value.has(`${token.fila}:${token.col}`)
  )
}

const errorTokenCount = computed(() => tokens.value.filter(isErrorToken).length)
const activeTokenIndex = ref(null)

watch(tokens, () => {
  activeTokenIndex.value = null
})

function toggleToken(index) {
  activeTokenIndex.value = activeTokenIndex.value === index ? null : index
}

const resultTitle = computed(() =>
  isSuccess.value ? 'Análisis léxico válido' : 'Errores léxicos detectados'
)

const resultMessage = computed(() => {
  const phaseError = state.analysisData?.error

  if (phaseError?.phase === 'lexical') {
    return phaseError.message
  }

  if (isSuccess.value) {
    return `El autómata procesó ${totalTokens.value} tokens sin incidencias. La entrada puede continuar al análisis sintáctico.`
  }

  return 'El autómata rechazó la entrada. Corrige los fragmentos resaltados para continuar.'
})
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
      <span
        v-if="hasAnalysis"
        class="status-badge"
        :class="isSuccess ? 'status-badge--success' : 'status-badge--error'"
      >
        {{ isSuccess ? 'Análisis válido' : 'Con errores' }}
      </span>
    </header>

    <div class="lexical-grid">
      <section class="analysis-card analysis-card--wide" aria-labelledby="schema-errors-title">
        <header class="card-header">
          <div class="card-header__text">
            <h3 id="schema-errors-title" class="card-title">Esquema analizado</h3>
            <p class="card-subtitle">
              Contenido enviado al autómata con los errores léxicos resaltados.
            </p>
          </div>
          <span class="card-count" :class="{ 'card-count--error': errorCount > 0 }">
            {{ errorCount }} {{ errorCount === 1 ? 'error' : 'errores' }}
          </span>
        </header>

        <div
          class="code-view"
          role="region"
          aria-label="Esquema enviado con los errores léxicos resaltados"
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
            {{ totalTokens }} tokens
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
                'token-pill--error': isErrorToken(token)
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
                  <span v-if="token.repeticiones > 1" class="token-pill__repeats">
                    ×{{ token.repeticiones }}
                  </span>
                </span>
              </span>
            </button>

            <p v-if="tokens.length === 0" class="token-empty">
              No hay tokens para mostrar.
            </p>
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
            <p class="card-subtitle">Resultado de la fase léxica ejecutada.</p>
          </div>
        </header>

        <div class="result-stack">
          <div
            class="result-banner"
            :class="isSuccess ? 'result-banner--success' : 'result-banner--error'"
          >
            <div class="result-banner__header">
              <span
                class="status-dot"
                :class="isSuccess ? 'status-dot--success' : 'status-dot--error'"
                aria-hidden="true"
              ></span>
              <h4 class="result-banner__title">{{ resultTitle }}</h4>
              <span class="result-banner__tag">
                {{ isSuccess ? 'Sin incidencias' : `${errorCount} incidencias` }}
              </span>
            </div>
            <p class="result-banner__text">{{ resultMessage }}</p>
            <ul v-if="errors.length > 0" class="result-list">
              <li v-for="(error, index) in errors" :key="`${error.fila}-${error.col}-${index}`">
                <code>{{ error.lexema }}</code>
                {{ error.mensaje }} (línea {{ error.fila }}, columna {{ error.col }}).
              </li>
            </ul>
          </div>

          <dl class="result-stats">
            <div class="result-stat">
              <dt>Tokens totales</dt>
              <dd>{{ totalTokens }}</dd>
            </div>
            <div class="result-stat">
              <dt>Tokens significativos</dt>
              <dd>{{ significantTokens }}</dd>
            </div>
            <div class="result-stat">
              <dt>Errores léxicos</dt>
              <dd :class="{ 'result-stat__value--error': errorCount > 0 }">{{ errorCount }}</dd>
            </div>
          </dl>
        </div>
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

.status-badge {
  flex: 0 0 auto;
  padding: 3px 9px;
  border: 1px solid var(--color-border);
  border-radius: 999px;
  font-size: 0.67rem;
  font-weight: 600;
  letter-spacing: 0.03em;
  white-space: nowrap;
}

.status-badge--success {
  background-color: var(--color-success-bg);
  border-color: var(--color-success-border);
  color: var(--color-success);
}

.status-badge--error {
  background-color: #fef2f2;
  border-color: #fecaca;
  color: #dc2626;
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

.token-pill__repeats {
  flex: 0 0 auto;
  padding: 0 4px;
  background-color: #e2e8f0;
  border-radius: 4px;
  color: #475569;
  font-size: 0.62rem;
  font-weight: 600;
}

.token-empty {
  margin: 0;
  color: #64748b;
  font-size: 0.76rem;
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

.result-stats {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(110px, 1fr));
  gap: 10px;
  margin: 0;
}

.result-stat {
  padding: 10px 12px;
  background-color: var(--color-surface-muted);
  border: 1px solid var(--color-border);
  border-radius: 8px;
}

.result-stat dt {
  color: var(--color-text-muted);
  font-size: 0.64rem;
  font-weight: 600;
  letter-spacing: 0.04em;
  text-transform: uppercase;
}

.result-stat dd {
  margin: 4px 0 0;
  color: var(--color-text);
  font-family: var(--font-mono);
  font-size: 1.05rem;
  font-weight: 650;
}

.result-stat__value--error {
  color: #dc2626;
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
