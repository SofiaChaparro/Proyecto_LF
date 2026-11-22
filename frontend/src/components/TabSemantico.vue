<script setup>
import { computed } from 'vue'
import { useAnalysisStore } from '../stores/analysisStore'
import { buildHighlightedLines } from '../utils/lexicalHighlights'

const { state } = useAnalysisStore()

const isXsd = computed(() => state.mode === 'xsd')

const semantic = computed(() => state.analysisData?.semantic ?? null)
const hasSemantic = computed(() => Boolean(semantic.value))
const isValid = computed(() => Boolean(semantic.value?.valid))

const metaSchema = computed(() => semantic.value?.meta_schema ?? null)
const symbolTable = computed(() => semantic.value?.symbol_table ?? [])
const references = computed(() => semantic.value?.references_and_cycles ?? null)
const tiers = computed(() => semantic.value?.tier_classification ?? null)
const registerMap = computed(() => semantic.value?.register_map ?? [])

const annotations = computed(() => Object.entries(metaSchema.value?.annotations ?? {}))
const keywordsAudited = computed(() => metaSchema.value?.keywords_audited ?? [])
const resolvedRefs = computed(() => references.value?.resolved_refs ?? [])
const productiveCycles = computed(() => references.value?.productive_cycles ?? [])
const hasUnproductiveCycles = computed(() =>
  Boolean(references.value?.has_unproductive_cycles)
)

const tierColumns = computed(() => [
  {
    id: 'tier-a',
    label: 'Tier A',
    title: 'Directas en DPDA',
    description: 'Restricciones evaluables durante el descenso.',
    items: tiers.value?.tier_a ?? []
  },
  {
    id: 'tier-b',
    label: 'Tier B',
    title: 'Registros y Contadores',
    description: 'Estado auxiliar codificado en la pila.',
    items: tiers.value?.tier_b ?? []
  },
  {
    id: 'tier-c',
    label: 'Tier C',
    title: 'No Deterministas / No Libres de Contexto',
    description: 'Requieren una estrategia de compilación específica.',
    items: tiers.value?.tier_c ?? []
  }
])

