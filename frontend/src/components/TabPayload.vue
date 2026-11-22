<script setup>
import { computed, onBeforeUnmount, ref, watch } from 'vue'
import { instance as vizInstance } from '@viz-js/viz'
import { validatePayload } from '../api/analysisApi'
import LinkedPayloadSelector from './LinkedPayloadSelector.vue'
import { useAnalysisStore } from '../stores/analysisStore'

const { state } = useAnalysisStore()

const isXsd = computed(() => state.mode === 'xsd')
const payloadKind = computed(() => (isXsd.value ? 'XML' : 'JSON'))

const SAMPLE_PAYLOAD = `{
  "contract_id": "CTR-2026-001",
  "amount": 1250.5,
  "currency": "USD",
  "active": true
}`

const payloadText = ref(SAMPLE_PAYLOAD)
const selectedPayloadSlug = ref('')
const isValidating = ref(false)
const result = ref(null)
const requestError = ref('')
const formatNotice = ref('')
const activeView = ref('transitions')
const copyState = ref('idle')
const graphContainer = ref(null)
const graphSvg = ref('')
const graphLoading = ref(false)
const graphScale = ref(1)
const graphTranslate = ref({ x: 0, y: 0 })
const isPanning = ref(false)
const panStart = ref({ x: 0, y: 0 })
const graphError = ref('')

let copyTimer = null
let vizPromise = null
let renderToken = 0

const MAX_GRAPH_NODES = 600

async function getViz() {
  if (!vizPromise) {
    vizPromise = vizInstance().catch((error) => {
      vizPromise = null
      throw error
    })
  }
  return vizPromise
}

async function renderGraph() {
  const token = ++renderToken
  graphError.value = ''

  const dot = automaton.value?.dot
  if (!dot || typeof dot !== 'string') {
    graphSvg.value = ''
    graphLoading.value = false
    return
  }

  const nodeCount = automaton.value?.graph?.nodes?.length ?? 0
  if (nodeCount > MAX_GRAPH_NODES) {
    graphSvg.value = ''
    graphLoading.value = false
    graphError.value =
      `El autómata tiene ${nodeCount} nodos (límite ${MAX_GRAPH_NODES}). ` +
      'Se muestra el código DOT en texto plano para no bloquear la vista.'
    return
  }

  graphLoading.value = true
  resetGraphView()
  try {
    const viz = await getViz()
    if (token !== renderToken) {
      return
    }
    const svg = viz.renderString(dot, { format: 'svg' })
    graphSvg.value = typeof svg === 'string' ? svg : ''
  } catch (error) {
    if (token !== renderToken) {
      return
    }
    graphError.value =
      error instanceof Error ? error.message : 'No se pudo renderizar el diagrama.'
    graphSvg.value = ''
  } finally {
    if (token === renderToken) {
      graphLoading.value = false
    }
  }
}

function resetGraphView() {
  graphScale.value = 1
  graphTranslate.value = { x: 0, y: 0 }
}

function onWheel(event) {
  const delta = event.deltaY > 0 ? -0.1 : 0.1
  graphScale.value = Math.min(3, Math.max(0.2, graphScale.value + delta))
}

function onPointerDown(event) {
  isPanning.value = true
  panStart.value = { x: event.clientX - graphTranslate.value.x, y: event.clientY - graphTranslate.value.y }
}

function onPointerMove(event) {
  if (!isPanning.value) {
    return
  }
  graphTranslate.value = {
    x: event.clientX - panStart.value.x,
    y: event.clientY - panStart.value.y
  }
}

function onPointerUp() {
  isPanning.value = false
}

const automaton = computed(() => state.analysisData?.automaton ?? null)
const hasAutomaton = computed(() => Boolean(automaton.value))
const metrics = computed(() => automaton.value?.metrics ?? null)
const nodes = computed(() => automaton.value?.graph?.nodes ?? [])
const edges = computed(() => automaton.value?.graph?.edges ?? [])
const compiledDfas = computed(() => automaton.value?.compiled_dfas ?? [])
const isDeterministic = computed(() => Boolean(automaton.value?.deterministic))

watch(() => automaton.value?.dot, renderGraph, { immediate: true })

const initialNode = computed(
  () => nodes.value.find((node) => node.is_initial) ?? null
)
const acceptNode = computed(
  () => nodes.value.find((node) => node.is_accept) ?? null
)

const compiledSchema = computed(
  () => state.analyzedSchemaText || state.schemaText
)

const hasLinkedPayloads = computed(
  () => (state.selectedSuite?.payloads?.length ?? 0) > 0
)

const payloadLines = computed(() => payloadText.value.split('\n').length)
const payloadChars = computed(() => payloadText.value.length)

const canValidate = computed(
  () => !isValidating.value && payloadText.value.trim().length > 0
)

const stageLabel = computed(() =>
  result.value?.stage ? result.value.stage.toUpperCase() : ''
)

const copyLabel = computed(() => {
  if (copyState.value === 'copied') {
    return 'Copiado'
  }

  if (copyState.value === 'error') {
    return 'No se pudo copiar'
  }

  return 'Copiar DOT'
})

// Comparte el payload actual con otras pestañas (p. ej. Comparación de rendimiento).
watch(
  payloadText,
  (value) => {
    state.lastPayloadText = value
  },
  { immediate: true }
)

