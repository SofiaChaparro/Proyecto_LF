<script setup>
import { computed, onBeforeUnmount, onMounted, reactive, ref, watch } from 'vue'
import { API_URL } from '../api/analysisApi'
import { useAnalysisStore } from '../stores/analysisStore'

const { state } = useAnalysisStore()

const schemaText = ref(state.analyzedSchemaText || state.schemaText)
const SAMPLE_JSON_PAYLOAD = '{"contract_id":"CTR-2026-001","amount":1250.5,"currency":"USD","active":true}'
// En modo XSD no hay un payload de ejemplo válido para cualquier esquema: se parte del que
// esté en la pestaña "Valida payload" o de un cuadro vacío.
const payloadText = ref(state.lastPayloadText || (state.mode === 'xsd' ? '' : SAMPLE_JSON_PAYLOAD))

// La pestaña se mantiene en caché (KeepAlive), así que hay que seguir al esquema
// analizado y al payload de la pestaña "Valida payload" cuando cambian.
watch(
  () => state.analyzedSchemaText,
  (value) => {
    if (value) schemaText.value = value
  }
)
watch(
  () => state.lastPayloadText,
  (value) => {
    if (value) payloadText.value = value
  }
)
const isRunning = ref(false)
const error = ref('')
const result = ref(null)
const artifactInfo = ref(null)

const compiledSchema = computed(() => schemaText.value)
const canDownload = computed(
  () => compiledSchema.value.trim().length > 0 && !isRunning.value
)

const sourceState = reactive({ c: 'idle', rust: 'idle' })
const binaryState = reactive({ c: 'idle', rust: 'idle' })
const cardErrors = reactive({ c: '', rust: '' })
const cardErrorDetails = reactive({ c: '', rust: '' })
const cardNotices = reactive({ c: '', rust: '' })
const sourceBytes = reactive({ c: null, rust: null })
const compilers = reactive({ c: null, rust: null })
const copiedBlock = ref('')

let copyTimer = null

const intFormatter = new Intl.NumberFormat('en-US')
const twoDecimals = new Intl.NumberFormat('en-US', {
  minimumFractionDigits: 2,
  maximumFractionDigits: 2
})

const backendMeta = {
  c: { label: 'C99', note: 'nativo · streaming' },
  rust: { label: 'Rust', note: 'nativo · slice' },
  python_stream: { label: 'Python streaming', note: 'simulador incremental' },
  python_batch: { label: 'Python batch', note: 'lexer + DPDA' },
  dom_baseline: { label: 'DOM baseline', note: 'jsonschema' }
}

const stageLabels = {
  lexical: 'Léxico',
  syntax: 'Sintáctico',
  dpda: 'DPDA',
  resource: 'Recursos',
  unavailable: 'No disponible'
}

function toNumber(value) {
  return typeof value === 'number' && Number.isFinite(value) ? value : null
}

function formatInt(value) {
  return toNumber(value) === null ? '—' : intFormatter.format(value)
}

function formatDecimal(value) {
  return toNumber(value) === null ? '—' : twoDecimals.format(value)
}

function formatDuration(ns) {
  if (toNumber(ns) === null || ns < 0) return '—'
  if (ns < 1_000) return `${intFormatter.format(ns)} ns`
  if (ns < 1_000_000) return `${twoDecimals.format(ns / 1_000)} µs`
  if (ns < 1_000_000_000) return `${twoDecimals.format(ns / 1_000_000)} ms`
  return `${twoDecimals.format(ns / 1_000_000_000)} s`
}

function formatThroughput(mbps) {
  return toNumber(mbps) === null ? '—' : `${twoDecimals.format(mbps)} MB/s`
}

function formatBytes(bytes) {
  if (toNumber(bytes) === null) return '—'
  if (bytes < 1024) return `${intFormatter.format(bytes)} B`
  if (bytes < 1024 ** 2) return `${twoDecimals.format(bytes / 1024)} KiB`
  if (bytes < 1024 ** 3) return `${twoDecimals.format(bytes / 1024 ** 2)} MiB`
  return `${twoDecimals.format(bytes / 1024 ** 3)} GiB`
}

function formatRatio(value, suffix = '×') {
  return toNumber(value) === null ? '—' : `${twoDecimals.format(value)}${suffix}`
}

