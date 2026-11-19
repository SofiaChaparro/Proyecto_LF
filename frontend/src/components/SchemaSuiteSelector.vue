<script setup>
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { useAnalysisStore } from '../stores/analysisStore'

const {
  state,
  isSchemaModified,
  loadTestSuites,
  selectSuite,
  clearSelectedSuite
} = useAnalysisStore()

const root = ref(null)
const input = ref(null)
const query = ref('')
const isOpen = ref(false)
const activeIndex = ref(-1)

const availableSuites = computed(() =>
  state.testSuites.filter((suite) => suite.format === state.mode)
)

const filteredSuites = computed(() => {
  const term = query.value.trim().toLowerCase()

  if (!term) {
    return availableSuites.value
  }

  return availableSuites.value.filter((suite) => {
    const haystack = [suite.name, suite.slug, ...(suite.tags ?? [])]
      .join(' ')
      .toLowerCase()

    return haystack.includes(term)
  })
})

const emptyMessage = computed(() =>
  query.value.trim()
    ? 'No hay suites que coincidan con la búsqueda.'
    : 'No hay suites disponibles para este modo.'
)

const payloadCount = computed(() => state.selectedSuite?.payloads?.length ?? 0)
const validPayloadCount = computed(
  () =>
    (state.selectedSuite?.payloads ?? []).filter(
      (payload) => payload.kind === 'valid'
    ).length
)
const invalidPayloadCount = computed(
  () =>
    (state.selectedSuite?.payloads ?? []).filter(
      (payload) => payload.kind === 'invalid'
    ).length
)

watch(
  () => state.selectedSuite?.slug,
  () => {
    query.value = state.selectedSuite?.name ?? ''
    isOpen.value = false
    activeIndex.value = -1
  }
)

function handleFocus() {
  if (isOpen.value) {
    return
  }

  isOpen.value = true
  query.value = ''
  activeIndex.value = -1
}

function handleInput(event) {
  query.value = event.target.value
  isOpen.value = true
  activeIndex.value = -1
}

function closeDropdown() {
  isOpen.value = false
  activeIndex.value = -1
  query.value = state.selectedSuite?.name ?? ''
}

function chooseSuite(suite) {
  selectSuite(suite)
  query.value = suite.name
  isOpen.value = false
  activeIndex.value = -1
  input.value?.blur()
}

function handleClear() {
  clearSelectedSuite()
  query.value = ''
  isOpen.value = false
  activeIndex.value = -1
}

function reloadSuites() {
  loadTestSuites({ force: true })
}

function handleKeydown(event) {
  if (event.key === 'ArrowDown') {
    event.preventDefault()

    if (!isOpen.value) {
      isOpen.value = true
      query.value = ''
      return
    }

    if (filteredSuites.value.length === 0) {
      return
    }

    activeIndex.value = (activeIndex.value + 1) % filteredSuites.value.length
    return
  }

  if (event.key === 'ArrowUp') {
    event.preventDefault()

    if (!isOpen.value || filteredSuites.value.length === 0) {
      return
    }

    activeIndex.value =
      activeIndex.value <= 0
        ? filteredSuites.value.length - 1
        : activeIndex.value - 1
    return
  }

  if (event.key === 'Enter') {
    if (!isOpen.value) {
      return
    }

    event.preventDefault()

    const suite = filteredSuites.value[activeIndex.value]

    if (suite) {
      chooseSuite(suite)
    }

    return
  }

  if (event.key === 'Escape' && isOpen.value) {
    event.preventDefault()
    closeDropdown()
    input.value?.blur()
  }
}

function handleDocumentMouseDown(event) {
  if (root.value && !root.value.contains(event.target)) {
    closeDropdown()
  }
}

onMounted(() => {
  document.addEventListener('mousedown', handleDocumentMouseDown)
})

onBeforeUnmount(() => {
  document.removeEventListener('mousedown', handleDocumentMouseDown)
})
</script>