watch(
  () => state.analyzedSchemaText,
  () => {
    result.value = null
    requestError.value = ''
    formatNotice.value = ''
  }
)

watch(
  () => state.selectedSuite?.slug,
  () => {
    selectedPayloadSlug.value = ''
    result.value = null
    requestError.value = ''
    formatNotice.value = ''
  }
)

function handlePayloadSelect(payload) {
  selectedPayloadSlug.value = payload.slug
  payloadText.value = payload.payload_text
  result.value = null
  requestError.value = ''
  formatNotice.value = ''
}

function formatPayload() {
  formatNotice.value = ''

  try {
    const parsed = JSON.parse(payloadText.value)
    payloadText.value = JSON.stringify(parsed, null, 2)
  } catch (error) {
    formatNotice.value =
      error instanceof Error ? `JSON inválido: ${error.message}` : 'JSON inválido.'
  }
}

function clearPayload() {
  payloadText.value = ''
  selectedPayloadSlug.value = ''
  result.value = null
  requestError.value = ''
  formatNotice.value = ''
}

async function handleValidate() {
  if (!canValidate.value) {
    return
  }

  isValidating.value = true
  requestError.value = ''
  formatNotice.value = ''
  result.value = null

  try {
    result.value = await validatePayload({
      mode: state.mode,
      schemaText: compiledSchema.value,
      payloadText: payloadText.value
    })
  } catch (error) {
    requestError.value =
      error instanceof Error ? error.message : 'No se pudo validar el payload.'
  } finally {
    isValidating.value = false
  }
}

async function copyDot() {
  if (!automaton.value?.dot) {
    return
  }

  try {
    await navigator.clipboard.writeText(automaton.value.dot)
    copyState.value = 'copied'
  } catch {
    copyState.value = 'error'
  }

  if (copyTimer) {
    clearTimeout(copyTimer)
  }

  copyTimer = setTimeout(() => {
    copyState.value = 'idle'
  }, 1800)
}

onBeforeUnmount(() => {
  renderToken += 1
  if (copyTimer) {
    clearTimeout(copyTimer)
  }
})
</script>

