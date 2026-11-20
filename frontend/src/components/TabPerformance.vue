<script setup>
import { computed, ref } from 'vue'
import { API_URL } from '../api/analysisApi'
import { useAnalysisStore } from '../stores/analysisStore'

const { state } = useAnalysisStore()

const schemaText = ref(state.analyzedSchemaText || state.schemaText)
const payloadText = ref('{"contract_id":"CTR-2026-001","amount":1250.5,"currency":"USD","active":true}')
const isRunning = ref(false)
const error = ref('')
const result = ref(null)

const compiledSchema = computed(() => schemaText.value)

async function runCompare() {
  isRunning.value = true
  error.value = ''
  result.value = null
  try {
    const response = await fetch(`${API_URL}/api/compare`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        schema_text: compiledSchema.value,
        payload_text: payloadText.value,
        chunk_size: 8192,
        max_stack: 512
      })
    })
    const payload = await response.json()
    if (!response.ok) throw new Error(payload?.detail || `HTTP ${response.status}`)
    result.value = payload
  } catch (e) {
    error.value = e instanceof Error ? e.message : 'Error comparando backends'
  } finally {
    isRunning.value = false
  }
}

const rows = computed(() => {
  if (!result.value) return []
  const backends = result.value.backends || {}
  return Object.entries(backends).map(([name, value]) => ({
    name,
    accepted: value.accepted,
    stage: value.stage,
    elapsed: value.metrics?.elapsed_ns ?? value.elapsed_ns,
    mbps: value.metrics?.mb_per_s ?? value.mb_per_s,
    tokens: value.metrics?.tokens ?? value.tokens_evaluated,
    maxStack: value.metrics?.max_stack ?? value.max_stack
  }))
})
</script>

<template>
  <section class="view">
    <header class="heading">
      <h2 class="title">Comparación de rendimiento</h2>
      <p class="desc">Ejecuta C, Rust, Python streaming, Python batch y baseline DOM sobre el mismo payload y muestra métricas reales.</p>
    </header>

    <div class="grid">
      <div class="col">
        <label class="label">Esquema</label>
        <textarea v-model="schemaText" class="area" rows="12"></textarea>
      </div>
      <div class="col">
        <label class="label">Payload</label>
        <textarea v-model="payloadText" class="area" rows="12"></textarea>
      </div>
    </div>

    <button class="btn" :disabled="isRunning" @click="runCompare">
      {{ isRunning ? 'Comparando...' : 'Comparar backends' }}
    </button>

    <p v-if="error" class="error">{{ error }}</p>

    <div v-if="result" class="result">
      <div class="meta">
        <span>Payload: {{ result.payload_bytes }} bytes</span>
        <span>Mismo payload: {{ result.same_payload ? 'Sí' : 'No' }}</span>
        <span>Speedup DOM/C: {{ result.comparison?.ratios?.speedup_baseline_over_native?.toFixed(2) ?? 'n/a' }}x</span>
      </div>
      <table class="table">
        <thead>
          <tr><th>Backend</th><th>Aceptado</th><th>Etapa</th><th>ns</th><th>MB/s</th><th>Tokens</th><th>Pila máx.</th></tr>
        </thead>
        <tbody>
          <tr v-for="row in rows" :key="row.name">
            <td>{{ row.name }}</td>
            <td :class="row.accepted ? 'ok' : 'bad'">{{ row.accepted }}</td>
            <td>{{ row.stage }}</td>
            <td>{{ row.elapsed }}</td>
            <td>{{ row.mbps ? row.mbps.toFixed(2) : 'n/a' }}</td>
            <td>{{ row.tokens }}</td>
            <td>{{ row.maxStack }}</td>
          </tr>
        </tbody>
      </table>
      <pre class="notes">{{ JSON.stringify(result.honesty, null, 2) }}</pre>
    </div>
  </section>
</template>

<style scoped>
.view { display:flex; flex-direction:column; gap:16px; }
.heading h2 { margin:0; font-size:1.1rem; }
.desc { margin:4px 0 0; color:#64748b; font-size:.82rem; }
.grid { display:grid; grid-template-columns:1fr 1fr; gap:12px; }
.label { display:block; font-size:.75rem; color:#64748b; margin-bottom:4px; }
.area { width:100%; font-family:monospace; font-size:.75rem; padding:8px; border:1px solid #cbd5e1; border-radius:6px; }
.btn { padding:8px 14px; background:#1e3a5f; color:#fff; border:0; border-radius:6px; cursor:pointer; }
.btn:disabled { opacity:.6; cursor:not-allowed; }
.error { color:#991b1b; }
.result { display:flex; flex-direction:column; gap:10px; }
.meta { display:flex; gap:16px; font-size:.75rem; color:#475569; }
.table { width:100%; border-collapse:collapse; font-family:monospace; font-size:.72rem; }
.table th,.table td { border:1px solid #e2e8f0; padding:6px 8px; }
.ok { color:#047857; }
.bad { color:#991b1b; }
.notes { background:#f8fafc; border:1px solid #e2e8f0; padding:8px; font-size:.7rem; overflow:auto; }
</style>
PY