<template>
  <section class="suite-panel" aria-labelledby="suite-panel-title">
    <header class="suite-header">
      <div class="suite-header__text">
        <h3 id="suite-panel-title" class="suite-title">Suite de pruebas</h3>
        <p class="suite-subtitle">
          Selecciona un caso base validado para cargar su esquema y sus payloads de referencia.
        </p>
      </div>
      <span v-if="state.testSuitesLoading" class="suite-counter">Cargando...</span>
      <span v-else-if="!state.testSuitesError" class="suite-counter">
        {{ availableSuites.length }} disponibles
      </span>
    </header>

    <div
      v-if="state.testSuitesLoading && state.testSuites.length === 0"
      class="suite-state"
      role="status"
    >
      <span class="suite-spinner" aria-hidden="true"></span>
      <span>Cargando suites de prueba...</span>
    </div>

    <div
      v-else-if="state.testSuitesError && state.testSuites.length === 0"
      class="suite-state suite-state--error"
      role="alert"
    >
      <span>Suites de prueba no disponibles</span>
      <button class="suite-retry" type="button" @click="reloadSuites">
        Reintentar
      </button>
    </div>

    <template v-else>
      <div ref="root" class="suite-combobox">
        <div class="suite-field" :class="{ 'suite-field--open': isOpen }">
          <input
            ref="input"
            class="suite-input"
            type="text"
            role="combobox"
            aria-autocomplete="list"
            aria-controls="suite-listbox"
            :aria-expanded="isOpen"
            :aria-activedescendant="
              activeIndex >= 0 ? `suite-option-${activeIndex}` : undefined
            "
            placeholder="Seleccionar esquema de prueba..."
            :value="query"
            @input="handleInput"
            @focus="handleFocus"
            @click="handleFocus"
            @keydown="handleKeydown"
          />
          <button
            v-if="state.selectedSuite"
            class="suite-clear"
            type="button"
            aria-label="Limpiar selección"
            title="Limpiar selección"
            @click.stop="handleClear"
          >
            ×
          </button>
          <span class="suite-chevron" aria-hidden="true"></span>
        </div>

        <ul
          v-if="isOpen"
          id="suite-listbox"
          class="suite-list"
          role="listbox"
          aria-labelledby="suite-panel-title"
        >
          <li v-for="(suite, index) in filteredSuites" :key="suite.slug" role="none">
            <button
              :id="`suite-option-${index}`"
              class="suite-option"
              :class="{
                'suite-option--active': index === activeIndex,
                'suite-option--selected': state.selectedSuite?.slug === suite.slug
              }"
              type="button"
              role="option"
              :aria-selected="state.selectedSuite?.slug === suite.slug"
              @mousedown.prevent
              @click="chooseSuite(suite)"
              @mouseenter="activeIndex = index"
            >
              <span class="suite-option__top">
                <span class="suite-option__name">{{ suite.name }}</span>
                <span class="suite-format" :class="`suite-format--${suite.format}`">
                  {{ suite.format.toUpperCase() }}
                </span>
              </span>
              <span class="suite-option__bottom">
                <span class="suite-option__slug">{{ suite.slug }}</span>
                <span class="suite-option__payloads">
                  {{ suite.payloads?.length ?? 0 }} payloads
                </span>
              </span>
              <span v-if="suite.tags?.length" class="suite-option__tags">
                <span
                  v-for="tag in suite.tags"
                  :key="tag"
                  class="suite-option__tag"
                >
                  #{{ tag }}
                </span>
              </span>
            </button>
          </li>
          <li v-if="filteredSuites.length === 0" class="suite-list__empty">
            {{ emptyMessage }}
          </li>
        </ul>
      </div>

      <div
        v-if="state.testSuitesError"
        class="suite-inline-error"
        role="alert"
      >
        <span>Suites de prueba no disponibles</span>
        <button class="suite-retry" type="button" @click="reloadSuites">
          Reintentar
        </button>
      </div>

      <div v-if="state.selectedSuite" class="suite-meta">
        <div class="suite-meta__head">
          <h4 class="suite-meta__name">{{ state.selectedSuite.name }}</h4>
          <span
            class="suite-format"
            :class="`suite-format--${state.selectedSuite.format}`"
          >
            {{ state.selectedSuite.format.toUpperCase() }}
          </span>
        </div>
        <p class="suite-meta__stats">
          {{ payloadCount }} payloads: {{ validPayloadCount }} válidos ·
          {{ invalidPayloadCount }} inválidos
        </p>
        <p v-if="state.selectedSuite.description" class="suite-meta__description">
          {{ state.selectedSuite.description }}
        </p>
        <div v-if="state.selectedSuite.tags?.length" class="suite-tags">
          <span
            v-for="tag in state.selectedSuite.tags"
            :key="tag"
            class="suite-tag"
          >
            #{{ tag }}
          </span>
        </div>
      </div>

      <p v-if="isSchemaModified" class="suite-warning">
        Esquema editado respecto al caso base
      </p>
    </template>
  </section>
