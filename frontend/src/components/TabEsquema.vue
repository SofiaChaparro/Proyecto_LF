<script setup>
import { computed, onMounted } from 'vue'
import SchemaSuiteSelector from './SchemaSuiteSelector.vue'
import { useAnalysisStore } from '../stores/analysisStore'

const emit = defineEmits(['analysisComplete'])
const {
  state,
  statusMessage,
  statusTone,
  runAnalysis,
  loadTestSuites,
  clearSelectedSuite
} = useAnalysisStore()

const modes = [
  { id: 'json', label: 'JSON' },
  { id: 'xsd', label: 'XSD' }
]

const lineCount = computed(() => state.schemaText.split('\n').length)
const charCount = computed(() => state.schemaText.length)
const canAnalyze = computed(() => !state.isLoading && state.schemaText.trim().length > 0)
const fileName = computed(() => (state.mode === 'json' ? 'schema.json' : 'schema.xsd'))
const formatLabel = computed(() =>
  state.mode === 'json' ? 'JSON Schema' : 'XML Schema (XSD)'
)

function selectMode(mode) {
  if (state.mode === mode.id) {
    return
  }

  state.mode = mode.id

  if (state.selectedSuite && state.selectedSuite.format !== mode.id) {
    clearSelectedSuite()
  }
}

onMounted(() => {
  loadTestSuites()
})

async function handleStart() {
  if (!canAnalyze.value) {
    return
  }

  const result = await runAnalysis()

  if (result) {
    emit('analysisComplete', result)
  }
}
</script>

<template>
  <section class="schema-view">
    <header class="view-heading">
      <div class="view-heading__text">
        <h2 class="view-title">Esquema de entrada</h2>
        <p class="view-description">
          Ingresa el esquema que se utilizará como referencia durante las fases de análisis.
        </p>
      </div>

      <div class="mode-control">
        <span id="mode-label" class="mode-control__label">Modo</span>
        <div class="mode-switch" role="group" aria-labelledby="mode-label">
          <button
            v-for="mode in modes"
            :key="mode.id"
            class="mode-switch__option"
            :class="{ 'mode-switch__option--active': state.mode === mode.id }"
            type="button"
            :aria-pressed="state.mode === mode.id"
            @click="selectMode(mode)"
          >
            {{ mode.label }}
          </button>
        </div>
      </div>
    </header>

    <SchemaSuiteSelector />

    <div class="editor">
      <div class="editor__bar">
        <div class="editor__file">
          <span class="editor__file-name">{{ fileName }}</span>
          <span class="editor__file-state">Editable</span>
        </div>
        <span class="editor__format">{{ formatLabel }}</span>
      </div>

      <label class="sr-only" for="schema-input">Contenido del esquema</label>
      <textarea
        id="schema-input"
        v-model="state.schemaText"
        class="editor__input"
        wrap="off"
        spellcheck="false"
        autocomplete="off"
        autocapitalize="off"
        aria-describedby="editor-counter"
      ></textarea>

      <div id="editor-counter" class="editor__status">
        <span>{{ lineCount }} líneas</span>
        <span class="editor__separator" aria-hidden="true">·</span>
        <span>{{ charCount }} caracteres</span>
        <span class="editor__status-format">UTF-8</span>
      </div>
    </div>

    <div class="schema-actions">
      <div class="schema-actions__secondary">
        <button
          class="button button--secondary"
          type="button"
          disabled
          title="La conversión a XSD estará disponible próximamente"
        >
          Convertir a XSD
        </button>
        <span class="soon-badge">Próximamente</span>
      </div>

      <div class="schema-actions__primary">
        <span
          class="action-hint"
          :class="`action-hint--${statusTone}`"
          aria-live="polite"
        >
          {{ statusMessage }}
        </span>
        <button
          class="button button--primary"
          type="button"
          :disabled="!canAnalyze"
          :aria-busy="state.isLoading"
          @click="handleStart"
        >
          <span v-if="state.isLoading" class="button__spinner" aria-hidden="true"></span>
          {{ state.isLoading ? 'Analizando...' : 'Iniciar' }}
        </button>
      </div>
    </div>
  </section>
</template>

<style scoped>
.schema-view {
  display: flex;
  flex-direction: column;
  gap: 20px;
}

.view-heading {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 24px;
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
  margin: 5px 0 0;
  color: var(--color-text-secondary);
  font-size: 0.83rem;
}

.mode-control {
  display: flex;
  align-items: center;
  gap: 10px;
  flex: 0 0 auto;
}

.mode-control__label {
  color: var(--color-text-muted);
  font-size: 0.72rem;
  font-weight: 600;
  letter-spacing: 0.06em;
  text-transform: uppercase;
}

.mode-switch {
  display: inline-flex;
  padding: 2px;
  background-color: var(--color-surface-sunken);
  border: 1px solid var(--color-border);
  border-radius: var(--radius-sm);
}

.mode-switch__option {
  min-width: 54px;
  padding: 5px 12px;
  background-color: transparent;
  border: 0;
  border-radius: 4px;
  color: var(--color-text-secondary);
  font-size: 0.78rem;
  font-weight: 600;
  transition:
    background-color 120ms ease,
    color 120ms ease;
}