<template>
  <section class="payload-view">
    <header class="view-heading">
      <div class="view-heading__text">
        <h2 class="view-title">Valida payload contra el esquema</h2>
        <p class="view-description">
          Ejecuta el autómata de pila determinista sobre un documento {{ payloadKind }} y obtén su peso
          tropical, la etapa de evaluación y las violaciones acumuladas.
        </p>
      </div>
      <span class="status-badge status-badge--neutral">Validación en vivo</span>
    </header>

    <section class="analysis-card" aria-labelledby="payload-simulator-title">
      <header class="card-header">
        <div class="card-header__text">
          <h3 id="payload-simulator-title" class="card-title">
            Validar Payload {{ payloadKind }} contra el Esquema
          </h3>
          <p class="card-subtitle">
            Evaluación en una sola pasada O(n) sobre el DPDA ponderado.
          </p>
        </div>
        <span class="card-count">POST /api/validate-payload</span>
      </header>

      <div class="payload-grid">
        <div class="payload-column">
          <LinkedPayloadSelector
            v-if="hasLinkedPayloads"
            :selected-slug="selectedPayloadSlug"
            @select="handlePayloadSelect"
          />

          <div class="payload-editor">
            <div class="editor-bar">
              <div class="editor-file">
                <span class="editor-dot" aria-hidden="true"></span>
                <span class="editor-name">{{ isXsd ? 'payload.xml' : 'payload.json' }}</span>
              </div>
              <div class="editor-actions">
                <button
                  v-if="!isXsd"
                  class="panel-button"
                  type="button"
                  :disabled="!payloadText.trim()"
                  @click="formatPayload"
                >
                  Formatear JSON
                </button>
                <button
                  class="panel-button"
                  type="button"
                  :disabled="!payloadText && !result"
                  @click="clearPayload"
                >
                  Limpiar
                </button>
              </div>
            </div>

            <label class="sr-only" for="payload-input">Contenido del payload {{ payloadKind }}</label>
            <textarea
              id="payload-input"
              v-model="payloadText"
              class="payload-input"
              wrap="off"
              spellcheck="false"
              autocomplete="off"
              autocapitalize="off"
              :placeholder="isXsd ? '<raiz>\n  <elemento>valor</elemento>\n</raiz>' : '{\n  &quot;clave&quot;: &quot;valor&quot;\n}'"
            ></textarea>

            <p v-if="formatNotice" class="format-notice" role="status">
              {{ formatNotice }}
            </p>

            <div class="editor-footer">
              <span>{{ payloadLines }} líneas · {{ payloadChars }} caracteres</span>
              <span>Esquema {{ state.mode.toUpperCase() }}</span>
            </div>

            <div class="validate-row">
              <button
                class="button-primary"
                type="button"
                :disabled="!canValidate"
                :aria-busy="isValidating"
                @click="handleValidate"
              >
                <span v-if="isValidating" class="spinner" aria-hidden="true"></span>
                {{ isValidating ? 'Validando...' : 'Validar Payload' }}
              </button>
              <span class="validate-hint">
                Se utiliza el esquema analizado previamente.
              </span>
            </div>
          </div>
        </div>

        <div class="payload-result" aria-live="polite">
          <div v-if="requestError" class="result-banner result-banner--error">
            <div class="result-heading">
              <span class="result-icon result-icon--error" aria-hidden="true">
                <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.5" stroke-linecap="round" stroke-linejoin="round">
                  <path d="M18 6 6 18M6 6l12 12" />
                </svg>
              </span>
              <h4 class="result-title">No se pudo validar el payload</h4>
            </div>
            <p class="result-message">{{ requestError }}</p>
            <div class="result-badges">
              <span class="metric-badge metric-badge--error">Solicitud no completada</span>
            </div>
          </div>

          <div v-else-if="!result" class="result-empty">
            {{
              isValidating
                ? 'Ejecutando el autómata sobre el payload...'
                : `Ingresa un documento ${payloadKind} y presiona Validar Payload para ejecutar el autómata.`
            }}
          </div>

          <div
            v-else-if="result.accepted"
            class="result-banner result-banner--success"
          >
            <div class="result-heading">
              <span class="result-icon result-icon--success" aria-hidden="true">
                <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.5" stroke-linecap="round" stroke-linejoin="round">
                  <path d="M20 6 9 17l-5-5" />
                </svg>
              </span>
              <h4 class="result-title">Payload aceptado</h4>
            </div>
            <p class="result-message">{{ result.message }}</p>
            <div class="result-badges">
              <span class="metric-badge metric-badge--success">
                Peso Tropical: {{ result.tropical_weight }}
              </span>
              <span class="metric-badge metric-badge--info">
                Etapa: {{ stageLabel }}
              </span>
              <span class="metric-badge metric-badge--neutral">
                Tokens evaluados: {{ result.tokens_evaluated }}
              </span>
            </div>
          </div>

          <div v-else class="result-banner result-banner--error">
            <div class="result-heading">
              <span class="result-icon result-icon--error" aria-hidden="true">
                <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.5" stroke-linecap="round" stroke-linejoin="round">
                  <path d="M18 6 6 18M6 6l12 12" />
                </svg>
              </span>
              <h4 class="result-title">Payload rechazado</h4>
            </div>
            <p class="result-message">{{ result.message }}</p>
            <div class="result-badges">
              <span class="metric-badge metric-badge--error">
                Violaciones (Peso Tropical): {{ result.tropical_weight }}
              </span>
              <span class="metric-badge metric-badge--error">
                Etapa de fallo: {{ stageLabel }}
              </span>
              <span
                v-if="result.fila != null && result.col != null"
                class="metric-badge metric-badge--error"
              >
                Ubicación: Línea {{ result.fila }}, Col {{ result.col }}
              </span>
            </div>
          </div>
        </div>
      </div>

      <footer class="card-footer">
        <span>La validación reutiliza el DPDA compilado del esquema analizado.</span>
        <span>O(n)</span>
      </footer>
    </section>

    <section
      v-if="!hasAutomaton"
      class="analysis-card"
      aria-labelledby="automaton-missing-title"
    >
      <header class="card-header">
        <div class="card-header__text">
          <h3 id="automaton-missing-title" class="card-title">
            Autómata de Pila Determinista (DPDA Ponderado)
          </h3>
          <p class="card-subtitle">
            Construcción composicional, verificación de determinismo en δ y minimización por particiones.
          </p>
        </div>
        <span class="status-badge status-badge--neutral">Sin reporte</span>
      </header>
      <div class="empty-card__body">
        El backend no devolvió el reporte del autómata para este esquema.
      </div>
    </section>

    <template v-else>
      <section class="analysis-card" aria-labelledby="automaton-metrics-title">
        <header class="card-header">
          <div class="card-header__text">
            <h3 id="automaton-metrics-title" class="card-title">
              Autómata de Pila Determinista (DPDA Ponderado)
            </h3>
            <p class="card-subtitle">
              Construcción composicional, verificación de determinismo en δ y minimización por particiones.
            </p>
          </div>
          <span
            class="status-badge"
            :class="isDeterministic ? 'status-badge--success' : 'status-badge--error'"
          >
            {{ isDeterministic ? 'Determinismo Verificado (δ)' : 'Determinismo No Verificado' }}
          </span>
        </header>

        <dl class="metric-grid">
          <div class="metric">
            <dt>Estados (Original → Minimizado)</dt>
            <dd class="metric__value metric__value--mono">
              {{ metrics?.states_before_min ?? 0 }} → {{ metrics?.states_after_min ?? 0 }}
            </dd>
          </div>
          <div class="metric">
            <dt>Transiciones (Original → Minimizado)</dt>
            <dd class="metric__value metric__value--mono">
              {{ metrics?.transitions_before_min ?? 0 }} → {{ metrics?.transitions_after_min ?? 0 }}
            </dd>
          </div>
          <div class="metric">
            <dt>Estado Inicial / Aceptación</dt>
            <dd class="metric__value metric__value--mono">
              q{{ automaton?.initial_state ?? '—' }} → q{{ automaton?.accept_state ?? '—' }}
            </dd>
          </div>
          <div class="metric">
            <dt>AFDs Estáticos (pattern)</dt>
            <dd class="metric__value">{{ metrics?.pattern_dfas_count ?? 0 }}</dd>
          </div>
        </dl>

        <footer class="card-footer">
          <span>
            {{ nodes.length }} estados · {{ edges.length }} transiciones minimizadas
          </span>
          <span>DPDA</span>
        </footer>
      </section>

      <section
        v-if="compiledDfas.length > 0"
        class="analysis-card"
        aria-labelledby="dfa-title"
      >
        <header class="card-header">
          <div class="card-header__text">
            <h3 id="dfa-title" class="card-title">AFDs estáticos de patrones (Tier C)</h3>
            <p class="card-subtitle">
              Expresiones regulares compiladas a tablas de transición sin backtracking.
            </p>
          </div>
          <span class="card-count">{{ compiledDfas.length }} AFDs</span>
        </header>

        <div class="table-scroll table-scroll--short">
          <table class="data-table dfa-table">
            <caption class="sr-only">
              Autómatas finitos deterministas compilados para patrones
            </caption>
            <thead>
              <tr>
                <th scope="col">ID</th>
                <th scope="col">Patrón Regex</th>
                <th scope="col">Estados (|Q|)</th>
                <th scope="col">Clases ASCII (|Σ|)</th>
              </tr>
            </thead>
            <tbody>
              <tr v-for="dfa in compiledDfas" :key="dfa.id">
                <td class="dfa-id">#{{ dfa.id }}</td>
                <td><code class="pattern-code">{{ dfa.pattern }}</code></td>
                <td class="cell-number">{{ dfa.states }}</td>
                <td class="cell-number">{{ dfa.alphabet_classes }}</td>
              </tr>
            </tbody>
          </table>
        </div>

        <footer class="card-footer">
          <span>Tablas comprimidas sin retroceso.</span>
          <span>Tier C</span>
        </footer>
      </section>

      <section class="analysis-card" aria-labelledby="transition-title">
        <header class="card-header">
          <div class="card-header__text">
            <h3 id="transition-title" class="card-title">
              Tabla de transiciones (δ) y especificación DOT
            </h3>
            <p class="card-subtitle">
              Inspección de estados, operaciones de pila y predicados de guarda.
            </p>
          </div>

          <div class="segmented" role="group" aria-label="Vista del autómata">
            <button
              class="segmented__option"
              :class="{ 'segmented__option--active': activeView === 'transitions' }"
              type="button"
              :aria-pressed="activeView === 'transitions'"
              @click="activeView = 'transitions'"
            >
              Transiciones (δ)
            </button>
            <button
              class="segmented__option"
              :class="{ 'segmented__option--active': activeView === 'dot' }"
              type="button"
              :aria-pressed="activeView === 'dot'"
              @click="activeView = 'dot'"
            >
              Graphviz (DOT)
            </button>
          </div>
        </header>

        <template v-if="activeView === 'transitions'">
          <div class="panel">
            <div class="panel-bar">
              <div class="panel-bar__title">
                <span class="panel-title">Función de transición δ</span>
                <span class="panel-badge">DPDA</span>
              </div>
              <div class="state-summary">
                <span class="panel-counter">{{ nodes.length }} estados</span>
                <span
                  class="state-pill state-pill--initial"
                  :title="initialNode?.label ?? undefined"
                >
                  q{{ automaton?.initial_state ?? '—' }} · Inicial
                </span>
                <span
                  class="state-pill state-pill--accept"
                  :title="acceptNode?.label ?? undefined"
                >
                  q{{ automaton?.accept_state ?? '—' }} · Aceptación
                </span>
              </div>
            </div>

            <div class="table-scroll">
              <table class="data-table transition-table">
                <caption class="sr-only">
                  Transiciones del autómata de pila determinista
                </caption>
                <thead>
                  <tr>
                    <th scope="col">Origen</th>
                    <th scope="col">Token / Clave</th>
                    <th scope="col">Operación de Pila</th>
                    <th scope="col">Predicados</th>
                    <th scope="col">Destino</th>
                    <th scope="col">Peso</th>
                  </tr>
                </thead>
                <tbody>
                  <tr v-for="(edge, index) in edges" :key="`${edge.src}-${edge.dst}-${edge.token}-${index}`">
                    <td class="cell-state">q{{ edge.src }}</td>
                    <td>
                      <span class="token-badge">{{ edge.token }}</span>
                      <span v-if="edge.key_match" class="key-badge">
                        "{{ edge.key_match }}"
                      </span>
                    </td>
                    <td>
                      <span v-if="edge.stack_op !== 'NONE'" class="stack-badge">
                        {{ edge.stack_op }}
                        <template v-if="edge.stack_arg"> {{ edge.stack_arg }}</template>
                      </span>
                      <span v-else class="cell-muted">—</span>
                    </td>
                    <td>
                      <span v-if="(edge.predicates?.length ?? 0) > 0" class="predicate-list">
                        <span
                          v-for="predicate in edge.predicates ?? []"
                          :key="`${edge.src}-${edge.dst}-${predicate}`"
                          class="predicate-chip"
                        >
                          {{ predicate }}
                        </span>
                      </span>
                      <span v-else class="cell-muted">—</span>
                    </td>
                    <td class="cell-state">q{{ edge.dst }}</td>
                    <td>
                      <span
                        class="weight-badge"
                        :class="edge.base_weight === 0 ? 'weight-badge--ok' : 'weight-badge--warn'"
                      >
                        {{ edge.base_weight }}
                      </span>
                    </td>
                  </tr>
                  <tr v-if="edges.length === 0">
                    <td colspan="6" class="table-empty">
                      No hay transiciones registradas.
                    </td>
                  </tr>
                </tbody>
              </table>
            </div>

            <div class="panel-footer">
              <span>Cabecera fija · desplazamiento vertical</span>
              <span>{{ edges.length }} transiciones</span>
            </div>
          </div>
        </template>

        <template v-else>
          <div class="panel">
            <div class="panel-bar">
              <div class="panel-bar__title">
                <span class="panel-title">Graphviz DOT</span>
                <span class="panel-badge">SPEC</span>
              </div>
              <button class="panel-button" type="button" @click="copyDot">
                {{ copyLabel }}
              </button>
            </div>

            <div
              ref="graphContainer"
              class="graph-viewer"
              @wheel.prevent="onWheel"
              @pointerdown="onPointerDown"
              @pointermove="onPointerMove"
              @pointerup="onPointerUp"
              @pointerleave="onPointerUp"
            >
              <div v-if="graphLoading" class="graph-loading">Renderizando diagrama…</div>
              <div v-else-if="graphError" class="graph-error" role="alert">
                <p class="graph-error__message">{{ graphError }}</p>
                <pre class="dot-view" tabindex="0"><code>{{ automaton?.dot }}</code></pre>
              </div>
              <div
                v-else-if="graphSvg"
                class="graph-canvas"
                :style="{
                  transform: `translate(${graphTranslate.x}px, ${graphTranslate.y}px) scale(${graphScale})`
                }"
                v-html="graphSvg"
              ></div>
              <div v-else class="graph-empty">
                Compila un esquema para generar el diagrama del DPDA.
              </div>
            </div>

            <div class="graph-controls">
              <button class="panel-button" type="button" @click="resetGraphView">Ajustar vista</button>
              <span class="graph-hint">Rueda: zoom · Arrastrar: desplazar</span>
            </div>

            <details class="dot-source">
              <summary>Ver código fuente DOT</summary>
              <pre class="dot-view" tabindex="0"><code>{{ automaton.dot }}</code></pre>
            </details>

            <div class="panel-footer">
              <span>Especificación lista para renderizar con Graphviz.</span>
              <span>UTF-8</span>
            </div>
          </div>
        </template>

        <footer class="card-footer">
          <span>Determinismo verificado sobre el par (estado, token, clave).</span>
          <span>{{ isDeterministic ? 'δ determinista' : 'δ no determinista' }}</span>
        </footer>
      </section>
    </template>
  </section>
