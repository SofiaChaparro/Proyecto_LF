<script setup>
import { computed, ref, watch } from 'vue'
import { useAnalysisStore } from '../stores/analysisStore'
import { buildHighlightedLines } from '../utils/lexicalHighlights'

const { state } = useAnalysisStore()

const syntactic = computed(() => state.analysisData?.syntactic ?? null)
const hasSyntactic = computed(() => Boolean(syntactic.value))
const isValid = computed(() => Boolean(syntactic.value?.valid))
const trace = computed(() => syntactic.value?.trace ?? [])
const traceSteps = computed(() => syntactic.value?.trace_steps ?? trace.value.length)
const cst = computed(() => syntactic.value?.cst ?? null)
const ast = computed(() => syntactic.value?.ast ?? null)

const statusLabel = computed(() => (isValid.value ? 'Aceptado' : 'Rechazado'))

const syntaxError = computed(() => {
  const error = state.analysisData?.error

  if (!error) {
    return null
  }

  return {
    message: error.message,
    fila: error.fila ?? null,
    col: error.col ?? null
  }
})

const highlightedLines = computed(() => {
  const source = state.analyzedSchemaText

  if (!source) {
    return []
  }

  const error = syntaxError.value

  if (!error || error.fila == null || error.col == null) {
    return buildHighlightedLines(source, [])
  }

  const sourceLine = source.split('\n')[error.fila - 1] ?? ''
  const start = Math.max(0, error.col - 1)
  const rest = sourceLine.slice(start)
  const match = rest.match(/^[^\s{}[\]:,]+/)
  const longitud = match ? match[0].length : 1

  return buildHighlightedLines(source, [
    {
      fila: error.fila,
      col: error.col,
      longitud,
      mensaje: error.message
    }
  ])
})

const activeTree = ref('cst')
const expandedPaths = ref(new Set())

const activeTreeData = computed(() => (activeTree.value === 'cst' ? cst.value : ast.value))

const activeTreeLabel = computed(() =>
  activeTree.value === 'cst'
    ? 'CST · Árbol de sintaxis concreta'
    : 'AST · Árbol de sintaxis abstracta'
)

function isCstTerminal(node) {
  return Boolean(node && (node.token != null || node.lexema != null) && !node.hijos?.length)
}

function isEpsilon(node) {
  return node?.simbolo === 'ε' || node?.simbolo === 'epsilon'
}

function isPrimitive(node) {
  return ['string', 'number', 'bool', 'null', 'attribute', 'text'].includes(node?.tipo)
}

function astChildren(node) {
  if (!node) {
    return []
  }

  // AST de XML (modo XSD): primero los atributos y luego los hijos, en el orden del documento.
  if (node.tipo === 'element') {
    const attributes = (node.atributos ?? []).map((value, index) => ({
      key: `a${index}`,
      label: null,
      node: value
    }))
    const children = (node.hijos ?? []).map((value, index) => ({
      key: `h${index}`,
      label: null,
      node: value
    }))
    return [...attributes, ...children]
  }

  if (node.tipo === 'object') {
    return Object.entries(node.propiedades ?? {}).map(([label, value], index) => ({
      key: index,
      label,
      node: value
    }))
  }

  if (node.tipo === 'array') {
    return (node.elementos ?? []).map((value, index) => ({
      key: index,
      label: `[${index}]`,
      node: value
    }))
  }

  return []
}

function childEntries(node, mode) {
  if (!node) {
    return []
  }

  if (mode === 'cst') {
    return (node.hijos ?? []).map((child, index) => ({
      key: index,
      label: null,
      node: child
    }))
  }

  return astChildren(node)
}

function collectAllExpandable(node, mode, path = 'root', acc = new Set()) {
  if (!node) {
    return acc
  }

  const entries = childEntries(node, mode)

  if (entries.length > 0) {
    acc.add(path)

    for (const entry of entries) {
      collectAllExpandable(entry.node, mode, `${path}.${entry.key}`, acc)
    }
  }

  return acc
}

function collectDefaultExpanded(node, mode, path = 'root', depth = 0, limit = 1, acc = new Set()) {
  if (!node) {
    return acc
  }

  const entries = childEntries(node, mode)

  if (entries.length > 0) {
    acc.add(path)

    if (depth < limit) {
      for (const entry of entries) {
        collectDefaultExpanded(entry.node, mode, `${path}.${entry.key}`, depth + 1, limit, acc)
      }
    }
  }

  return acc
}