const semanticError = computed(() => {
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

  const error = semanticError.value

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

const symbolCount = computed(() => symbolTable.value.length)

const annotationsCount = computed(() => annotations.value.length)

const hasRegisterCounters = computed(() =>
  registerMap.value.some((block) => activeCounters(block.counters).length > 0)
)

const COUNTER_LABELS = Object.freeze({
  min_items: 'minItems',
  max_items: 'maxItems',
  min_properties: 'minProperties',
  max_properties: 'maxProperties'
})

function activeCounters(counters) {
  if (!counters) {
    return []
  }

  return Object.entries(counters)
    .filter(([, value]) => value !== null && value !== undefined)
    .map(([key, value]) => ({
      key,
      label: COUNTER_LABELS[key] ?? key,
      value
    }))
}

function formatAnnotationValue(value) {
  if (value === null) {
    return 'null'
  }

  if (typeof value === 'string') {
    return value
  }

  if (typeof value === 'number' || typeof value === 'boolean') {
    return String(value)
  }

  try {
    return JSON.stringify(value)
  } catch {
    return String(value)
  }
}

function tierKeywordClass(tierId) {
  return `tier-keyword--${tierId.replace('tier-', '')}`
}

function typeBadgeClass(type) {
  if (type.startsWith('boolean(')) {
    return 'type-badge--boolean'
  }

  if (type === 'any') {
    return 'type-badge--any'
  }

  return 'type-badge--standard'
}
</script>

<template>
  <section class="semantic-view">
    <header class="view-heading">
      <div class="view-heading__text">
        <h2 class="view-title">Análisis semántico</h2>
        <p class="view-description">
          {{ isXsd ? 'Validación del vocabulario XSD' : 'Validación del vocabulario JSON Schema' }}, indexación de sub-esquemas y clasificación de
          restricciones para el motor DPDA.
        </p>
      </div>
      <span
        v-if="hasSemantic"
        class="status-badge"
        :class="isValid ? 'status-badge--success' : 'status-badge--error'"
      >
        {{ isValid ? 'Análisis válido' : 'Con errores' }}
      </span>
    </header>

    <section v-if="!hasSemantic" class="analysis-card empty-card">
      <header class="card-header">
        <div class="card-header__text">
          <h2 class="card-title">Análisis semántico</h2>
          <p class="card-subtitle">
            Validación del vocabulario, tabla de símbolos y clasificación de restricciones.
          </p>
        </div>
        <span class="status-badge status-badge--neutral">Sin analizar</span>
      </header>
      <div class="empty-card__body">
        Ejecuta el análisis del esquema para generar el reporte semántico del contrato.
      </div>
    </section>

    <template v-else>
      <section
        v-if="!isValid"
        class="analysis-card error-card"
        aria-labelledby="semantic-error-title"
      >
        <header class="card-header">
          <div class="card-header__text">
            <h3 id="semantic-error-title" class="card-title">Error semántico detectado</h3>
            <p class="card-subtitle">
              El esquema no pudo compilarse contra el meta-esquema de {{ isXsd ? 'XSD' : 'JSON Schema' }}.
            </p>
          </div>
          <span class="card-count card-count--error">Fase semántica</span>
        </header>

        <div
          v-if="highlightedLines.length > 0"
          class="code-view"
          role="region"
          aria-label="Esquema con el error semántico resaltado"
          tabindex="0"
        >
          <div
            v-for="line in highlightedLines"
            :key="line.number"
            class="code-line"
            :class="{ 'code-line--error': line.number === semanticError?.fila }"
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

        <footer v-if="highlightedLines.length > 0" class="card-footer">
          <span class="legend-swatch" aria-hidden="true"></span>
          <span>Resaltado: línea con error semántico</span>
        </footer>

        <div class="diagnostic">
          <div class="diagnostic__header">
            <span class="status-dot status-dot--error" aria-hidden="true"></span>
            <h4 class="diagnostic__title">Diagnóstico</h4>
            <span v-if="semanticError?.fila != null" class="diagnostic__location">
              Línea {{ semanticError.fila }}<template v-if="semanticError.col != null">, columna {{ semanticError.col }}</template>
            </span>
          </div>
          <p class="diagnostic__message">
            {{ semanticError?.message || 'El analizador semántico rechazó el esquema.' }}
          </p>
        </div>
      </section>

      <template v-else>
        <section class="analysis-card" aria-labelledby="meta-schema-title">
          <header class="card-header">
            <div class="card-header__text">
              <h3 id="meta-schema-title" class="card-title">Validación de meta-esquema</h3>
              <p class="card-subtitle">
                Conformidad de vocabulario {{ isXsd ? 'XSD' : 'JSON Schema' }} y metadatos del contrato.
              </p>
            </div>
            <span class="status-badge status-badge--success">Meta-esquema Válido</span>
          </header>

          <dl class="metric-grid metric-grid--two">
            <div class="metric">
              <dt>Dialecto detectado</dt>
              <dd class="metric__value metric__value--mono">
                {{ metaSchema?.dialect ?? 'No especificado' }}
              </dd>
            </div>
            <div class="metric">
              <dt>Nodos indexados</dt>
              <dd class="metric__value">{{ symbolCount }}</dd>
            </div>
          </dl>

          <div class="panel">
            <div class="panel-bar">
              <div class="panel-bar__title">
                <span class="panel-title">Palabras clave auditadas</span>
                <span class="panel-badge">VOCABULARIO</span>
              </div>
              <span class="panel-counter">{{ keywordsAudited.length }} claves</span>
            </div>

            <div class="chip-list">
              <span
                v-for="keyword in keywordsAudited"
                :key="keyword"
                class="keyword-chip"
              >
                {{ keyword }}
              </span>
              <p v-if="keywordsAudited.length === 0" class="panel-empty">
                No se registraron palabras clave auditadas.
              </p>
            </div>
          </div>

          <div class="panel">
            <div class="panel-bar">
              <div class="panel-bar__title">
                <span class="panel-title">Anotaciones del contrato</span>
                <span class="panel-badge">METADATOS</span>
              </div>
              <span class="panel-counter">{{ annotationsCount }} entradas</span>
            </div>

            <div class="table-scroll table-scroll--short">
              <table class="data-table annotations-table">
                <caption class="sr-only">
                  Anotaciones declaradas en el esquema raíz
                </caption>
                <thead>
                  <tr>
                    <th scope="col">Clave</th>
                    <th scope="col">Valor</th>
                  </tr>
                </thead>
                <tbody>
                  <tr v-for="[key, value] in annotations" :key="key">
                    <td class="cell-key">{{ key }}</td>
                    <td class="cell-value">{{ formatAnnotationValue(value) }}</td>
                  </tr>
                  <tr v-if="annotations.length === 0">
                    <td colspan="2" class="table-empty">No hay anotaciones declaradas.</td>
                  </tr>
                </tbody>
              </table>
            </div>
          </div>

          <footer class="card-footer">
            <span>Meta-esquema {{ isXsd ? 'XSD' : 'JSON Schema' }} validado.</span>
            <span>UTF-8</span>
          </footer>
        </section>

        <section class="analysis-card" aria-labelledby="tier-title">
          <header class="card-header">
            <div class="card-header__text">
              <h3 id="tier-title" class="card-title">Clasificación semántica por complejidad</h3>
              <p class="card-subtitle">
                Particionamiento de restricciones según el mecanismo de ejecución en el DPDA.
              </p>
            </div>
          </header>

          <div class="tier-grid">
            <article
              v-for="column in tierColumns"
              :key="column.id"
              class="tier-panel"
              :class="`tier-panel--${column.id}`"
            >
              <header class="tier-panel__header">
                <div class="tier-panel__heading">
                  <span class="tier-label" :class="`tier-label--${column.id}`">
                    {{ column.label }}
                  </span>
                  <h4 class="tier-panel__title">{{ column.title }}</h4>
                </div>
                <span class="panel-counter">{{ column.items.length }}</span>
              </header>
              <p class="tier-panel__description">{{ column.description }}</p>

              <ul v-if="column.items.length > 0" class="tier-list">
                <li v-for="(item, index) in column.items" :key="`${column.id}-${index}`" class="tier-item">
                  <div class="tier-item__top">
                    <span class="tier-keyword" :class="tierKeywordClass(column.id)">
                      {{ item.keyword }}
                    </span>
                    <span v-if="item.strategy" class="strategy-badge">
                      {{ item.strategy }}
                    </span>
                  </div>
                  <p class="tier-item__detail">{{ item.detail }}</p>
                  <code class="pointer-text">{{ item.pointer }}</code>
                </li>
              </ul>
              <p v-else class="panel-empty panel-empty--padded">
                Sin restricciones en este nivel.
              </p>
            </article>
          </div>

          <footer class="card-footer">
            <span>Las restricciones Tier C requieren una estrategia de compilación dedicada.</span>
            <span>DPDA</span>
          </footer>
        </section>

        <section
          v-if="registerMap.length > 0"
          class="analysis-card"
          aria-labelledby="register-title"
        >
          <header class="card-header">
            <div class="card-header__text">
              <h3 id="register-title" class="card-title">Asignación de registros y máscaras de bits</h3>
              <p class="card-subtitle">
                Codificación O(1) de propiedades obligatorias y límites de cardinalidad por marco de pila.
              </p>
            </div>
            <span class="card-count">{{ registerMap.length }} bloques</span>
          </header>

          <div class="register-stack">
            <article
              v-for="(block, blockIndex) in registerMap"
              :key="`${block.pointer}-${blockIndex}`"
              class="panel register-panel"
            >
              <div class="panel-bar">
                <div class="panel-bar__title">
                  <code class="panel-pointer">{{ block.pointer }}</code>
                </div>
                <span class="mask-badge" :title="`Valor decimal ${block.target_mask_int}`">
                  Máscara objetivo: {{ block.target_mask_bin }}
                  <span class="mask-badge__decimal">/ {{ block.target_mask_int }}</span>
                </span>
              </div>

              <div class="table-scroll table-scroll--short">
                <table class="data-table register-table">
                  <caption class="sr-only">
                    Asignación de bits para las propiedades obligatorias de {{ block.pointer }}
                  </caption>
                  <thead>
                    <tr>
                      <th scope="col">Bit</th>
                      <th scope="col">Propiedad</th>
                      <th scope="col">Máscara OR</th>
                      <th scope="col">Valor Decimal</th>
                    </tr>
                  </thead>
                  <tbody>
                    <tr v-for="bit in block.required_bits" :key="`${block.pointer}-${bit.bit_index}`">
                      <td class="cell-index">{{ bit.bit_index }}</td>
                      <td class="cell-property">{{ bit.property }}</td>
                      <td class="cell-mono">{{ bit.mask_bin }}</td>
                      <td class="cell-mono">{{ bit.mask_int }}</td>
                    </tr>
                    <tr v-if="block.required_bits.length === 0">
                      <td colspan="4" class="table-empty">
                        Este bloque solo define límites de cardinalidad.
                      </td>
                    </tr>
                  </tbody>
                </table>
              </div>

              <div
                v-if="activeCounters(block.counters).length > 0"
                class="counter-bar"
              >
                <span class="counter-bar__label">Límites del contador</span>
                <span
                  v-for="counter in activeCounters(block.counters)"
                  :key="`${block.pointer}-${counter.key}`"
                  class="counter-badge"
                >
                  {{ counter.label }} = {{ counter.value }}
                </span>
              </div>
            </article>
          </div>

          <footer class="card-footer">
            <span>Máscaras calculadas al cerrar cada objeto del contrato.</span>
            <span>{{ hasRegisterCounters ? 'Con contadores' : 'Solo máscaras' }}</span>
          </footer>
        </section>

        <section class="analysis-card" aria-labelledby="symbol-table-title">
          <header class="card-header">
            <div class="card-header__text">
              <h3 id="symbol-table-title" class="card-title">Tabla de símbolos</h3>
              <p class="card-subtitle">
                Indexación jerárquica de sub-esquemas para resolución de referencias.
              </p>
            </div>
            <span class="card-count">{{ symbolCount }} símbolos</span>
          </header>

          <div class="table-scroll">
            <table class="data-table symbols-table">
              <caption class="sr-only">
                Sub-esquemas indexados por {{ isXsd ? 'ruta del esquema' : 'JSON Pointer' }}
              </caption>
              <thead>
                <tr>
                  <th scope="col">{{ isXsd ? 'Ruta del esquema' : 'JSON Pointer' }}</th>
                  <th scope="col">Rol Estructural</th>
                  <th scope="col">Tipos Permitidos</th>
                  <th scope="col">Referencias</th>
                </tr>
              </thead>
              <tbody>
                <tr v-for="row in symbolTable" :key="row.pointer">
                  <td>
                    <code class="pointer-text pointer-text--strong">{{ row.pointer }}</code>
                  </td>
                  <td class="cell-role">{{ row.role }}</td>
                  <td>
                    <span class="type-list">
                      <span
                        v-for="type in row.types"
                        :key="`${row.pointer}-${type}`"
                        class="type-badge"
                        :class="typeBadgeClass(type)"
                      >
                        {{ type }}
                      </span>
                      <span v-if="row.types.length === 0" class="cell-muted">—</span>
                    </span>
                  </td>
                  <td>
                    <span class="ref-list">
                      <span v-if="row.is_ref_target" class="ref-badge ref-badge--target">
                        {{ isXsd ? 'Destino de ref/type' : 'Destino de $ref' }}
                      </span>
                      <span v-if="row.ref_to" class="ref-badge ref-badge--source">
                        Apunta a: <code>{{ row.ref_to }}</code>
                      </span>
                      <span
                        v-if="!row.is_ref_target && !row.ref_to"
                        class="cell-muted"
                      >
                        Sin referencias
                      </span>
                    </span>
                  </td>
                </tr>
                <tr v-if="symbolTable.length === 0">
                  <td colspan="4" class="table-empty">
                    No hay sub-esquemas indexados.
                  </td>
                </tr>
              </tbody>
            </table>
          </div>

          <footer class="card-footer">
            <span>{{ isXsd ? 'Ruta de nodos XSD' : 'JSON Pointer RFC 6901' }}</span>
            <span>UTF-8</span>
          </footer>
        </section>

        <section class="analysis-card" aria-labelledby="references-title">
          <header class="card-header">
            <div class="card-header__text">
              <h3 id="references-title" class="card-title">Resolución de referencias y detección de ciclos</h3>
              <p class="card-subtitle">
                {{ isXsd ? 'Seguimiento de ref/type internos' : 'Seguimiento de $ref internas' }} y clasificación de ciclos productivos.
              </p>
            </div>
            <span
              class="status-badge"
              :class="hasUnproductiveCycles ? 'status-badge--error' : 'status-badge--success'"
            >
              {{ hasUnproductiveCycles ? 'Ciclos no productivos detectados' : 'Sin ciclos no productivos' }}
            </span>
          </header>

          <div v-if="resolvedRefs.length === 0" class="neutral-state">
            <template v-if="isXsd">Este esquema no utiliza referencias <code>ref</code> ni tipos con nombre.</template>
            <template v-else>Este esquema no utiliza referencias <code>$ref</code> externas ni recursivas.</template>
          </div>

          <div v-else class="table-scroll">
            <table class="data-table references-table">
              <caption class="sr-only">
                Referencias resueltas y su clasificación de ciclo
              </caption>
              <thead>
                <tr>
                  <th scope="col">{{ isXsd ? 'Origen (ref/type)' : 'Origen ($ref)' }}</th>
                  <th scope="col">Destino Resuelto</th>
                  <th scope="col">Clasificación</th>
                </tr>
              </thead>
              <tbody>
                <tr v-for="(ref, index) in resolvedRefs" :key="`${ref.source}-${ref.target}-${index}`">
                  <td>
                    <code class="pointer-text">{{ ref.source }}</code>
                  </td>
                  <td class="ref-target-cell">
                    <span class="ref-arrow" aria-hidden="true">→</span>
                    <code class="pointer-text pointer-text--strong">{{ ref.target }}</code>
                  </td>
                  <td>
                    <span
                      class="ref-badge"
                      :class="ref.productive ? 'ref-badge--productive' : 'ref-badge--acyclic'"
                    >
                      {{ ref.productive ? 'Ciclo Productivo (Consume tokens)' : 'Enlace Acíclico' }}
                    </span>
                  </td>
                </tr>
              </tbody>
            </table>
          </div>

          <footer class="card-footer">
            <span>
              {{ resolvedRefs.length }} referencias resueltas ·
              {{ productiveCycles.length }} ciclos productivos
            </span>
            <span>RFC 6901</span>
          </footer>
        </section>
      </template>
    </template>
  </section>
</template>

<style scoped>
.semantic-view {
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

.card-count--error {
  background-color: #fef2f2;
  border-color: #fecaca;
  color: #991b1b;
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

.metric-grid--two {
  grid-template-columns: repeat(2, minmax(0, 1fr));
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

.panel {
  margin: 0 16px 16px;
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

.panel-pointer {
  overflow: hidden;
  color: #1e3a5f;
  font-family: var(--font-mono);
  font-size: 0.69rem;
  font-weight: 650;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.panel-empty {
  margin: 0;
  padding: 16px;
  color: #64748b;
  font-family: var(--font-sans);
  font-size: 0.76rem;
  text-align: center;
}

.panel-empty--padded {
  padding: 18px 14px;
}

.chip-list {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
  padding: 14px;
}

.keyword-chip {
  display: inline-flex;
  align-items: center;
  padding: 2px 7px;
  background-color: #ffffff;
  border: 1px solid #cbd5e1;
  border-radius: 999px;
  color: #1e3a5f;
  font-family: var(--font-mono);
  font-size: 0.66rem;
  font-weight: 600;
  white-space: nowrap;
}

.table-scroll {
  max-height: 480px;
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

.annotations-table {
  min-width: 0;
  table-layout: fixed;
}

.annotations-table .cell-key {
  width: 34%;
  color: #1e3a5f;
  font-weight: 650;
  overflow-wrap: anywhere;
}

.annotations-table .cell-value {
  color: #334155;
  overflow-wrap: anywhere;
  white-space: pre-wrap;
}

.symbols-table {
  min-width: 820px;
}

.pointer-text {
  color: #1e3a5f;
  font-family: var(--font-mono);
  font-size: 0.69rem;
  overflow-wrap: anywhere;
}

.pointer-text--strong {
  font-weight: 650;
}

.cell-role {
  color: #475569;
  white-space: nowrap;
}

.cell-muted {
  color: #94a3b8;
}

.type-list,
.ref-list {
  display: inline-flex;
  flex-wrap: wrap;
  gap: 4px;
}

.type-badge {
  padding: 1px 6px;
  border: 1px solid;
  border-radius: 4px;
  font-family: var(--font-mono);
  font-size: 0.61rem;
  font-weight: 600;
  white-space: nowrap;
}

.type-badge--standard {
  background-color: #f1f5f9;
  border-color: #e2e8f0;
  color: #475569;
}

.type-badge--boolean {
  background-color: #f5f3ff;
  border-color: #ddd6fe;
  color: #6d28d9;
}

.type-badge--any {
  background-color: #f8fafc;
  border-color: #e2e8f0;
  color: #64748b;
  font-style: italic;
}

.ref-badge {
  display: inline-flex;
  align-items: center;
  gap: 3px;
  padding: 1px 6px;
  border: 1px solid;
  border-radius: 4px;
  font-family: var(--font-sans);
  font-size: 0.62rem;
  font-weight: 600;
  white-space: nowrap;
}

.ref-badge code {
  font-family: var(--font-mono);
  font-size: 0.6rem;
}

.ref-badge--target {
  background-color: #ecfdf5;
  border-color: #a7f3d0;
  color: #047857;
}

.ref-badge--source {
  background-color: #eff6ff;
  border-color: #bfdbfe;
  color: #1d4ed8;
}

.ref-badge--productive {
  background-color: #ecfdf5;
  border-color: #a7f3d0;
  color: #047857;
}

.ref-badge--acyclic {
  background-color: #f1f5f9;
  border-color: #e2e8f0;
  color: #475569;
}

.table-empty {
  padding: 18px 12px;
  color: #64748b;
  font-family: var(--font-sans);
  font-size: 0.76rem;
  text-align: center;
}

.tier-grid {
  display: grid;
  grid-template-columns: repeat(3, minmax(0, 1fr));
  gap: 14px;
  padding: 16px;
}

.tier-panel {
  display: flex;
  min-width: 0;
  max-width: 100%;
  flex-direction: column;
  overflow-x: auto;
  overflow-y: hidden;
  background-color: #f8fafc;
  border: 1px solid #e2e8f0;
  border-radius: 8px;
}

.tier-panel__header {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 8px;
  padding: 11px 13px 8px;
  background-color: #ffffff;
  border-bottom: 1px solid #e2e8f0;
}

.tier-panel__heading {
  min-width: 0;
}

.tier-label {
  display: inline-block;
  margin-bottom: 4px;
  padding: 1px 6px;
  border: 1px solid;
  border-radius: 4px;
  font-family: var(--font-mono);
  font-size: 0.59rem;
  font-weight: 700;
  letter-spacing: 0.04em;
  text-transform: uppercase;
}

.tier-label--tier-a {
  background-color: #eef2f7;
  border-color: #cbd5e1;
  color: #1e3a5f;
}

.tier-label--tier-b {
  background-color: #fffbeb;
  border-color: #fde68a;
  color: #b45309;
}

.tier-label--tier-c {
  background-color: #eff6ff;
  border-color: #bfdbfe;
  color: #1d4ed8;
}

.tier-panel__title {
  margin: 0;
  color: #1e293b;
  font-size: 0.78rem;
  font-weight: 650;
  line-height: 1.35;
}

.tier-panel__description {
  margin: 0;
  padding: 9px 13px;
  color: #64748b;
  font-size: 0.7rem;
  border-bottom: 1px solid #e2e8f0;
}

.tier-list {
  display: flex;
  flex-direction: column;
  gap: 0;
  margin: 0;
  padding: 0;
  list-style: none;
}

.tier-item {
  padding: 10px 13px;
  border-bottom: 1px solid #e2e8f0;
}

.tier-item:last-child {
  border-bottom: 0;
}

.tier-item__top {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 6px;
}

.tier-keyword {
  display: inline-block;
  padding: 1px 6px;
  border: 1px solid;
  border-radius: 4px;
  font-family: var(--font-mono);
  font-size: 0.62rem;
  font-weight: 650;
  white-space: nowrap;
}

.tier-keyword--a {
  background-color: #eef2f7;
  border-color: #cbd5e1;
  color: #1e3a5f;
}

.tier-keyword--b {
  background-color: #fffbeb;
  border-color: #fde68a;
  color: #b45309;
}

.tier-keyword--c {
  background-color: #eff6ff;
  border-color: #bfdbfe;
  color: #1d4ed8;
}

.strategy-badge {
  display: inline-block;
  padding: 1px 6px;
  background-color: #eff6ff;
  border: 1px solid #bfdbfe;
  border-radius: 4px;
  color: #1d4ed8;
  font-size: 0.6rem;
  font-weight: 600;
  line-height: 1.4;
}

.tier-item__detail {
  margin: 6px 0 4px;
  color: #334155;
  font-family: var(--font-mono);
  font-size: 0.68rem;
  overflow-wrap: anywhere;
}

.register-stack {
  display: flex;
  flex-direction: column;
  gap: 14px;
  padding: 16px;
}

.register-panel {
  margin: 0;
}

.mask-badge {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  flex: 0 0 auto;
  padding: 2px 8px;
  background-color: #fffbeb;
  border: 1px solid #fde68a;
  border-radius: 999px;
  color: #b45309;
  font-family: var(--font-mono);
  font-size: 0.63rem;
  font-weight: 650;
  white-space: nowrap;
}

.mask-badge__decimal {
  color: #d97706;
  font-weight: 600;
}

.register-table {
  min-width: 560px;
}

.register-table .cell-index {
  width: 56px;
  color: #94a3b8;
  text-align: right;
}

.register-table .cell-property {
  color: #1e3a5f;
  font-weight: 650;
  overflow-wrap: anywhere;
}

.cell-mono {
  color: #334155;
  font-family: var(--font-mono);
  white-space: nowrap;
}

.counter-bar {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 6px;
  padding: 9px 14px;
  background-color: #ffffff;
  border-top: 1px solid #e2e8f0;
}

.counter-bar__label {
  margin-right: 2px;
  color: #64748b;
  font-size: 0.64rem;
  font-weight: 600;
  letter-spacing: 0.03em;
  text-transform: uppercase;
}

.counter-badge {
  display: inline-block;
  padding: 1px 7px;
  background-color: #fffbeb;
  border: 1px solid #fde68a;
  border-radius: 999px;
  color: #b45309;
  font-family: var(--font-mono);
  font-size: 0.62rem;
  font-weight: 600;
  white-space: nowrap;
}

.neutral-state {
  margin: 16px;
  padding: 24px 18px;
  background-color: #f8fafc;
  border: 1px dashed #cbd5e1;
  border-radius: 8px;
  color: #64748b;
  font-size: 0.79rem;
  text-align: center;
}

.neutral-state code {
  padding: 0 4px;
  background-color: #f1f5f9;
  border-radius: 3px;
  color: #1e3a5f;
  font-family: var(--font-mono);
  font-size: 0.72rem;
  font-weight: 650;
}

.references-table {
  min-width: 760px;
}

.ref-target-cell {
  white-space: nowrap;
}

.ref-arrow {
  margin-right: 6px;
  color: #94a3b8;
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
  overflow-wrap: anywhere;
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

@media (max-width: 980px) {
  .tier-grid {
    grid-template-columns: minmax(0, 1fr);
  }

  .metric-grid--two {
    grid-template-columns: minmax(0, 1fr);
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

  .metric-grid {
    grid-template-columns: minmax(0, 1fr);
  }

  .panel {
    margin: 0 12px 12px;
  }

  .panel-bar {
    align-items: flex-start;
    flex-direction: column;
    gap: 6px;
  }

  .tier-grid {
    padding: 12px;
  }

  .register-stack {
    padding: 12px;
  }

  .card-footer {
    align-items: flex-start;
    flex-direction: column;
    gap: 3px;
  }

  .diagnostic {
    margin: 0 12px 12px;
  }
}

@media (max-width: 640px) {
  .view-heading {
    flex-direction: column;
    gap: 10px;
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

  .diagnostic__header {
    align-items: flex-start;
    flex-wrap: wrap;
  }

  .diagnostic__location {
    margin-left: 0;
  }

  .mask-badge {
    white-space: normal;
  }
}
</style>
