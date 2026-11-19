<script setup>
import { computed } from 'vue'
import { useAnalysisStore } from '../stores/analysisStore'

const props = defineProps({
  selectedSlug: {
    type: String,
    default: ''
  }
})

const emit = defineEmits(['select'])

const { state } = useAnalysisStore()

const linkedPayloads = computed(() => state.selectedSuite?.payloads ?? [])

const validPayloads = computed(() =>
  linkedPayloads.value.filter((payload) => payload.kind === 'valid')
)

const invalidPayloads = computed(() =>
  linkedPayloads.value.filter((payload) => payload.kind === 'invalid')
)

const selectedPayload = computed(
  () =>
    linkedPayloads.value.find(
      (payload) => payload.slug === props.selectedSlug
    ) ?? null
)

const expectation = computed(() => {
  if (!selectedPayload.value) {
    return ''
  }

  if (selectedPayload.value.expected_valid) {
    return 'Esperado: Válido (peso = 0)'
  }

  return `Esperado: Rechazo en etapa ${stageLabel(selectedPayload.value)}`
})

function stageLabel(payload) {
  return (payload.expected_stage || 'dpda').toUpperCase()
}

function handleChange(event) {
  const slug = event.target.value

  if (!slug) {
    return
  }

  const payload = linkedPayloads.value.find((item) => item.slug === slug)

  if (payload) {
    emit('select', payload)
  }
}
</script>

<template>
  <section
    v-if="state.selectedSuite"
    class="linked-payloads"
    aria-labelledby="linked-payloads-title"
  >
    <header class="linked-header">
      <div class="linked-header__text">
        <h3 id="linked-payloads-title" class="linked-title">
          Payloads de prueba enlazados
        </h3>
        <p class="linked-subtitle">Caso base: {{ state.selectedSuite.name }}</p>
      </div>
      <span class="linked-counter">{{ linkedPayloads.length }} payloads</span>
    </header>

    <label class="sr-only" for="linked-payload-select">
      Payload de prueba enlazado
    </label>
    <select
      id="linked-payload-select"
      class="linked-select"
      :value="selectedSlug"
      @change="handleChange"
    >
      <option value="">Seleccionar payload de prueba...</option>
      <optgroup
        v-if="validPayloads.length > 0"
        label="Payloads Válidos (expected: valid)"
      >
        <option
          v-for="payload in validPayloads"
          :key="payload.slug"
          :value="payload.slug"
        >
          {{ payload.name }} · VÁLIDO · {{ stageLabel(payload) }}
        </option>
      </optgroup>
      <optgroup
        v-if="invalidPayloads.length > 0"
        label="Payloads Inválidos (expected: invalid)"
      >
        <option
          v-for="payload in invalidPayloads"
          :key="payload.slug"
          :value="payload.slug"
        >
          {{ payload.name }} · INVÁLIDO · {{ stageLabel(payload) }}
        </option>
      </optgroup>
    </select>

    <div v-if="selectedPayload" class="linked-expectation">
      <span
        class="linked-expectation__label"
        :class="
          selectedPayload.expected_valid
            ? 'linked-expectation__label--valid'
            : 'linked-expectation__label--invalid'
        "
      >
        {{ expectation }}
      </span>
      <p v-if="selectedPayload.notes" class="linked-notes">
        {{ selectedPayload.notes }}
      </p>
    </div>
  </section>
</template>

<style scoped>
.linked-payloads {
  display: flex;
  flex-direction: column;
  gap: 10px;
  padding: 12px 14px;
  background-color: #ffffff;
  border: 1px solid #e2e8f0;
  border-radius: 8px;
}

.linked-header {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 12px;
}

.linked-header__text {
  min-width: 0;
}

.linked-title {
  margin: 0;
  color: #1e293b;
  font-size: 0.82rem;
  font-weight: 650;
}

.linked-subtitle {
  margin: 2px 0 0;
  color: #64748b;
  font-size: 0.68rem;
}

.linked-counter {
  flex: 0 0 auto;
  padding: 1px 7px;
  background-color: #f8fafc;
  border: 1px solid #e2e8f0;
  border-radius: 999px;
  color: #475569;
  font-family: var(--font-mono);
  font-size: 0.61rem;
  white-space: nowrap;
}

.linked-select {
  width: 100%;
  padding: 8px 10px;
  background-color: #ffffff;
  border: 1px solid #cbd5e1;
  border-radius: 6px;
  color: #1e293b;
  font-size: 0.77rem;
  outline: none;
}

.linked-select:focus {
  border-color: #1e3a5f;
  box-shadow: 0 0 0 3px rgba(30, 58, 95, 0.1);
}

.linked-expectation {
  display: flex;
  flex-direction: column;
  gap: 4px;
  padding: 8px 10px;
  background-color: #f8fafc;
  border: 1px solid #e2e8f0;
  border-radius: 6px;
}

.linked-expectation__label {
  font-family: var(--font-mono);
  font-size: 0.66rem;
  font-weight: 650;
}

.linked-expectation__label--valid {
  color: #047857;
}

.linked-expectation__label--invalid {
  color: #991b1b;
}

.linked-notes {
  margin: 0;
  color: #64748b;
  font-size: 0.7rem;
  line-height: 1.45;
}
</style>