</template>

<style scoped>
.suite-panel {
  display: flex;
  flex-direction: column;
  gap: 12px;
  padding: 14px 16px;
  background-color: #ffffff;
  border: 1px solid #e2e8f0;
  border-radius: 10px;
}

.suite-header {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 14px;
}

.suite-header__text {
  min-width: 0;
}

.suite-title {
  margin: 0;
  color: #1e293b;
  font-size: 0.9rem;
  font-weight: 650;
}

.suite-subtitle {
  margin: 2px 0 0;
  color: #64748b;
  font-size: 0.74rem;
}

.suite-counter {
  flex: 0 0 auto;
  padding: 2px 8px;
  background-color: #f8fafc;
  border: 1px solid #e2e8f0;
  border-radius: 999px;
  color: #475569;
  font-family: var(--font-mono);
  font-size: 0.62rem;
  white-space: nowrap;
}

.suite-combobox {
  position: relative;
}

.suite-field {
  display: flex;
  align-items: center;
  gap: 8px;
  padding: 0 12px;
  background-color: #ffffff;
  border: 1px solid #cbd5e1;
  border-radius: 8px;
  transition:
    border-color 120ms ease,
    box-shadow 120ms ease;
}

.suite-field:focus-within {
  border-color: #1e3a5f;
  box-shadow: 0 0 0 3px rgba(30, 58, 95, 0.1);
}

.suite-field--open {
  border-color: #1e3a5f;
}

.suite-input {
  flex: 1;
  min-width: 0;
  padding: 9px 0;
  background-color: transparent;
  border: 0;
  color: #1e293b;
  font-size: 0.8rem;
  outline: none;
}

.suite-input::placeholder {
  color: #94a3b8;
}

.suite-clear {
  display: inline-flex;
  flex: 0 0 auto;
  align-items: center;
  justify-content: center;
  width: 22px;
  height: 22px;
  background-color: #f1f5f9;
  border: 1px solid #e2e8f0;
  border-radius: 50%;
  color: #475569;
  font-size: 0.9rem;
  line-height: 1;
  transition:
    background-color 120ms ease,
    color 120ms ease;
}

.suite-clear:hover {
  background-color: #e2e8f0;
  color: #1e293b;
}

.suite-chevron {
  flex: 0 0 auto;
  width: 7px;
  height: 7px;
  border-right: 1.5px solid #64748b;
  border-bottom: 1.5px solid #64748b;
  transform: rotate(45deg) translateY(-2px);
  pointer-events: none;
}

.suite-list {
  position: absolute;
  z-index: 20;
  top: calc(100% + 6px);
  right: 0;
  left: 0;
  max-height: 300px;
  margin: 0;
  padding: 4px;
  overflow: auto;
  list-style: none;
  background-color: #ffffff;
  border: 1px solid #cbd5e1;
  border-radius: 8px;
  box-shadow: 0 12px 28px rgba(15, 23, 42, 0.12);
  scrollbar-width: thin;
  scrollbar-color: #cbd5e1 transparent;
}

.suite-option {
  display: flex;
  width: 100%;
  flex-direction: column;
  gap: 3px;
  padding: 8px 10px;
  background-color: transparent;
  border: 0;
  border-radius: 6px;
  text-align: left;
}

.suite-option:hover,
.suite-option--active {
  background-color: #f1f5f9;
}

.suite-option--selected {
  background-color: #eff6ff;
  box-shadow: inset 0 0 0 1px #bfdbfe;
}

.suite-option__top,
.suite-option__bottom {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
}