function sanitizeMessage(value) {
  return String(value ?? '')
    .replace(/\/tmp\/[^\s"']+/g, '[ruta temporal]')
    .replace(/\/home\/[^\s"']+/g, '[ruta local]')
    .replace(/\/var\/[^\s"']+/g, '[ruta interna]')
    .replace(/\/private\/[^\s"']+/g, '[ruta interna]')
}

function stageLabel(stage) {
  if (!stage) return '—'
  return stageLabels[stage] ?? stage
}

const rows = computed(() => {
  if (!result.value) return []
  const backends = result.value.backends ?? {}
  const mapped = Object.entries(backends).map(([name, value]) => {
    const metrics = value?.metrics ?? {}
    return {
      id: name,
      label: backendMeta[name]?.label ?? name,
      note: backendMeta[name]?.note ?? '',
      accepted: value?.accepted === true,
      stage: value?.stage ?? '',
      message: value?.message ?? '',
      elapsed: toNumber(metrics.elapsed_ns ?? value?.elapsed_ns),
      mbps: toNumber(metrics.mb_per_s ?? value?.mb_per_s),
      tokens: toNumber(metrics.tokens ?? value?.tokens_evaluated),
      maxStack: toNumber(metrics.max_stack ?? value?.max_stack)
    }
  })

  const elapsedValues = mapped
    .map((row) => row.elapsed)
    .filter((value) => value !== null && value > 0)
  const fastest = elapsedValues.length > 0 ? Math.min(...elapsedValues) : null

  const throughputValues = mapped
    .map((row) => row.mbps)
    .filter((value) => value !== null && value > 0)
  const maxThroughput = throughputValues.length > 0 ? Math.max(...throughputValues) : null

  return mapped.map((row) => {
    let bar = 0
    if (maxThroughput !== null && row.mbps !== null && row.mbps > 0) {
      bar = Math.max(4, Math.round((row.mbps / maxThroughput) * 100))
    } else if (row.elapsed !== null && row.elapsed > 0 && fastest !== null) {
      bar = Math.max(4, Math.round((fastest / row.elapsed) * 100))
    }

    return {
      ...row,
      fastest: row.elapsed !== null && row.elapsed === fastest,
      bar
    }
  })
})

const payloadBytes = computed(() => result.value?.payload_bytes ?? null)
const speedup = computed(
  () => result.value?.comparison?.ratios?.speedup_baseline_over_native ?? null
)

const methodNotes = computed(() => {
  if (!result.value) return []
  const honesty = result.value.honesty ?? {}
  const comparability = result.value.comparison?.comparability ?? {}
  const ratios = result.value.comparison?.ratios ?? {}
  const notes = []

  if (honesty.same_payload_bytes !== undefined) {
    notes.push({
      label: 'Mismo payload',
      value: `${formatInt(honesty.same_payload_bytes)} bytes idénticos para todos los backends.`
    })
  }
  if (honesty.dpda_subset) {
    notes.push({ label: 'Cobertura del DPDA', value: honesty.dpda_subset })
  }
  if (honesty.unsupported_constructs) {
    notes.push({ label: 'Constructos parciales', value: honesty.unsupported_constructs })
  }
  if (honesty.native_memory) {
    notes.push({ label: 'Memoria nativa', value: honesty.native_memory })
  }
  if (honesty.rust) {
    notes.push({ label: 'Backend Rust', value: honesty.rust })
  }
  if (comparability.note) {
    notes.push({ label: 'Comparabilidad', value: comparability.note })
  }
  if (ratios.throughput_baseline_over_native !== undefined) {
    notes.push({
      label: 'Ratio de throughput',
      value: `Baseline / nativo = ${formatRatio(ratios.throughput_baseline_over_native)}`
    })
  }
  if (ratios.memory_baseline_over_native !== undefined) {
    notes.push({
      label: 'Ratio de memoria',
      value: `Baseline / nativo = ${formatRatio(ratios.memory_baseline_over_native)}`
    })
  }
  return notes
})

const staticTableBytes = computed(
  () =>
    result.value?.schema?.static_table_bytes ??
    artifactInfo.value?.static_table_bytes ??
    null
)

const C_EXAMPLE = String.raw`#include <stdio.h>
#include <string.h>
#include "schema_validator.h"

int main(void) {
    static const char payload[] =
        "{\"contract_id\":\"CTR-2026-001\",\"amount\":1250.5,"
        "\"currency\":\"USD\",\"active\":true}";

    dpda_ctx_t *ctx = dpda_init(512u,
                                64u * 1024u * 1024u,
                                10000000u,
                                30000000u);
    if (ctx == NULL) {
        fprintf(stderr, "No se pudo crear el contexto DPDA\n");
        return 1;
    }

    const size_t total = strlen(payload);
    size_t offset = 0;
    int rc = 0;

    while (offset < total) {
        size_t remaining = total - offset;
        uint32_t chunk = (uint32_t)(remaining > 7u ? 7u : remaining);
        rc = dpda_feed(ctx, (const uint8_t *)payload + offset, chunk);
        if (rc != 0) {
            break;
        }
        offset += chunk;
    }

    if (rc == 0) {
        rc = dpda_finish(ctx);
    }

    dpda_result_t result;
    dpda_get_result(ctx, &result);

    printf("accepted=%d\n", result.accepted);
    printf("tropical_weight=%d\n", result.weight);
    printf("error_code=%d\n", result.code);
    printf("error_byte_offset=%llu\n", (unsigned long long)result.error_offset);
    printf("json_pointer=%s\n", dpda_format_pointer(&result));
    printf("message=%s\n", result.message);

    dpda_destroy(ctx);
    return result.accepted ? 0 : 1;
}`

const RUST_EXAMPLE = String.raw`#[path = "../src/lib.rs"]
mod validator;

use std::ffi::CStr;

fn main() {
    let payload = br#"{"contract_id":"CTR-2026-001","amount":1250.5,"currency":"USD","active":true}"#;

    // El runtime actual valida un slice completo. Acumula los chunks de tu
    // lector y llama a dpda_validate una sola vez al cerrar el flujo.
    let mut out: validator::DpdaResult = unsafe { std::mem::zeroed() };
    let rc = unsafe {
        validator::dpda_validate(
            payload.as_ptr(),
            payload.len(),
            512,
            64 * 1024 * 1024,
            10_000_000,
            30_000_000,
            &mut out,
        )
    };

    let pointer = unsafe {
        CStr::from_ptr(out.pointer.as_ptr() as *const std::os::raw::c_char)
    }
    .to_string_lossy();

    println!("rc={rc}");
    println!("accepted={}", out.accepted);
    println!("tropical_weight={}", out.weight);
    println!("error_code={}", out.code);
    println!("error_byte_offset={}", out.error_offset);
    println!("json_pointer={pointer}");
}`

const cards = computed(() => [
  {
    id: 'c',
    title: 'C99',
    badge: 'C-ABI',
    subtitle: 'Freestanding · Cero heap · Streaming por chunks',
    chips: ['C99 puro', 'Cero malloc/free', 'Stack fijo', 'gcc / clang'],
    sourceLabel: 'schema_validator.c + .h',
    note: 'El contexto es estático y no reentrante: usa una instancia por hilo o serializa el acceso.',
    codeBlocks: [
      {
        id: 'c-compile',
        label: 'Compilación de la biblioteca compartida',
        code: 'gcc -std=c99 -O3 -D_POSIX_C_SOURCE=200809L -shared -fPIC schema_validator.c -o libvalidator.so -lm'
      },
      {
        id: 'c-static',
        label: 'Enlazado estático con el ejemplo',
        code: 'gcc -std=c99 -O3 -D_POSIX_C_SOURCE=200809L schema_validator.c example.c -o validator -lm'
      },
      {
        id: 'c-example',
        label: 'Integración completa en C99',
        code: C_EXAMPLE
      }
    ]
  },
  {
    id: 'rust',
    title: 'Rust',
    badge: 'cdylib',
    subtitle: 'FFI · Validación zero-copy sobre slice',
    chips: ['repr(C)', 'Zero-copy', 'cdylib / rlib', 'Cargo'],
    sourceLabel: 'src/lib.rs + Cargo.toml',
    note: 'El runtime actual usa std (catch_unwind) y valida un slice completo; no es #![no_std] ni expone feed/finish incrementales.',
    codeBlocks: [
      {
        id: 'rust-compile',
        label: 'Compilación con Cargo',
        code: 'cargo build --release\n# target/release/libdpda_validator.so'
      },
      {
        id: 'rust-rustc',
        label: 'Compilación directa con rustc',
        code: 'rustc --edition 2021 --crate-type cdylib -O src/lib.rs -o libdpda_validator.so'
      },
      {
        id: 'rust-example',
        label: 'Integración completa en Rust',
        code: RUST_EXAMPLE
      }
    ]
  }
])

function compilerLabel(target) {
  const info = compilers[target]
  if (!info) return 'Comprobando compilador…'
  if (info.available) return `${info.compiler} disponible`
  return `${info.compiler} no instalado`
}

function compilerTone(target) {
  const info = compilers[target]
  if (!info) return 'neutral'
  return info.available ? 'ok' : 'warn'
}

async function readError(response) {
  let payload = null
  try {
    payload = await response.json()
  } catch {
    payload = null
  }
  const detail = payload?.detail
  const message =
    typeof detail === 'string'
      ? detail
      : detail?.message || payload?.message || `HTTP ${response.status}`
  const error = new Error(sanitizeMessage(message))
  error.status = response.status
  error.stderr = sanitizeMessage(detail?.stderr || '')
  return error
}

async function postBlob(path, body) {
  const response = await fetch(`${API_URL}${path}`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(body)
  })
  if (!response.ok) {
    throw await readError(response)
  }
  return {
    blob: await response.blob(),
    filename: filenameFromResponse(response)
  }
}

function filenameFromResponse(response) {
  const header = response.headers.get('Content-Disposition') || ''
  const match = /filename="?([^";]+)"?/i.exec(header)
  return match ? match[1] : ''
}

function triggerDownload(blob, fallbackName) {
  const url = URL.createObjectURL(blob)
  const link = document.createElement('a')
  link.href = url
  link.download = fallbackName
  document.body.appendChild(link)
  link.click()
  link.remove()
  window.setTimeout(() => URL.revokeObjectURL(url), 0)
}

async function runCompare() {
  isRunning.value = true
  error.value = ''
  result.value = null
  try {
    const response = await fetch(`${API_URL}/api/compare`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        mode: state.mode,
        schema_text: compiledSchema.value,
        payload_text: payloadText.value,
        chunk_size: 8192,
        max_stack: 512
      })
    })
    const payload = await response.json()
    if (!response.ok) {
      throw new Error(
        sanitizeMessage(
          typeof payload?.detail === 'string'
            ? payload.detail
            : payload?.detail?.message || `HTTP ${response.status}`
        )
      )
    }
    result.value = payload
  } catch (e) {
    error.value = e instanceof Error ? e.message : 'Error comparando backends'
  } finally {
    isRunning.value = false
  }
}

async function downloadSource(target) {
  if (!canDownload.value) return
  sourceState[target] = 'loading'
  cardErrors[target] = ''
  cardErrorDetails[target] = ''
  cardNotices[target] = ''
  try {
    const { blob, filename } = await postBlob('/api/generate-code/source.zip', {
      mode: state.mode,
      schema_text: compiledSchema.value,
      target
    })
    sourceBytes[target] = blob.size
    triggerDownload(
      blob,
      filename || (target === 'c' ? 'schema_validator_c.zip' : 'dpda_validator_rust.zip')
    )
    cardNotices[target] = 'Código fuente descargado con README y ejemplo.'
  } catch (e) {
    cardErrors[target] = e instanceof Error ? e.message : 'No se pudo descargar el código fuente.'
    cardErrorDetails[target] = e?.stderr || ''
  } finally {
    sourceState[target] = 'idle'
  }
}

async function downloadBinary(target) {
  if (!canDownload.value) return
  binaryState[target] = 'loading'
  cardErrors[target] = ''
  cardErrorDetails[target] = ''
  cardNotices[target] = ''
  try {
    const { blob, filename } = await postBlob('/api/generate-code/binary', {
      mode: state.mode,
      schema_text: compiledSchema.value,
      target
    })
    triggerDownload(
      blob,
      filename || (target === 'c' ? 'libschema_validator.so' : 'libdpda_validator.so')
    )
    cardNotices[target] = 'Binario compilado descargado.'
  } catch (e) {
    cardErrors[target] = e instanceof Error ? e.message : 'No se pudo compilar el artefacto.'
    cardErrorDetails[target] = e?.stderr || ''
  } finally {
    binaryState[target] = 'idle'
  }
}

async function copyCode(block) {
  try {
    await navigator.clipboard.writeText(block.code)
    copiedBlock.value = block.id
    if (copyTimer) clearTimeout(copyTimer)
    copyTimer = window.setTimeout(() => {
      copiedBlock.value = ''
    }, 1600)
  } catch {
    copiedBlock.value = ''
  }
}

async function loadCompilers() {
  try {
    const response = await fetch(`${API_URL}/api/generate-code/compilers`)
    if (!response.ok) return
    const payload = await response.json()
    compilers.c = payload?.c ?? null
    compilers.rust = payload?.rust ?? null
  } catch {
    // La tarjeta sigue operativa: el aviso aparecerá al compilar.
  }
}

async function loadArtifactInfo() {
  if (!compiledSchema.value.trim()) return
  try {
    const response = await fetch(`${API_URL}/api/compile`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ mode: state.mode, schema_text: compiledSchema.value, backend: 'python' })
    })
    if (!response.ok) return
    artifactInfo.value = await response.json()
  } catch {
    // El tamaño de tablas es informativo; no bloquea la sección.
  }
}