.mode-switch__option:hover:not(:disabled) {
  color: var(--color-text);
}

.mode-switch__option--active {
  background-color: var(--color-surface);
  color: var(--color-accent-strong);
  box-shadow: 0 0 0 1px var(--color-border-strong);
}

.mode-switch__option:disabled {
  color: var(--color-text-muted);
  opacity: 0.6;
}

.editor {
  overflow: hidden;
  background-color: var(--color-surface-muted);
  border: 1px solid var(--color-border-strong);
  border-radius: var(--radius-md);
}

.editor__bar {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 16px;
  padding: 9px 14px;
  background-color: var(--color-surface-sunken);
  border-bottom: 1px solid var(--color-border);
}

.editor__file {
  display: flex;
  align-items: center;
  gap: 9px;
  min-width: 0;
}

.editor__file-name {
  overflow: hidden;
  color: var(--color-text);
  font-family: var(--font-mono);
  font-size: 0.75rem;
  font-weight: 600;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.editor__file-state {
  padding: 1px 6px;
  background-color: var(--color-surface);
  border: 1px solid var(--color-border);
  border-radius: 4px;
  color: var(--color-text-muted);
  font-size: 0.62rem;
  font-weight: 600;
  letter-spacing: 0.04em;
  text-transform: uppercase;
}

.editor__format {
  color: var(--color-text-muted);
  font-size: 0.7rem;
  white-space: nowrap;
}

.editor__input {
  display: block;
  width: 100%;
  min-height: 366px;
  padding: 18px 20px;
  resize: vertical;
  background-color: #fcfdfe;
  border: 0;
  color: #26323d;
  font-family: var(--font-mono);
  font-size: 0.82rem;
  line-height: 1.7;
  outline: none;
  tab-size: 2;
}

.editor__input:focus {
  background-color: var(--color-surface);
  box-shadow: inset 0 0 0 2px var(--color-accent-soft);
}

.editor__status {
  display: flex;
  align-items: center;
  gap: 8px;
  padding: 8px 14px;
  background-color: var(--color-surface-muted);
  border-top: 1px solid var(--color-border);
  color: var(--color-text-muted);
  font-family: var(--font-mono);
  font-size: 0.68rem;
}

.editor__separator {
  color: var(--color-border-strong);
}

.editor__status-format {
  margin-left: auto;
  letter-spacing: 0.05em;
}

.schema-actions {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 20px;
  flex-wrap: wrap;
}

.schema-actions__secondary,
.schema-actions__primary {
  display: flex;
  align-items: center;
  gap: 10px;
}

.action-hint {
  max-width: 420px;
  color: var(--color-text-muted);
  font-size: 0.75rem;
  line-height: 1.45;
}

.action-hint--loading {
  color: var(--color-accent-strong);
}

.action-hint--error {
  color: var(--color-error-strong);
}

.action-hint--success {
  color: var(--color-success);
}

.button {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  gap: 7px;
  padding: 8px 18px;
  border: 1px solid transparent;
  border-radius: var(--radius-sm);
  font-size: 0.82rem;
  font-weight: 600;
  line-height: 1.35;
  transition:
    background-color 120ms ease,
    border-color 120ms ease,
    color 120ms ease;
}

.button--primary {
  background-color: var(--color-accent);
  border-color: var(--color-accent);
  color: #ffffff;
}

.button--primary:hover:not(:disabled) {
  background-color: var(--color-accent-strong);
  border-color: var(--color-accent-strong);
}

.button--primary:disabled {
  cursor: not-allowed;
  opacity: 0.65;
}

.button__spinner {
  width: 12px;
  height: 12px;
  border: 2px solid rgba(255, 255, 255, 0.4);
  border-top-color: #ffffff;
  border-radius: 50%;
  animation: button-spin 700ms linear infinite;
}

@keyframes button-spin {
  to {
    transform: rotate(360deg);
  }
}

.button--secondary {
  background-color: var(--color-surface);
  border-color: var(--color-border-strong);
  color: var(--color-text-secondary);
}

.button--secondary:disabled {
  background-color: var(--color-surface-muted);
  color: var(--color-text-muted);
  opacity: 0.7;
}

.soon-badge {
  padding: 2px 7px;
  background-color: var(--color-surface-sunken);
  border: 1px solid var(--color-border);
  border-radius: 999px;
  color: var(--color-text-muted);
  font-size: 0.62rem;
  font-weight: 600;
  letter-spacing: 0.03em;
  white-space: nowrap;
}

@media (max-width: 720px) {
  .view-heading {
    flex-direction: column;
    gap: 14px;
  }

  .editor__input {
    min-height: 300px;
    padding: 14px;
    font-size: 0.78rem;
  }

  .schema-actions {
    align-items: flex-start;
    flex-direction: column;
    gap: 14px;
  }

  .schema-actions__primary {
    width: 100%;
    justify-content: space-between;
  }

  .action-hint {
    max-width: 100%;
  }
}
</style>