.suite-option__name {
  overflow: hidden;
  color: #1e293b;
  font-size: 0.79rem;
  font-weight: 600;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.suite-option__slug {
  overflow: hidden;
  color: #64748b;
  font-family: var(--font-mono);
  font-size: 0.66rem;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.suite-option__payloads {
  flex: 0 0 auto;
  color: #94a3b8;
  font-size: 0.64rem;
  white-space: nowrap;
}

.suite-option__tags {
  display: flex;
  flex-wrap: wrap;
  gap: 4px;
  margin-top: 2px;
}

.suite-option__tag {
  padding: 0 5px;
  background-color: #f8fafc;
  border: 1px solid #e2e8f0;
  border-radius: 999px;
  color: #64748b;
  font-family: var(--font-mono);
  font-size: 0.58rem;
}

.suite-list__empty {
  padding: 10px 12px;
  color: #64748b;
  font-size: 0.74rem;
  text-align: center;
}

.suite-format {
  flex: 0 0 auto;
  padding: 1px 6px;
  border: 1px solid;
  border-radius: 4px;
  font-family: var(--font-mono);
  font-size: 0.59rem;
  font-weight: 700;
  letter-spacing: 0.04em;
}

.suite-format--json {
  background-color: #eff6ff;
  border-color: #bfdbfe;
  color: #1d4ed8;
}

.suite-format--xsd {
  background-color: #fffbeb;
  border-color: #fde68a;
  color: #b45309;
}

.suite-meta {
  display: flex;
  flex-direction: column;
  gap: 6px;
  padding: 11px 13px;
  background-color: #f8fafc;
  border: 1px solid #e2e8f0;
  border-radius: 8px;
}

.suite-meta__head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
}

.suite-meta__name {
  margin: 0;
  color: #1e293b;
  font-size: 0.82rem;
  font-weight: 650;
}

.suite-meta__stats {
  margin: 0;
  color: #475569;
  font-family: var(--font-mono);
  font-size: 0.67rem;
}

.suite-meta__description {
  margin: 0;
  color: #64748b;
  font-size: 0.73rem;
  line-height: 1.5;
}

.suite-tags {
  display: flex;
  flex-wrap: wrap;
  gap: 5px;
  margin-top: 2px;
}

.suite-tag {
  padding: 1px 7px;
  background-color: #ffffff;
  border: 1px solid #e2e8f0;
  border-radius: 999px;
  color: #1e3a5f;
  font-family: var(--font-mono);
  font-size: 0.61rem;
}

.suite-warning {
  display: flex;
  align-items: center;
  gap: 7px;
  margin: 0;
  padding: 8px 11px;
  background-color: #fffbeb;
  border: 1px solid #fde68a;
  border-radius: 7px;
  color: #b45309;
  font-size: 0.72rem;
  font-weight: 600;
}

.suite-warning::before {
  flex: 0 0 7px;
  width: 7px;
  height: 7px;
  background-color: #f59e0b;
  border-radius: 50%;
  content: '';
}

.suite-state {
  display: flex;
  align-items: center;
  gap: 8px;
  padding: 10px 12px;
  background-color: #f8fafc;
  border: 1px dashed #cbd5e1;
  border-radius: 8px;
  color: #64748b;
  font-size: 0.76rem;
}

.suite-state--error {
  justify-content: space-between;
  background-color: #fef2f2;
  border-color: #fecaca;
  color: #991b1b;
}

.suite-inline-error {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
  padding: 7px 10px;
  background-color: #fef2f2;
  border: 1px solid #fecaca;
  border-radius: 7px;
  color: #991b1b;
  font-size: 0.71rem;
}

.suite-retry {
  flex: 0 0 auto;
  padding: 3px 9px;
  background-color: #ffffff;
  border: 1px solid currentColor;
  border-radius: 5px;
  color: #1e3a5f;
  font-size: 0.67rem;
  font-weight: 650;
}

.suite-state--error .suite-retry,
.suite-inline-error .suite-retry {
  color: #991b1b;
}

.suite-spinner {
  width: 12px;
  height: 12px;
  border: 2px solid #cbd5e1;
  border-top-color: #1e3a5f;
  border-radius: 50%;
  animation: suite-spin 700ms linear infinite;
}

@keyframes suite-spin {
  to {
    transform: rotate(360deg);
  }
}

@media (max-width: 720px) {
  .suite-header {
    flex-direction: column;
    gap: 6px;
  }

  .suite-counter {
    align-self: flex-start;
  }

  .suite-meta__head {
    align-items: flex-start;
    flex-direction: column;
    gap: 4px;
  }
}
</style>