onMounted(() => {
  loadCompilers()
  loadArtifactInfo()
})

onBeforeUnmount(() => {
  if (copyTimer) clearTimeout(copyTimer)
})
</script>

<template>
  <section class="view">
    <header class="heading">
      <div>
        <h2 class="title">Comparación de rendimiento</h2>
        <p class="desc">
          Ejecuta C, Rust, Python streaming, Python batch y baseline DOM sobre el mismo payload
          y compara métricas medidas, no estimadas.
        </p>
      </div>
      <span class="status-badge">Benchmark en vivo</span>
    </header>

    <div class="editors">
      <div class="editor-card">
        <div class="editor-card__head">
          <label class="label" for="perf-schema">Esquema</label>
          <span class="editor-hint">JSON Schema activo</span>
        </div>
        <textarea
          id="perf-schema"
          v-model="schemaText"
          class="area"
          rows="12"
          spellcheck="false"
        ></textarea>
      </div>
      <div class="editor-card">
        <div class="editor-card__head">
          <label class="label" for="perf-payload">Payload</label>
          <span class="editor-hint">Mismo documento para todos</span>
        </div>
        <textarea
          id="perf-payload"
          v-model="payloadText"
          class="area"
          rows="12"
          spellcheck="false"
        ></textarea>
      </div>
    </div>

    <div class="toolbar">
      <button class="btn btn--primary" type="button" :disabled="isRunning" @click="runCompare">
        {{ isRunning ? 'Comparando…' : 'Comparar backends' }}
      </button>
      <span v-if="isRunning" class="toolbar-hint">Ejecutando validadores nativos y baseline…</span>
    </div>

    <p v-if="error" class="alert alert--error" role="alert">{{ error }}</p>

    <section v-if="result" class="analysis-card results">
      <header class="card-head">
        <div>
          <h3 class="card-title">Resultados del benchmark</h3>
          <p class="card-subtitle">Tiempos y throughput medidos sobre el payload actual.</p>
        </div>
        <span class="card-count">{{ rows.length }} backends</span>
      </header>

      <dl class="meta-grid">
        <div class="meta-item">
          <dt>Payload</dt>
          <dd>{{ formatInt(payloadBytes) }} bytes</dd>
        </div>
        <div class="meta-item">
          <dt>Mismo documento</dt>
          <dd>{{ result.same_payload ? 'Sí' : 'No' }}</dd>
        </div>
        <div class="meta-item">
          <dt>Speedup DOM / nativo</dt>
          <dd>{{ formatRatio(speedup) }}</dd>
        </div>
        <div class="meta-item">
          <dt>Tablas estáticas</dt>
          <dd>{{ formatBytes(staticTableBytes) }}</dd>
        </div>
      </dl>

      <div class="table-wrap">
        <table class="table">
          <caption class="sr-only">
            Comparación de backends por estado, etapa, tiempo, throughput, tokens y pila máxima
          </caption>
          <thead>
            <tr>
              <th scope="col">Backend</th>
              <th scope="col">Estado</th>
              <th scope="col">Etapa</th>
              <th scope="col" class="num">Tiempo</th>
              <th scope="col" class="num">Rendimiento</th>
              <th scope="col" class="num">Tokens</th>
              <th scope="col" class="num">Pila máx.</th>
            </tr>
          </thead>
          <tbody>
            <tr
              v-for="row in rows"
              :key="row.id"
              :class="{ 'row--fastest': row.fastest }"
            >
              <td>
                <div class="backend-cell">
                  <span class="backend-name">{{ row.label }}</span>
                  <span v-if="row.fastest" class="badge badge--fast">Más rápido</span>
                </div>
                <span v-if="row.note" class="backend-note">{{ row.note }}</span>
              </td>
              <td>
                <span
                  class="badge"
                  :class="row.accepted ? 'badge--ok' : 'badge--bad'"
                  :title="row.message || undefined"
                >
                  {{ row.accepted ? 'Aceptado' : 'Rechazado' }}
                </span>
              </td>
              <td :class="{ 'cell-missing': !row.stage }">{{ stageLabel(row.stage) }}</td>
              <td class="num" :class="{ 'cell-missing': row.elapsed === null }">
                {{ formatDuration(row.elapsed) }}
              </td>
              <td class="num speed-cell" :class="{ 'cell-missing': row.mbps === null }">
                <span>{{ formatThroughput(row.mbps) }}</span>
                <span
                  v-if="row.bar > 0"
                  class="meter"
                  :title="`${row.label}: ${formatThroughput(row.mbps)}`"
                  aria-hidden="true"
                >
                  <span class="meter__fill" :style="{ width: `${row.bar}%` }"></span>
                </span>
              </td>
              <td class="num" :class="{ 'cell-missing': row.tokens === null }">
                {{ formatInt(row.tokens) }}
              </td>
              <td class="num" :class="{ 'cell-missing': row.maxStack === null }">
                {{ formatInt(row.maxStack) }}
              </td>
            </tr>
            <tr v-if="rows.length === 0">
              <td colspan="7" class="table-empty">El backend no devolvió resultados.</td>
            </tr>
          </tbody>
        </table>
      </div>

      <details v-if="methodNotes.length > 0" class="method-notes">
        <summary>Notas metodológicas del benchmark</summary>
        <dl class="notes-list">
          <div v-for="note in methodNotes" :key="note.label" class="notes-item">
            <dt>{{ note.label }}</dt>
            <dd>{{ note.value }}</dd>
          </div>
        </dl>
      </details>
    </section>

    <section class="analysis-card downloads" aria-labelledby="downloads-title">
      <header class="card-head">
        <div>
          <h3 id="downloads-title" class="card-title">Descarga e integración de validadores nativos</h3>
          <p class="card-subtitle">
            Fuente listo para compilar, binario generado en el servidor y guía de integración real.
          </p>
        </div>
        <span class="card-count">C99 · Rust</span>
      </header>

      <div class="native-grid">
        <article v-for="card in cards" :key="card.id" class="native-card">
          <header class="native-card__head">
            <div class="native-card__identity">
              <div class="native-card__title-row">
                <h4 class="native-card__title">{{ card.title }}</h4>
                <span class="lang-badge">{{ card.badge }}</span>
              </div>
              <p class="native-card__subtitle">{{ card.subtitle }}</p>
              <ul class="chip-list">
                <li v-for="chip in card.chips" :key="chip">{{ chip }}</li>
              </ul>
            </div>
            <span class="compiler-status" :class="`compiler-status--${compilerTone(card.id)}`">
              <span class="compiler-dot" aria-hidden="true"></span>
              {{ compilerLabel(card.id) }}
            </span>
          </header>

          <dl class="native-meta">
            <div>
              <dt>Archivos fuente</dt>
              <dd>{{ card.sourceLabel }}</dd>
            </div>
            <div>
              <dt>Tablas estáticas</dt>
              <dd>{{ formatBytes(staticTableBytes) }}</dd>
            </div>
            <div>
              <dt>Fuente descargada</dt>
              <dd>{{ formatBytes(sourceBytes[card.id]) }}</dd>
            </div>
          </dl>

          <p class="native-note">{{ card.note }}</p>

          <div class="card-actions">
            <button
              class="btn btn--primary"
              type="button"
              :disabled="!canDownload || sourceState[card.id] === 'loading'"
              @click="downloadSource(card.id)"
            >
              {{ sourceState[card.id] === 'loading' ? 'Generando…' : 'Descargar código fuente' }}
            </button>
            <button
              class="btn btn--secondary"
              type="button"
              :disabled="
                !canDownload ||
                binaryState[card.id] === 'loading' ||
                compilers[card.id]?.available === false
              "
              @click="downloadBinary(card.id)"
            >
              {{
                binaryState[card.id] === 'loading'
                  ? 'Compilando…'
                  : 'Compilar y descargar binario'
              }}
            </button>
          </div>

          <p
            v-if="compilers[card.id]?.available === false"
            class="alert alert--warning"
            role="status"
          >
            {{ compilers[card.id].compiler }} no está instalado en el servidor. Descarga el código
            fuente y compílalo localmente.
          </p>

          <p v-if="cardErrors[card.id]" class="alert alert--error" role="alert">
            {{ cardErrors[card.id] }}
            <details v-if="cardErrorDetails[card.id]" class="error-details">
              <summary>Detalle del compilador</summary>
              <pre>{{ cardErrorDetails[card.id] }}</pre>
            </details>
          </p>

          <p v-if="cardNotices[card.id]" class="alert alert--ok" role="status">
            {{ cardNotices[card.id] }}
          </p>

          <div class="code-list">
            <div v-for="block in card.codeBlocks" :key="block.id" class="code-block">
              <div class="code-block__bar">
                <span class="code-block__label">{{ block.label }}</span>
                <button class="copy-btn" type="button" @click="copyCode(block)">
                  {{ copiedBlock === block.id ? 'Copiado' : 'Copiar' }}
                </button>
              </div>
              <pre class="code-block__pre" tabindex="0"><code>{{ block.code }}</code></pre>
            </div>
          </div>
        </article>
      </div>
    </section>
  </section>