</template>

<style scoped>
.payload-view {
  display: flex;
  flex-direction: column;
  gap: 18px;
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

.analysis-card {
  display: flex;
  min-width: 0;
  flex-direction: column;
  overflow: hidden;
  background-color: #ffffff;
  border: 1px solid #e2e8f0;
  border-radius: 10px;
}

.card-header {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 14px;
  padding: 14px 16px;
  background-color: #f8fafc;
  border-bottom: 1px solid #e2e8f0;
}

.card-header__text {
  min-width: 0;
}

.card-title {
  margin: 0;
  color: #1e293b;
  font-size: 0.9rem;
  font-weight: 650;
}

.card-subtitle {
  margin: 2px 0 0;
  color: #64748b;
  font-size: 0.74rem;
}

.status-badge {
  flex: 0 0 auto;
  padding: 2px 9px;
  border: 1px solid #e2e8f0;
  border-radius: 999px;
  background-color: #f1f5f9;
  color: #475569;
  font-size: 0.64rem;
  font-weight: 650;
  letter-spacing: 0.02em;
  white-space: nowrap;
}

.status-badge--success {
  background-color: #ecfdf5;
  border-color: #a7f3d0;
  color: #047857;
}

.status-badge--error {
  background-color: #fef2f2;
  border-color: #fecaca;
  color: #991b1b;
}

.status-badge--neutral {
  background-color: #f1f5f9;
  border-color: #e2e8f0;
  color: #475569;
}

.card-count {
  flex: 0 0 auto;
  padding: 2px 7px;
  background-color: #ffffff;
  border: 1px solid #e2e8f0;
  border-radius: 999px;
  color: #475569;
  font-family: var(--font-mono);
  font-size: 0.63rem;
  white-space: nowrap;
}

.payload-grid {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 16px;
  padding: 16px;
}

.payload-column {
  display: flex;
  min-width: 0;
  flex-direction: column;
  gap: 10px;
}

.payload-editor {
  display: flex;
  flex: 1;
  min-width: 0;
  flex-direction: column;
  overflow: hidden;
  background-color: #f8fafc;
  border: 1px solid #e2e8f0;
  border-radius: 8px;
}

.editor-bar {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  padding: 9px 14px;
  background-color: #f8fafc;
  border-bottom: 1px solid #e2e8f0;
}

.editor-file {
  display: flex;
  align-items: center;
  gap: 7px;
  min-width: 0;
}

.editor-dot {
  display: inline-block;
  flex: 0 0 8px;
  width: 8px;
  height: 8px;
  background-color: #1e3a5f;
  border-radius: 50%;
}

.editor-name {
  color: #1e3a5f;
  font-family: var(--font-mono);
  font-size: 0.7rem;
  font-weight: 650;
}

.editor-actions {
  display: flex;
  flex: 0 0 auto;
  gap: 6px;
}

.panel-button {
  padding: 4px 9px;
  background-color: #ffffff;
  border: 1px solid #cbd5e1;
  border-radius: 5px;
  color: #475569;
  font-size: 0.67rem;
  font-weight: 600;
  white-space: nowrap;
  transition:
    border-color 120ms ease,
    color 120ms ease;
}

.panel-button:hover:not(:disabled) {
  border-color: #94a3b8;
  color: #1e293b;
}

.panel-button:disabled {
  opacity: 0.55;
  cursor: not-allowed;
}

.payload-input {
  flex: 1;
  min-height: 300px;
  padding: 14px;
  background-color: #ffffff;
  border: 0;
  color: #2b3742;
  font-family: var(--font-mono);
  font-size: 0.78rem;
  line-height: 1.65;
  outline: none;
  resize: vertical;
  tab-size: 2;
}

.payload-input:focus {
  box-shadow: inset 0 0 0 2px #bfdbfe;
}

.format-notice {
  margin: 0;
  padding: 8px 14px;
  background-color: #fef2f2;
  border-top: 1px solid #fecaca;
  color: #991b1b;
  font-size: 0.72rem;
  overflow-wrap: anywhere;
}

.editor-footer {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
  padding: 8px 14px;
  background-color: #f8fafc;
  border-top: 1px solid #e2e8f0;
  color: #64748b;
  font-size: 0.64rem;
}

.validate-row {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  padding: 12px 14px;
  background-color: #ffffff;
  border-top: 1px solid #e2e8f0;
}

.button-primary {
  display: inline-flex;
  flex: 0 0 auto;
  align-items: center;
  gap: 8px;
  padding: 8px 16px;
  background-color: #1e3a5f;
  border: 1px solid #1e3a5f;
  border-radius: 6px;
  color: #ffffff;
  font-size: 0.78rem;
  font-weight: 650;
  transition:
    background-color 120ms ease,
    border-color 120ms ease;
}

.button-primary:hover:not(:disabled) {
  background-color: #274961;
  border-color: #274961;
}

.button-primary:disabled {
  opacity: 0.55;
  cursor: not-allowed;
}

.spinner {
  display: inline-block;
  width: 13px;
  height: 13px;
  border: 2px solid rgba(255, 255, 255, 0.45);
  border-top-color: #ffffff;
  border-radius: 50%;
  animation: spin 0.7s linear infinite;
}

@keyframes spin {
  to {
    transform: rotate(360deg);
  }
}

.validate-hint {
  color: #64748b;
  font-size: 0.66rem;
  text-align: right;
}

.payload-result {
  display: flex;
  min-width: 0;
  flex-direction: column;
}

.result-empty {
  display: flex;
  flex: 1;
  align-items: center;
  justify-content: center;
  min-height: 300px;
  padding: 28px;
  background-color: #f8fafc;
  border: 1px dashed #cbd5e1;
  border-radius: 8px;
  color: #64748b;
  font-size: 0.8rem;
  line-height: 1.6;
  text-align: center;
}

.result-banner {
  display: flex;
  flex: 1;
  flex-direction: column;
  padding: 18px;
  border: 1px solid;
  border-radius: 8px;
}

.result-banner--success {
  background-color: #ecfdf5;
  border-color: #a7f3d0;
}

.result-banner--error {
  background-color: #fef2f2;
  border-color: #fecaca;
}

.result-heading {
  display: flex;
  align-items: center;
  gap: 10px;
}

.result-icon {
  display: inline-flex;
  flex: 0 0 28px;
  align-items: center;
  justify-content: center;
  width: 28px;
  height: 28px;
  border: 1px solid;
  border-radius: 50%;
}

.result-icon svg {
  width: 16px;
  height: 16px;
}

.result-icon--success {
  background-color: #d1fae5;
  border-color: #6ee7b7;
  color: #047857;
}

.result-icon--error {
  background-color: #fee2e2;
  border-color: #fca5a5;
  color: #991b1b;
}

.result-title {
  margin: 0;
  font-size: 0.92rem;
  font-weight: 700;
}

.result-banner--success .result-title {
  color: #047857;
}

.result-banner--error .result-title {
  color: #991b1b;
}

.result-message {
  margin: 10px 0 0;
  color: #334155;
  font-size: 0.79rem;
  line-height: 1.55;
  overflow-wrap: anywhere;
}

.result-badges {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
  margin-top: auto;
  padding-top: 16px;
}

.metric-badge {
  display: inline-block;
  padding: 2px 8px;
  border: 1px solid;
  border-radius: 999px;
  font-family: var(--font-mono);
  font-size: 0.63rem;
  font-weight: 600;
  white-space: nowrap;
}

.metric-badge--success {
  background-color: #ffffff;
  border-color: #a7f3d0;
  color: #047857;
}

.metric-badge--info {
  background-color: #eff6ff;
  border-color: #bfdbfe;
  color: #1d4ed8;
}

.metric-badge--neutral {
  background-color: #ffffff;
  border-color: #e2e8f0;
  color: #475569;
}

.metric-badge--error {
  background-color: #ffffff;
  border-color: #fecaca;
  color: #991b1b;
}

.card-footer {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  padding: 9px 16px;
  background-color: #f8fafc;
  border-top: 1px solid #e2e8f0;
  color: #64748b;
  font-size: 0.68rem;
}

.empty-card__body {
  display: flex;
  align-items: center;
  justify-content: center;
  min-height: 200px;
  padding: 24px;
  color: #64748b;
  font-size: 0.82rem;
  text-align: center;
}

.metric-grid {
  display: grid;
  grid-template-columns: repeat(4, minmax(0, 1fr));
  gap: 12px;
  margin: 0;
  padding: 16px;
}

.metric {
  padding: 11px 13px;
  background-color: #f8fafc;
  border: 1px solid #e2e8f0;
  border-radius: 8px;
}

.metric dt {
  color: #64748b;
  font-size: 0.63rem;
  font-weight: 650;
  letter-spacing: 0.05em;
  text-transform: uppercase;
}

.metric dd {
  margin: 5px 0 0;
}

.metric__value {
  color: #1e293b;
  font-family: var(--font-mono);
  font-size: 1.08rem;
  font-weight: 650;
  overflow-wrap: anywhere;
}

.metric__value--mono {
  color: #1e3a5f;
  font-size: 0.85rem;
}

.table-scroll {
  max-height: 384px;
  overflow: auto;
  scrollbar-width: thin;
  scrollbar-color: #cbd5e1 transparent;
}

.table-scroll--short {
  max-height: 300px;
}

.data-table {
  width: 100%;
  border-collapse: collapse;
  font-family: var(--font-mono);
  font-size: 0.71rem;
}

.data-table th {
  position: sticky;
  top: 0;
  z-index: 1;
  padding: 8px 12px;
  background-color: #f8fafc;
  border-bottom: 1px solid #e2e8f0;
  color: #64748b;
  font-size: 0.61rem;
  font-weight: 650;
  letter-spacing: 0.05em;
  text-align: left;
  text-transform: uppercase;
  white-space: nowrap;
}

.data-table td {
  padding: 8px 12px;
  border-bottom: 1px solid #f1f5f9;
  color: #334155;
  vertical-align: top;
}

.data-table tbody tr:last-child td {
  border-bottom: 0;
}

.data-table tbody tr:hover {
  background-color: #f8fafc;
}

.dfa-table {
  min-width: 620px;
}

.dfa-id {
  width: 64px;
  color: #1e3a5f;
  font-weight: 650;
}

.pattern-code {
  color: #1e3a5f;
  font-family: var(--font-mono);
  font-size: 0.7rem;
  overflow-wrap: anywhere;
}

.cell-number {
  color: #475569;
  text-align: right;
  white-space: nowrap;
}

.panel {
  margin: 16px;
  overflow: hidden;
  background-color: #f8fafc;
  border: 1px solid #e2e8f0;
  border-radius: 8px;
}

.panel-bar {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  padding: 9px 14px;
  background-color: #f8fafc;
  border-bottom: 1px solid #e2e8f0;
}

.panel-bar__title {
  display: flex;
  align-items: center;
  gap: 8px;
  min-width: 0;
}

.panel-title {
  color: #1e3a5f;
  font-family: var(--font-mono);
  font-size: 0.69rem;
  font-weight: 650;
}

.panel-badge {
  flex: 0 0 auto;
  padding: 1px 6px;
  background-color: #f1f5f9;
  border: 1px solid #e2e8f0;
  border-radius: 4px;
  color: #64748b;
  font-family: var(--font-mono);
  font-size: 0.59rem;
  font-weight: 600;
  letter-spacing: 0.04em;
}

.panel-counter {
  flex: 0 0 auto;
  padding: 1px 7px;
  background-color: #ffffff;
  border: 1px solid #e2e8f0;
  border-radius: 999px;
  color: #475569;
  font-family: var(--font-mono);
  font-size: 0.62rem;
  white-space: nowrap;
}

.state-summary {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  justify-content: flex-end;
  gap: 6px;
}

.state-pill {
  display: inline-block;
  padding: 1px 7px;
  border: 1px solid;
  border-radius: 999px;
  font-family: var(--font-mono);
  font-size: 0.62rem;
  font-weight: 650;
  white-space: nowrap;
}

.state-pill--initial {
  background-color: #fffbeb;
  border-color: #fde68a;
  color: #b45309;
}

.state-pill--accept {
  background-color: #ecfdf5;
  border-color: #a7f3d0;
  color: #047857;
}

.transition-table {
  min-width: 920px;
}

.cell-state {
  color: #1e3a5f;
  font-weight: 650;
  white-space: nowrap;
}

.token-badge {
  display: inline-block;
  padding: 1px 6px;
  background-color: #f1f5f9;
  border: 1px solid #e2e8f0;
  border-radius: 4px;
  color: #475569;
  font-family: var(--font-mono);
  font-size: 0.61rem;
  font-weight: 600;
  white-space: nowrap;
}

.key-badge {
  display: inline-block;
  margin-left: 5px;
  padding: 1px 6px;
  background-color: #eff6ff;
  border: 1px solid #bfdbfe;
  border-radius: 4px;
  color: #1d4ed8;
  font-family: var(--font-mono);
  font-size: 0.61rem;
  font-weight: 600;
  white-space: nowrap;
}

.stack-badge {
  display: inline-block;
  padding: 1px 6px;
  background-color: #eff6ff;
  border: 1px solid #bfdbfe;
  border-radius: 4px;
  color: #1d4ed8;
  font-family: var(--font-mono);
  font-size: 0.61rem;
  font-weight: 600;
  white-space: nowrap;
}

.predicate-list {
  display: inline-flex;
  flex-wrap: wrap;
  gap: 4px;
}

.predicate-chip {
  display: inline-block;
  padding: 1px 6px;
  background-color: #fffbeb;
  border: 1px solid #fde68a;
  border-radius: 4px;
  color: #b45309;
  font-family: var(--font-mono);
  font-size: 0.6rem;
  font-weight: 600;
  white-space: nowrap;
}

.weight-badge {
  display: inline-block;
  min-width: 24px;
  padding: 1px 7px;
  border: 1px solid;
  border-radius: 999px;
  font-family: var(--font-mono);
  font-size: 0.62rem;
  font-weight: 650;
  text-align: center;
}

.weight-badge--ok {
  background-color: #ecfdf5;
  border-color: #a7f3d0;
  color: #047857;
}

.weight-badge--warn {
  background-color: #fef2f2;
  border-color: #fecaca;
  color: #991b1b;
}

.cell-muted {
  color: #94a3b8;
}

.table-empty {
  padding: 18px 12px;
  color: #64748b;
  font-family: var(--font-sans);
  font-size: 0.76rem;
  text-align: center;
}

.panel-footer {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  padding: 8px 14px;
  background-color: #f8fafc;
  border-top: 1px solid #e2e8f0;
  color: #64748b;
  font-size: 0.64rem;
}

.segmented {
  display: inline-flex;
  flex: 0 0 auto;
  padding: 2px;
  background-color: #f1f5f9;
  border: 1px solid #e2e8f0;
  border-radius: 6px;
}

.segmented__option {
  padding: 5px 10px;
  background-color: transparent;
  border: 0;
  border-radius: 4px;
  color: #64748b;
  font-size: 0.72rem;
  font-weight: 600;
  white-space: nowrap;
  transition:
    background-color 120ms ease,
    color 120ms ease,
    box-shadow 120ms ease;
}

.segmented__option:hover {
  color: #1e293b;
}

.segmented__option--active {
  background-color: #ffffff;
  color: #1e3a5f;
  box-shadow: 0 0 0 1px #cbd5e1;
}

.graph-viewer {
  position: relative;
  min-height: 420px;
  max-height: 560px;
  overflow: hidden;
  border: 1px solid #e2e8f0;
  border-radius: 8px;
  background: #ffffff;
  cursor: grab;
}

.graph-viewer:active {
  cursor: grabbing;
}

.graph-canvas {
  transform-origin: 0 0;
  width: 100%;
  height: 100%;
}

.graph-canvas svg {
  max-width: none;
}

.graph-loading,
.graph-empty {
  display: flex;
  align-items: center;
  justify-content: center;
  min-height: 420px;
  padding: 16px;
  color: var(--color-text-muted);
  font-size: 0.85rem;
}

.graph-controls {
  display: flex;
  align-items: center;
  gap: 10px;
  margin-top: 8px;
}

.graph-hint {
  color: var(--color-text-muted);
  font-size: 0.72rem;
}

.graph-error {
  max-height: 100%;
  padding: 12px;
  overflow: auto;
  color: var(--color-error-strong);
}

.graph-error__message {
  margin: 0 0 10px;
  font-size: 0.82rem;
}

.graph-error .dot-view {
  max-height: 380px;
  color: #1e293b;
}

.dot-source {
  margin-top: 12px;
}

.dot-source summary {
  cursor: pointer;
  color: var(--color-text-secondary);
  font-size: 0.8rem;
}

.dot-view {
  max-height: 420px;
  margin: 0;
  overflow: auto;
  padding: 14px 16px;
  background-color: #ffffff;
  color: #1e293b;
  font-family: var(--font-mono);
  font-size: 0.72rem;
  line-height: 1.6;
  white-space: pre;
  tab-size: 2;
}

.dot-view code {
  font-family: inherit;
}

.sr-only {
  position: absolute;
  width: 1px;
  height: 1px;
  padding: 0;
  margin: -1px;
  overflow: hidden;
  clip: rect(0, 0, 0, 0);
  white-space: nowrap;
  border: 0;
}

@media (max-width: 1100px) {
  .metric-grid {
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }
}

@media (max-width: 980px) {
  .payload-grid {
    grid-template-columns: minmax(0, 1fr);
  }

  .result-empty {
    min-height: 200px;
  }
}

@media (max-width: 760px) {
  .card-header {
    flex-direction: column;
    gap: 8px;
  }

  .status-badge {
    align-self: flex-start;
    white-space: normal;
  }

  .payload-grid {
    padding: 12px;
  }

  .panel {
    margin: 12px;
  }

  .panel-bar {
    align-items: flex-start;
    flex-direction: column;
    gap: 8px;
  }

  .state-summary {
    justify-content: flex-start;
  }

  .card-footer {
    align-items: flex-start;
    flex-direction: column;
    gap: 3px;
  }

  .panel-footer {
    align-items: flex-start;
    flex-direction: column;
    gap: 3px;
  }

  .validate-row {
    align-items: flex-start;
    flex-direction: column;
    gap: 8px;
  }

  .validate-hint {
    text-align: left;
  }
}

@media (max-width: 640px) {
  .view-heading {
    flex-direction: column;
    gap: 10px;
  }

  .metric-grid {
    grid-template-columns: minmax(0, 1fr);
  }

  .editor-bar {
    align-items: flex-start;
    flex-direction: column;
    gap: 8px;
  }

  .editor-actions {
    width: 100%;
  }

  .metric-badge {
    white-space: normal;
  }
}
</style>