function flattenTree(node, mode, path = 'root', depth = 0, label = null, out = []) {
  if (!node) {
    return out
  }

  const entries = childEntries(node, mode)

  out.push({
    id: path,
    depth,
    node,
    label,
    hasChildren: entries.length > 0
  })

  if (entries.length > 0 && expandedPaths.value.has(path)) {
    for (const entry of entries) {
      flattenTree(entry.node, mode, `${path}.${entry.key}`, depth + 1, entry.label, out)
    }
  }

  return out
}

const treeRows = computed(() => {
  const node = activeTreeData.value

  if (!node) {
    return []
  }

  return flattenTree(node, activeTree.value)
})

function containsTruncated(node, mode) {
  if (!node) {
    return false
  }

  if (node.truncado) {
    return true
  }

  return childEntries(node, mode).some((entry) => containsTruncated(entry.node, mode))
}

const treeTruncated = computed(() => containsTruncated(activeTreeData.value, activeTree.value))

function isExpanded(path) {
  return expandedPaths.value.has(path)
}

function toggleNode(path) {
  const next = new Set(expandedPaths.value)

  if (next.has(path)) {
    next.delete(path)
  } else {
    next.add(path)
  }

  expandedPaths.value = next
}

function expandAll() {
  expandedPaths.value = collectAllExpandable(activeTreeData.value, activeTree.value)
}

function collapseAll() {
  expandedPaths.value = new Set()
}

watch(
  [activeTree, syntactic],
  () => {
    expandedPaths.value = collectDefaultExpanded(activeTreeData.value, activeTree.value)
  },
  { immediate: true }
)

function formatAstValue(node) {
  if (!node) {
    return ''
  }

  if (node.tipo === 'string' || node.tipo === 'attribute' || node.tipo === 'text') {
    return JSON.stringify(node.valor ?? '')
  }

  if (node.tipo === 'number') {
    return String(node.valor)
  }

  if (node.tipo === 'bool') {
    return node.valor ? 'true' : 'false'
  }

  if (node.tipo === 'null') {
    return 'null'
  }

  return ''
}

function astTypeClass(node) {
  return `ast-type--${node?.tipo ?? 'unknown'}`
}

function actionClass(action) {
  if (!action) {
    return 'trace-action--neutral'
  }

  if (action.startsWith('Aplicar')) {
    return 'trace-action--rule'
  }

  if (action.startsWith('Match')) {
    return 'trace-action--match'
  }

  return 'trace-action--neutral'
}

const traceNote = computed(() => {
  if (!hasSyntactic.value) {
    return ''
  }

  if (traceSteps.value > trace.value.length) {
    return `Mostrando los primeros ${trace.value.length} de ${traceSteps.value} pasos de derivación.`
  }

  return `${traceSteps.value} pasos de derivación registrados.`
})
</script>