</template>

<style scoped>
.view {
  display: flex;
  flex-direction: column;
  gap: 18px;
}

.heading {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 16px;
}

.title {
  margin: 0;
  font-size: 1.15rem;
  letter-spacing: -0.01em;
}

.desc {
  max-width: 62ch;
  margin: 5px 0 0;
  color: var(--color-text-secondary);
  font-size: 0.84rem;
}

.status-badge,
.card-count {
  flex-shrink: 0;
  padding: 4px 10px;
  border: 1px solid var(--color-border);
  border-radius: 999px;
  background-color: var(--color-surface);
  color: var(--color-text-secondary);
  font-size: 0.72rem;
  font-weight: 600;
  white-space: nowrap;
}

.editors {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 14px;
}

.editor-card {
  min-width: 0;
  padding: 12px;
  border: 1px solid var(--color-border);
  border-radius: var(--radius-md);
  background-color: var(--color-surface);
}

.editor-card__head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
  margin-bottom: 7px;
}

.label {
  color: var(--color-text);
  font-size: 0.78rem;
  font-weight: 600;
}

.editor-hint {
  color: var(--color-text-muted);
  font-size: 0.7rem;
}

.area {
  width: 100%;
  min-height: 220px;
  padding: 10px 12px;
  border: 1px solid var(--color-border-strong);
  border-radius: var(--radius-sm);
  background-color: var(--color-surface-muted);
  font-family: var(--font-mono);
  font-size: 0.75rem;
  line-height: 1.55;
  resize: vertical;
}

