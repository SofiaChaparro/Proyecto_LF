<script setup>
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { API_URL } from '../api/analysisApi'
import { useAnalysisStore } from '../stores/analysisStore'

const WS_URL = API_URL.replace(/^http/, 'ws')

const { state, loadTestSuites } = useAnalysisStore()

// '' = todos los esquemas del formato elegido.
const schemaSlug = ref('')
const category = ref('')
const format = ref('')

// Solo se ofrecen los esquemas del formato seleccionado, para no combinar
// un esquema JSON con el filtro xsd (o al revés) y obtener 0 casos.
const schemaOptions = computed(() =>
  state.testSuites
    .filter((suite) => !format.value || suite.format === format.value)
    .map((suite) => ({ slug: suite.slug, name: suite.name || suite.slug, format: suite.format }))
)

watch(format, () => {
  if (schemaSlug.value && !schemaOptions.value.some((s) => s.slug === schemaSlug.value)) {
    schemaSlug.value = ''
  }
})

watch([schemaSlug, category, format], () => {
  loadCases()
})

onMounted(() => {
  loadTestSuites()
  loadCases()
})
const backend = ref('c')
const cases = ref([])
const results = ref([])
const summary = ref(null)
const running = ref(false)
const progress = ref('')
const error = ref('')
let socket = null

const statusClass = (status) => ({
  passed: 'status--passed',
  failed: 'status--failed',
  unsupported: 'status--unsupported',
  'resource-limit': 'status--resource',
  error: 'status--error'
}[status] || 'status--neutral')

async function loadCases() {
  error.value = ''
  try {
    const params = new URLSearchParams()
    if (schemaSlug.value) params.set('schema_slug', schemaSlug.value)
    if (category.value) params.set('category', category.value)
    if (format.value) params.set('format', format.value)
    const res = await fetch(`${API_URL}/api/tests/cases?${params.toString()}`)
    const payload = await res.json()
    if (!res.ok) throw new Error(payload?.detail || `HTTP ${res.status}`)
    cases.value = payload.cases || []
  } catch (e) {
    error.value = e instanceof Error ? e.message : 'No se pudieron cargar los casos'
  }
}

async function runTests() {
  running.value = true
  error.value = ''
  progress.value = 'Iniciando suite...'
  results.value = []
  summary.value = null
  try {
    socket = new WebSocket(`${WS_URL}/ws/tests`)
    await new Promise((resolve, reject) => {
      socket.onopen = resolve
      socket.onerror = reject
    })
    socket.send(JSON.stringify({
      action: 'run',
      schema_slug: schemaSlug.value || null,
      category: category.value || null,
      format: format.value || null,
      backend: backend.value,
      limit: 500
    }))
    await new Promise((resolve, reject) => {
      socket.onmessage = (event) => {
        const msg = JSON.parse(event.data)
        if (msg.event === 'suite_start') progress.value = `Suite: 0/${msg.total}`
        if (msg.event === 'suite_progress') progress.value = `Caso ${msg.index}/${msg.total}: ${msg.case_slug}`
        if (msg.event === 'case_done') progress.value = `Finalizado: ${msg.case_slug} -> ${msg.status}`
        if (msg.event === 'suite_done') progress.value = 'Suite completada'
        if (msg.event === 'result') {
          summary.value = msg.data
          results.value = msg.data.results || []
          resolve()
        }
        if (msg.error) {
          reject(new Error(msg.error))
        }
      }
      socket.onerror = reject
    })
  } catch (e) {
    error.value = e instanceof Error ? e.message : 'Error ejecutando la suite'
  } finally {
    if (socket) socket.close()
    socket = null
    running.value = false
  }
}

onBeforeUnmount(() => {
  if (socket) socket.close()
})

const counts = computed(() => ({
  total: summary.value?.total ?? 0,
  passed: summary.value?.passed ?? 0,
  failed: summary.value?.failed ?? 0,
  unsupported: summary.value?.unsupported ?? 0,
  resource: summary.value?.resource_limit ?? 0,
  errors: summary.value?.errors ?? 0
}))
</script>