<template>
  <section class="syntax-view">
    <section v-if="!hasSyntactic" class="analysis-card empty-card">
      <header class="card-header">
        <div class="card-header__text">
          <h2 class="card-title">Análisis sintáctico LL(1)</h2>
          <p class="card-subtitle">
            Derivación predictiva descendente y construcción de árboles de sintaxis.
          </p>
        </div>
        <span class="status-badge status-badge--neutral">Sin analizar</span>
      </header>
      <div class="empty-card__body">
        Ejecuta el análisis del esquema para generar la traza LL(1) y los árboles CST/AST.
      </div>
    </section>

    <template v-else>
      <section class="analysis-card summary-card" aria-labelledby="syntax-summary-title">
        <header class="card-header">
          <div class="card-header__text">
            <h2 id="syntax-summary-title" class="card-title">Análisis sintáctico LL(1)</h2>
            <p class="card-subtitle">
              Derivación predictiva descendente y construcción de árboles de sintaxis.
            </p>
          </div>
          <span
            class="status-badge"
            :class="isValid ? 'status-badge--success' : 'status-badge--error'"
          >
            {{ isValid ? 'Gramática LL(1) Válida' : 'Error Sintáctico' }}
          </span>
        </header>

        <dl class="metric-grid">
          <div class="metric">
            <dt>Estado</dt>
            <dd>
              <span
                class="metric-status"
                :class="isValid ? 'metric-status--success' : 'metric-status--error'"
              >
                {{ statusLabel }}
              </span>
            </dd>
          </div>
          <div class="metric">
            <dt>Pasos de derivación</dt>
            <dd class="metric__value">{{ traceSteps }}</dd>
          </div>
          <div class="metric">
            <dt>Símbolo inicial</dt>
            <dd class="metric__value metric__value--mono">J</dd>
          </div>
        </dl>
      </section>

      <section
        v-if="!isValid"
        class="analysis-card error-card"
        aria-labelledby="syntax-error-title"
      >
        <header class="card-header">
          <div class="card-header__text">
            <h3 id="syntax-error-title" class="card-title">Esquema con error sintáctico</h3>
            <p class="card-subtitle">
              Ubicación del conflicto detectado por el analizador predictivo.
            </p>
          </div>
          <span class="card-count card-count--error">Fase sintáctica</span>
        </header>

        <div
          class="code-view"
          role="region"
          aria-label="Esquema con el error sintáctico resaltado"
          tabindex="0"
        >
          <div
            v-for="line in highlightedLines"
            :key="line.number"
            class="code-line"
            :class="{ 'code-line--error': line.number === syntaxError?.fila }"
          >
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
          <span>Resaltado: línea con error sintáctico</span>
        </footer>

        <div class="diagnostic">
          <div class="diagnostic__header">
            <span class="status-dot status-dot--error" aria-hidden="true"></span>
            <h4 class="diagnostic__title">Diagnóstico</h4>
            <span v-if="syntaxError?.fila != null" class="diagnostic__location">
              Línea {{ syntaxError.fila }}<template v-if="syntaxError.col != null">, columna {{ syntaxError.col }}</template>
            </span>
          </div>
          <p class="diagnostic__message">
            {{ syntaxError?.message || 'El analizador sintáctico rechazó la entrada.' }}
          </p>
        </div>
      </section>

      <template v-else>
        <section class="analysis-card tree-card" aria-labelledby="tree-title">
          <header class="card-header">
            <div class="card-header__text">
              <h3 id="tree-title" class="card-title">Árbol de derivación</h3>
              <p class="card-subtitle">
                Estructura concreta y abstracta generada por el analizador.
              </p>
            </div>

            <div class="segmented" role="group" aria-label="Tipo de árbol">
              <button
                class="segmented__option"
                :class="{ 'segmented__option--active': activeTree === 'cst' }"
                type="button"
                :aria-pressed="activeTree === 'cst'"
                @click="activeTree = 'cst'"
              >
                CST (Concreto)
              </button>
              <button
                class="segmented__option"
                :class="{ 'segmented__option--active': activeTree === 'ast' }"
                type="button"
                :aria-pressed="activeTree === 'ast'"
                @click="activeTree = 'ast'"
              >
                AST (Abstracto)
              </button>
            </div>
          </header>

          <div class="tree-panel">
            <div class="panel-bar">
              <div class="panel-bar__title">
                <span class="tree-panel__name">{{ activeTreeLabel }}</span>
                <span class="panel-badge">LL(1) TREE</span>
              </div>
              <div class="panel-bar__actions">
                <button class="panel-button" type="button" @click="expandAll">
                  Expandir todo
                </button>
                <button class="panel-button" type="button" @click="collapseAll">
                  Colapsar todo
                </button>
              </div>
            </div>

            <div class="tree-body" role="tree" :aria-label="activeTreeLabel">
              <div
                v-for="row in treeRows"
                :key="row.id"
                class="tree-row"
                role="treeitem"
                :aria-level="row.depth + 1"
                :aria-expanded="row.hasChildren ? isExpanded(row.id) : undefined"
              >
                <span v-for="level in row.depth" :key="level" class="tree-guide" aria-hidden="true"></span>
                <button
                  v-if="row.hasChildren"
                  class="tree-toggle"
                  type="button"
                  :aria-label="isExpanded(row.id) ? 'Colapsar nodo' : 'Expandir nodo'"
                  @click="toggleNode(row.id)"
                >
                  {{ isExpanded(row.id) ? '−' : '+' }}
                </button>
                <span v-else class="tree-toggle tree-toggle--leaf" aria-hidden="true"></span>

                <div class="tree-node">
                  <template v-if="activeTree === 'cst'">
                    <span v-if="isEpsilon(row.node)" class="tree-epsilon">ε</span>
                    <template v-else>
                      <span
                        class="tree-symbol"
                        :class="
                          isCstTerminal(row.node)
                            ? 'tree-symbol--terminal'
                            : 'tree-symbol--nonterminal'
                        "
                      >
                        {{ row.node.simbolo }}
                      </span>
                      <template v-if="isCstTerminal(row.node)">
                        <code
                          v-if="row.node.lexema != null"
                          class="tree-lexeme"
                          :title="row.node.lexema"
                        >
                          {{ row.node.lexema }}
                        </code>
                        <span v-if="row.node.fila != null" class="tree-coords">
                          ({{ row.node.fila }}:{{ row.node.col }})
                        </span>
                      </template>
                    </template>
                  </template>

                  <template v-else>
                    <span v-if="row.label !== null" class="tree-key">{{ row.label }}</span>
                    <span class="ast-type" :class="astTypeClass(row.node)">
                      {{ row.node.tipo }}
                    </span>
                    <code v-if="row.node.tipo === 'element'" class="xml-name">
                      &lt;{{ row.node.nombre }}&gt;
                    </code>
                    <template v-else-if="row.node.tipo === 'attribute'">
                      <code class="xml-name">{{ row.node.nombre }}</code>
                      <span class="xml-eq">=</span>
                    </template>
                    <code
                      v-if="isPrimitive(row.node)"
                      class="ast-value"
                      :class="`ast-value--${row.node.tipo}`"
                    >
                      {{ formatAstValue(row.node) }}
                    </code>
                    <span v-if="row.node.fila != null" class="tree-coords">
                      ({{ row.node.fila }}:{{ row.node.col }})
                    </span>
                  </template>

                  <span v-if="row.node.truncado" class="tree-truncated">truncado</span>
                </div>
              </div>

              <p v-if="treeRows.length === 0" class="tree-empty">No hay nodos para mostrar.</p>
            </div>

            <div class="panel-footer">
              <span>{{ treeTruncated ? 'Árbol acotado por profundidad' : 'Árbol completo' }}</span>
              <span>UTF-8</span>
            </div>
          </div>
        </section>

        <section class="analysis-card trace-card" aria-labelledby="trace-title">
          <header class="card-header">
            <div class="card-header__text">
              <h3 id="trace-title" class="card-title">Traza del analizador predictivo</h3>
              <p class="card-subtitle">
                Evolución paso a paso de la pila, entrada y reglas aplicadas.
              </p>
            </div>
            <span class="card-count">{{ trace.length }} pasos visibles</span>
          </header>

          <div class="trace-scroll" tabindex="0">
            <table class="trace-table">
              <caption class="sr-only">
                Traza de la pila LL(1) durante la derivación
              </caption>
              <thead>
                <tr>
                  <th scope="col">Paso</th>
                  <th scope="col">Pila (Stack)</th>
                  <th scope="col">Entrada (Lookahead)</th>
                  <th scope="col">Acción</th>
                </tr>
              </thead>
              <tbody>
                <tr v-for="(step, index) in trace" :key="index">
                  <td class="trace-step">{{ index + 1 }}</td>
                  <td><code>{{ step.pila }}</code></td>
                  <td><code>{{ step.entrada }}</code></td>
                  <td>
                    <span class="trace-action" :class="actionClass(step.accion)">
                      {{ step.accion }}
                    </span>
                  </td>
                </tr>
                <tr v-if="trace.length === 0">
                  <td colspan="4" class="trace-empty">No hay pasos registrados.</td>
                </tr>
              </tbody>
            </table>
          </div>

          <footer class="card-footer">
            <span>{{ traceNote }}</span>
            <span>UTF-8</span>
          </footer>
        </section>
      </template>
    </template>
  </section>