.area:focus {
  border-color: var(--color-accent);
  outline: 2px solid var(--color-accent-soft);
  outline-offset: 0;
}

.toolbar {
  display: flex;
  align-items: center;
  gap: 0.75rem;
}

.toolbar-hint {
  color: var(--color-text-muted);
  font-size: 0.75rem;
}

.btn {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  gap: 0.5rem;
  min-height: 36px;
  padding: 8px 14px;
  border: 1px solid transparent;
  border-radius: var(--radius-sm);
  font-size: 0.8rem;
  font-weight: 600;
  line-height: 1.2;
  transition:
    background-color 120ms ease,
    border-color 120ms ease,
    color 120ms ease,
    box-shadow 120ms ease;
}

.btn--primary {
  background-color: var(--color-accent);
  color: #ffffff;
}

.btn--primary:hover:not(:disabled) {
  background-color: var(--color-accent-strong);
}

.btn--secondary {
  border-color: var(--color-border-strong);
  background-color: var(--color-surface);
  color: var(--color-accent-strong);
}

.btn--secondary:hover:not(:disabled) {
  border-color: var(--color-accent);
  background-color: var(--color-accent-soft);
}

.btn:disabled {
  opacity: 0.55;
  cursor: not-allowed;
}

.btn:focus-visible {
  outline: 2px solid var(--color-accent);
  outline-offset: 2px;
}