<template>
  <section class="view">
    <header class="heading">
      <h2 class="title">Banco de pruebas</h2>
      <p class="desc">Ejecuta casos A-F por categoría/backend con comparación esperado vs real y métricas.</p>
    </header>

    <div class="filters">
      <select v-model="schemaSlug" class="input" aria-label="Esquema">
        <option value="">Todos los esquemas</option>
        <option v-for="s in schemaOptions" :key="s.slug" :value="s.slug">
          {{ s.name }}{{ format ? '' : ` (${s.format})` }}
        </option>
      </select>
      <select v-model="category" class="input">
        <option value="">Todas las categorías</option>
        <option v-for="c in ['A','B','C','D','E','F']" :key="c" :value="c">{{ c }}</option>
      </select>
      <select v-model="format" class="input">
        <option value="">json+xsd</option>
        <option value="json">json</option>
        <option value="xsd">xsd</option>
      </select>
      <select v-model="backend" class="input">
        <option value="c">C</option>
        <option value="rust">Rust</option>
        <option value="python">Python stream</option>
        <option value="all">Todos</option>
      </select>
      <button class="btn" @click="loadCases">Cargar casos</button>
      <button class="btn btn--primary" :disabled="running" @click="runTests">
        {{ running ? 'Ejecutando...' : 'Ejecutar suite' }}
      </button>
    </div>

    <p v-if="error" class="error">{{ error }}</p>
    <p v-if="progress" class="progress">{{ progress }}</p>
    <p class="meta">Casos cargados: {{ cases.length }}</p>

    <table v-if="cases.length > 0" class="table">
      <caption class="caption">Casos cargados</caption>
      <thead>
        <tr><th>Caso</th><th>Nombre</th><th>Cat.</th><th>Tipo</th><th>Formato</th><th>Válido esperado</th><th>Etapa esperada</th></tr>
      </thead>
      <tbody>
        <tr v-for="c in cases" :key="`${c.schema_slug}/${c.slug}`">
          <td>{{ c.slug }}</td>
          <td>{{ c.name }}</td>
          <td>{{ c.category }}</td>
          <td>{{ c.kind }}</td>
          <td>{{ c.format }}</td>
          <td>{{ c.expected_valid }}</td>
          <td>{{ c.expected_stage }}</td>
        </tr>
      </tbody>
    </table>

    <div v-if="summary" class="counts">
      <span>Total {{ counts.total }}</span>
      <span>Passed {{ counts.passed }}</span>
      <span>Failed {{ counts.failed }}</span>
      <span>Unsupported {{ counts.unsupported }}</span>
      <span>Resource-limit {{ counts.resource }}</span>
      <span>Errors {{ counts.errors }}</span>
    </div>

    <table class="table">
      <thead>
        <tr><th>Caso</th><th>Cat.</th><th>Backend</th><th>Esperado</th><th>Real</th><th>Estado</th><th>ns</th><th>Puntero</th></tr>
      </thead>
      <tbody>
        <tr v-for="r in results" :key="r.run_id">
          <td>{{ r.case_slug }}</td>
          <td>{{ r.category }}</td>
          <td>{{ r.backend }}</td>
          <td>{{ r.expected_valid }}</td>
          <td>{{ r.actual_accepted }}</td>
          <td><span class="status" :class="statusClass(r.status)">{{ r.status }}</span></td>
          <td>{{ r.metrics?.elapsed_ns ?? r.duration_ns }}</td>
          <td>{{ r.actual?.json_pointer }}</td>
        </tr>
        <tr v-if="results.length === 0">
          <td colspan="8" class="empty">Sin resultados.</td>
        </tr>
      </tbody>
    </table>
  </section>
</template>

<style scoped>
.view { display:flex; flex-direction:column; gap:16px; }
.heading h2 { margin:0; font-size:1.1rem; }
.desc { margin:4px 0 0; color:#64748b; font-size:.82rem; }
.filters { display:flex; flex-wrap:wrap; gap:8px; align-items:center; }
.input { padding:6px 8px; border:1px solid #cbd5e1; border-radius:6px; font-size:.75rem; }
.btn { padding:6px 10px; border:1px solid #cbd5e1; border-radius:6px; background:#fff; cursor:pointer; }
.btn--primary { background:#1e3a5f; color:#fff; border-color:#1e3a5f; }
.btn:disabled { opacity:.6; cursor:not-allowed; }
.error { color:#991b1b; }
.progress { color:#1d4ed8; font-size:.8rem; }
.meta { color:#64748b; font-size:.75rem; }
.counts { display:flex; flex-wrap:wrap; gap:12px; font-size:.78rem; color:#334155; }
.table { width:100%; border-collapse:collapse; font-family:monospace; font-size:.7rem; }
.table th,.table td { border:1px solid #e2e8f0; padding:6px 8px; }
.caption { text-align:left; font-family:inherit; font-size:.78rem; font-weight:600; color:#334155; padding-bottom:6px; }
.status { padding:2px 6px; border-radius:4px; font-size:.65rem; }
.status--passed { background:#ecfdf5; color:#047857; }
.status--failed { background:#fef2f2; color:#991b1b; }
.status--unsupported { background:#f1f5f9; color:#475569; }
.status--resource { background:#fffbeb; color:#b45309; }
.status--error { background:#fef2f2; color:#7f1d1d; }
.empty { text-align:center; color:#64748b; }
</style>
PY