</template>

<style scoped>
.syntax-view {
  display: flex;
  flex-direction: column;
  gap: 18px;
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

.empty-card__body {
  display: flex;
  align-items: center;
  justify-content: center;
  min-height: 220px;
  padding: 24px;
  color: #64748b;
  font-size: 0.82rem;
  text-align: center;
}

.metric-grid {
  display: grid;
  grid-template-columns: repeat(3, minmax(0, 1fr));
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
}

.metric__value--mono {
  color: #1e3a5f;
}

.metric-status {
  display: inline-block;
  padding: 2px 8px;
  border: 1px solid;
  border-radius: 999px;
  font-size: 0.7rem;
  font-weight: 650;
}

.metric-status--success {
  background-color: #ecfdf5;
  border-color: #a7f3d0;
  color: #047857;
}

.metric-status--error {
  background-color: #fef2f2;
  border-color: #fecaca;
  color: #991b1b;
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

.card-count--error {
  background-color: #fef2f2;
  border-color: #fecaca;
  color: #991b1b;
}

.code-view {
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

.code-line--error {
  background-color: #fef2f2;
}

.code-line__number {
  flex: 0 0 42px;
  padding-right: 13px;
  color: #94a3b8;
  text-align: right;
  user-select: none;
}

.code-line__content {
  padding-left: 14px;
  border-left: 1px solid #e2e8f0;
  color: #2b3742;
  font-family: inherit;
  white-space: pre;
}

.code-token--error {
  padding: 0 2px;
  background-color: #fef2f2;
  border-bottom: 2px solid #dc2626;
  border-radius: 2px 2px 0 0;
  color: #991b1b;
  font-weight: 650;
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

.legend-swatch {
  display: inline-block;
  width: 16px;
  height: 9px;
  background-color: #fef2f2;
  border-bottom: 2px solid #dc2626;
  border-radius: 1px;
}

.diagnostic {
  margin: 14px 16px 16px;
  padding: 13px 15px;
  background-color: #fef2f2;
  border: 1px solid #fecaca;
  border-radius: 8px;
}

.diagnostic__header {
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
  background-color: #dc2626;
}

.diagnostic__title {
  margin: 0;
  color: #991b1b;
  font-size: 0.8rem;
  font-weight: 650;
}

.diagnostic__location {
  margin-left: auto;
  color: #b91c1c;
  font-family: var(--font-mono);
  font-size: 0.67rem;
  white-space: nowrap;
}

.diagnostic__message {
  margin: 8px 0 0;
  color: #991b1b;
  font-size: 0.78rem;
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

.tree-panel {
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

.tree-panel__name {
  overflow: hidden;
  color: #1e3a5f;
  font-family: var(--font-mono);
  font-size: 0.69rem;
  font-weight: 650;
  text-overflow: ellipsis;
  white-space: nowrap;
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

.panel-bar__actions {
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

.panel-button:hover {
  border-color: #94a3b8;
  color: #1e293b;
}

.tree-body {
  max-height: 520px;
  overflow: auto;
  padding: 10px 12px;
  background-color: #ffffff;
  font-family: var(--font-mono);
  font-size: 0.74rem;
}

.tree-row {
  display: flex;
  align-items: center;
  min-width: max-content;
  padding: 2px 0;
}

.tree-guide {
  flex: 0 0 16px;
  width: 16px;
  height: 22px;
  border-left: 1px solid #e2e8f0;
}

.tree-toggle {
  display: inline-flex;
  flex: 0 0 18px;
  align-items: center;
  justify-content: center;
  width: 18px;
  height: 18px;
  margin-right: 6px;
  background-color: #f8fafc;
  border: 1px solid #cbd5e1;
  border-radius: 4px;
  color: #475569;
  font-size: 0.7rem;
  line-height: 1;
}

.tree-toggle:hover {
  border-color: #94a3b8;
  color: #1e293b;
}

.tree-toggle--leaf {
  background-color: transparent;
  border-color: transparent;
}

.tree-node {
  display: flex;
  align-items: center;
  gap: 6px;
  min-width: 0;
}

.tree-symbol--nonterminal {
  color: #1e3a5f;
  font-weight: 700;
}

.tree-symbol--terminal {
  color: #047857;
  font-weight: 600;
}

.tree-epsilon {
  color: #94a3b8;
  font-style: italic;
}

.tree-lexeme {
  max-width: 360px;
  overflow: hidden;
  padding: 0 4px;
  background-color: #f1f5f9;
  border-radius: 3px;
  color: #334155;
  font-family: inherit;
  font-size: 0.7rem;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.tree-coords {
  color: #94a3b8;
  font-size: 0.63rem;
  white-space: nowrap;
}

.tree-key {
  color: #1e3a5f;
  font-weight: 700;
}

.tree-key::after {
  margin-left: 1px;
  color: #94a3b8;
  content: ':';
}

.ast-type {
  padding: 1px 5px;
  background-color: #f1f5f9;
  border: 1px solid #e2e8f0;
  border-radius: 4px;
  color: #475569;
  font-size: 0.59rem;
  font-weight: 650;
  letter-spacing: 0.02em;
}

.ast-type--string {
  background-color: #ecfdf5;
  border-color: #a7f3d0;
  color: #047857;
}

.ast-type--number {
  background-color: #eff6ff;
  border-color: #bfdbfe;
  color: #1d4ed8;
}

.ast-type--bool {
  background-color: #f5f3ff;
  border-color: #ddd6fe;
  color: #6d28d9;
}

.ast-type--null {
  background-color: #f1f5f9;
  border-color: #e2e8f0;
  color: #64748b;
}

.ast-type--element {
  background-color: #eef2ff;
  border-color: #c7d2fe;
  color: #4338ca;
}

.ast-type--attribute {
  background-color: #fffbeb;
  border-color: #fde68a;
  color: #b45309;
}

.ast-type--text {
  background-color: #ecfdf5;
  border-color: #a7f3d0;
  color: #047857;
}

.xml-name {
  color: #1e293b;
  font-family: inherit;
  font-size: 0.72rem;
  font-weight: 650;
}

.xml-eq {
  color: #94a3b8;
}

.ast-value {
  max-width: 360px;
  overflow: hidden;
  color: #334155;
  font-family: inherit;
  font-size: 0.7rem;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.ast-value--string {
  color: #047857;
}

.ast-value--number {
  color: #1d4ed8;
}

.ast-value--bool {
  color: #6d28d9;
}

.ast-value--null {
  color: #64748b;
  font-style: italic;
}

.tree-truncated {
  padding: 0 5px;
  background-color: #fef2f2;
  border: 1px solid #fecaca;
  border-radius: 4px;
  color: #991b1b;
  font-size: 0.58rem;
  white-space: nowrap;
}

.tree-empty {
  margin: 0;
  padding: 16px;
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

.trace-scroll {
  max-height: 384px;
  overflow: auto;
  scrollbar-width: thin;
  scrollbar-color: #cbd5e1 transparent;
}

.trace-table {
  width: 100%;
  min-width: 760px;
  border-collapse: collapse;
  font-family: var(--font-mono);
  font-size: 0.71rem;
}

.trace-table th {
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

.trace-table td {
  padding: 7px 12px;
  border-bottom: 1px solid #f1f5f9;
  color: #334155;
  vertical-align: top;
}

.trace-table tbody tr:last-child td {
  border-bottom: 0;
}

.trace-table tbody tr:hover {
  background-color: #f8fafc;
}

.trace-step {
  width: 56px;
  color: #94a3b8;
  text-align: right;
}

.trace-table code {
  color: #334155;
  font-family: inherit;
  font-size: 0.69rem;
  overflow-wrap: anywhere;
  white-space: pre-wrap;
}

.trace-action {
  display: inline-block;
  padding: 1px 6px;
  border: 1px solid;
  border-radius: 4px;
  font-size: 0.63rem;
  font-weight: 600;
  white-space: nowrap;
}

.trace-action--rule {
  background-color: #eff6ff;
  border-color: #bfdbfe;
  color: #1d4ed8;
}

.trace-action--match {
  background-color: #ecfdf5;
  border-color: #a7f3d0;
  color: #047857;
}

.trace-action--neutral {
  background-color: #f1f5f9;
  border-color: #e2e8f0;
  color: #475569;
}

.trace-empty {
  color: #64748b;
  text-align: center;
}

@media (max-width: 760px) {
  .card-header {
    flex-direction: column;
    gap: 8px;
  }

  .status-badge {
    align-self: flex-start;
  }

  .metric-grid {
    grid-template-columns: minmax(0, 1fr);
  }

  .segmented {
    align-self: flex-start;
  }

  .panel-bar {
    align-items: flex-start;
    flex-direction: column;
    gap: 8px;
  }

  .panel-bar__actions {
    width: 100%;
  }

  .tree-panel {
    margin: 12px;
  }

  .tree-body {
    font-size: 0.7rem;
  }

  .tree-lexeme,
  .ast-value {
    max-width: 220px;
  }

  .diagnostic {
    margin: 0 12px 12px;
  }

  .card-footer {
    align-items: flex-start;
    flex-direction: column;
    gap: 3px;
  }
}

@media (max-width: 640px) {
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

  .diagnostic__header {
    align-items: flex-start;
    flex-wrap: wrap;
  }

  .diagnostic__location {
    margin-left: 0;
  }
}
</style>