.analysis-card {
  border: 1px solid var(--color-border);
  border-radius: var(--radius-lg);
  background-color: var(--color-surface);
  overflow: hidden;
}

.results,
.downloads {
  display: flex;
  flex-direction: column;
}

.card-head {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 14px;
  padding: 16px 18px 14px;
  border-bottom: 1px solid var(--color-border);
}

.card-title {
  margin: 0;
  font-size: 0.95rem;
}

.card-subtitle {
  margin: 3px 0 0;
  color: var(--color-text-secondary);
  font-size: 0.78rem;
}

.meta-grid {
  display: grid;
  grid-template-columns: repeat(4, minmax(0, 1fr));
  gap: 1px;
  margin: 0;
  padding: 0;
  background-color: var(--color-border);
}

.meta-item {
  min-width: 0;
  padding: 11px 14px;
  background-color: var(--color-surface-muted);
}

.meta-item dt {
  color: var(--color-text-muted);
  font-size: 0.68rem;
  font-weight: 600;
  letter-spacing: 0.03em;
  text-transform: uppercase;
}

.meta-item dd {
  margin: 3px 0 0;
  font-family: var(--font-mono);
  font-size: 0.8rem;
  font-variant-numeric: tabular-nums;
}

.table-wrap {
  width: 100%;
  overflow-x: auto;
  padding: 14px 16px 4px;
}

.table {
  width: 100%;
  min-width: 720px;
  border-collapse: collapse;
  font-size: 0.78rem;
}

.table th,
.table td {
  padding: 9px 10px;
  border-bottom: 1px solid var(--color-border);
  text-align: left;
  vertical-align: middle;
}

.table th {
  background-color: var(--color-surface-muted);
  color: var(--color-text-muted);
  font-size: 0.68rem;
  font-weight: 700;
  letter-spacing: 0.03em;
  text-transform: uppercase;
  white-space: nowrap;
}

.table th.num,
.table td.num {
  text-align: right;
}

.table td.num {
  font-family: var(--font-mono);
  font-variant-numeric: tabular-nums;
  white-space: nowrap;
}

.table tbody tr:hover {
  background-color: var(--color-surface-muted);
}

.row--fastest {
  background-color: var(--color-success-bg);
}

.row--fastest:hover {
  background-color: var(--color-success-bg);
}

.backend-cell {
  display: flex;
  align-items: center;
  gap: 7px;
}

.backend-name {
  font-weight: 600;
}

.backend-note {
  display: block;
  margin-top: 1px;
  color: var(--color-text-muted);
  font-size: 0.7rem;
}

.badge {
  display: inline-flex;
  align-items: center;
  padding: 2px 8px;
  border: 1px solid transparent;
  border-radius: 999px;
  font-size: 0.68rem;
  font-weight: 700;
  white-space: nowrap;
}

.badge--ok {
  border-color: var(--color-success-border);
  background-color: var(--color-success-bg);
  color: var(--color-success);
}

.badge--bad {
  border-color: var(--color-error-border);
  background-color: var(--color-error-bg);
  color: var(--color-error-strong);
}

.badge--fast {
  border-color: var(--color-accent);
  background-color: var(--color-accent-soft);
  color: var(--color-accent-strong);
}

.cell-missing {
  color: var(--color-text-muted);
  text-align: center !important;
}

.speed-cell {
  min-width: 130px;
}

.meter {
  display: block;
  width: 100%;
  height: 4px;
  margin-top: 4px;
  overflow: hidden;
  border-radius: 999px;
  background-color: var(--color-surface-sunken);
}

.meter__fill {
  display: block;
  height: 100%;
  border-radius: inherit;
  background: linear-gradient(90deg, var(--color-accent), #5b8fb3);
}

.table-empty {
  padding: 18px;
  color: var(--color-text-muted);
  text-align: center;
}

.method-notes {
  margin: 12px 16px 16px;
  padding: 10px 12px;
  border: 1px solid var(--color-border);
  border-radius: var(--radius-sm);
  background-color: var(--color-surface-muted);
}

.method-notes summary {
  cursor: pointer;
  color: var(--color-text-secondary);
  font-size: 0.78rem;
  font-weight: 600;
}

.notes-list {
  display: grid;
  gap: 8px;
  margin: 10px 0 0;
}

.notes-item {
  display: grid;
  grid-template-columns: minmax(120px, 180px) minmax(0, 1fr);
  gap: 10px;
}

.notes-item dt {
  color: var(--color-text-muted);
  font-size: 0.72rem;
  font-weight: 600;
}

.notes-item dd {
  margin: 0;
  color: var(--color-text-secondary);
  font-size: 0.75rem;
}

.downloads {
  padding-bottom: 16px;
}

.native-grid {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 16px;
  padding: 16px;
}

.native-card {
  display: flex;
  min-width: 0;
  flex-direction: column;
  gap: 12px;
  padding: 16px;
  border: 1px solid var(--color-border);
  border-radius: var(--radius-md);
  background-color: var(--color-surface);
}

.native-card__head {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 12px;
}

.native-card__identity {
  min-width: 0;
}

.native-card__title-row {
  display: flex;
  align-items: center;
  gap: 8px;
}

.native-card__title {
  margin: 0;
  font-size: 0.98rem;
}

.lang-badge {
  padding: 2px 7px;
  border: 1px solid var(--color-border-strong);
  border-radius: 999px;
  color: var(--color-text-secondary);
  font-family: var(--font-mono);
  font-size: 0.66rem;
  font-weight: 600;
}

.native-card__subtitle {
  margin: 3px 0 0;
  color: var(--color-text-secondary);
  font-size: 0.76rem;
}

.chip-list {
  display: flex;
  flex-wrap: wrap;
  gap: 5px;
  margin: 8px 0 0;
  padding: 0;
  list-style: none;
}

.chip-list li {
  padding: 2px 7px;
  border: 1px solid var(--color-border);
  border-radius: 999px;
  background-color: var(--color-surface-muted);
  color: var(--color-text-secondary);
  font-size: 0.67rem;
  font-weight: 600;
}

.compiler-status {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  flex-shrink: 0;
  padding: 3px 8px;
  border: 1px solid var(--color-border);
  border-radius: 999px;
  color: var(--color-text-secondary);
  font-size: 0.68rem;
  font-weight: 600;
  white-space: nowrap;
}

.compiler-dot {
  width: 6px;
  height: 6px;
  border-radius: 50%;
  background-color: var(--color-text-muted);
}

.compiler-status--ok {
  border-color: var(--color-success-border);
  background-color: var(--color-success-bg);
  color: var(--color-success);
}

.compiler-status--ok .compiler-dot {
  background-color: var(--color-success);
}

.compiler-status--warn {
  border-color: var(--color-error-border);
  background-color: var(--color-error-bg);
  color: var(--color-error-strong);
}

.compiler-status--warn .compiler-dot {
  background-color: var(--color-error-strong);
}

.native-meta {
  display: grid;
  grid-template-columns: repeat(3, minmax(0, 1fr));
  gap: 8px;
  margin: 0;
  padding: 10px 12px;
  border: 1px solid var(--color-border);
  border-radius: var(--radius-sm);
  background-color: var(--color-surface-muted);
}

.native-meta dt {
  color: var(--color-text-muted);
  font-size: 0.66rem;
  font-weight: 600;
  text-transform: uppercase;
  letter-spacing: 0.03em;
}

.native-meta dd {
  margin: 2px 0 0;
  font-family: var(--font-mono);
  font-size: 0.72rem;
  overflow-wrap: anywhere;
}

.native-note {
  margin: 0;
  color: var(--color-text-secondary);
  font-size: 0.74rem;
  line-height: 1.5;
}

.card-actions {
  display: flex;
  flex-wrap: wrap;
  gap: 0.75rem;
}

.card-actions .btn {
  flex: 1 1 180px;
}

.alert {
  margin: 0;
  padding: 8px 10px;
  border: 1px solid transparent;
  border-radius: var(--radius-sm);
  font-size: 0.75rem;
  line-height: 1.5;
}

.alert--error {
  border-color: var(--color-error-border);
  background-color: var(--color-error-bg);
  color: var(--color-error-strong);
}

.alert--warning {
  border-color: #ead9b8;
  background-color: #fbf6ea;
  color: #7a5a1e;
}

.alert--ok {
  border-color: var(--color-success-border);
  background-color: var(--color-success-bg);
  color: var(--color-success);
}

.error-details {
  margin-top: 7px;
}

.error-details summary {
  cursor: pointer;
  font-size: 0.72rem;
  font-weight: 600;
}

.error-details pre {
  max-height: 180px;
  margin: 6px 0 0;
  overflow: auto;
  padding: 8px;
  border-radius: var(--radius-sm);
  background-color: var(--color-surface);
  color: var(--color-text);
  font-family: var(--font-mono);
  font-size: 0.68rem;
  white-space: pre-wrap;
}

.code-list {
  display: grid;
  gap: 10px;
}

.code-block {
  overflow: hidden;
  border: 1px solid #1f2a37;
  border-radius: var(--radius-sm);
  background-color: #0f172a;
}

.code-block__bar {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
  padding: 7px 10px;
  border-bottom: 1px solid #1f2a37;
  background-color: #111c2e;
}

.code-block__label {
  overflow: hidden;
  color: #cbd5e1;
  font-size: 0.7rem;
  font-weight: 600;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.copy-btn {
  flex-shrink: 0;
  padding: 3px 9px;
  border: 1px solid #334155;
  border-radius: 999px;
  background-color: #1e293b;
  color: #e2e8f0;
  font-size: 0.66rem;
  font-weight: 600;
  transition:
    background-color 120ms ease,
    border-color 120ms ease;
}

.copy-btn:hover {
  border-color: #64748b;
  background-color: #273449;
}

.copy-btn:disabled {
  opacity: 0.55;
  cursor: not-allowed;
}

.code-block__pre {
  max-height: 320px;
  margin: 0;
  overflow: auto;
  padding: 12px;
  color: #e2e8f0;
  font-family: var(--font-mono);
  font-size: 0.7rem;
  line-height: 1.6;
  tab-size: 2;
}

@media (max-width: 980px) {
  .editors,
  .native-grid {
    grid-template-columns: 1fr;
  }

  .meta-grid {
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }
}

@media (max-width: 640px) {
  .heading,
  .card-head,
  .native-card__head {
    flex-direction: column;
  }

  .meta-grid,
  .native-meta {
    grid-template-columns: 1fr;
  }

  .notes-item {
    grid-template-columns: 1fr;
    gap: 2px;
  }

  .card-actions .btn {
    flex-basis: 100%;
  }
}
</style>
