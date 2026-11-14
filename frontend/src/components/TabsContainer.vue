<script setup>
import { computed, nextTick, ref } from 'vue'
import TabEsquema from './TabEsquema.vue'
import TabLexico from './TabLexico.vue'
import TabSintactico from './TabSintactico.vue'
import TabSemantico from './TabSemantico.vue'
import TabPayload from './TabPayload.vue'

const tabs = [
  {
    id: 'schema',
    label: 'Esquema',
    enabled: true,
    component: TabEsquema
  },
  {
    id: 'lexical',
    label: 'Análisis Léxico',
    enabled: true,
    component: TabLexico
  },
  {
    id: 'syntax',
    label: 'Análisis Sintáctico',
    enabled: false,
    component: TabSintactico
  },
  {
    id: 'semantic',
    label: 'Análisis Semántico',
    enabled: false,
    component: TabSemantico
  },
  {
    id: 'payload',
    label: 'Valida payload contra el esquema',
    enabled: true,
    component: TabPayload
  }
]

const activeTabId = ref('schema')
const tabButtons = ref([])

const activeTab = computed(() => tabs.find((tab) => tab.id === activeTabId.value))

function setTabButton(element, index) {
  if (element) {
    tabButtons.value[index] = element
  }
}

function selectTab(tab) {
  if (!tab.enabled) {
    return
  }

  activeTabId.value = tab.id
}

async function handleTabKeydown(event) {
  const handledKeys = ['ArrowRight', 'ArrowLeft', 'Home', 'End']

  if (!handledKeys.includes(event.key)) {
    return
  }

  event.preventDefault()

  const enabledIndexes = tabs
    .map((tab, index) => (tab.enabled ? index : -1))
    .filter((index) => index !== -1)

  if (enabledIndexes.length === 0) {
    return
  }

  const activeIndex = tabs.findIndex((tab) => tab.id === activeTabId.value)
  const currentPosition = enabledIndexes.indexOf(activeIndex)

  let nextPosition = currentPosition

  if (event.key === 'ArrowRight') {
    nextPosition = (currentPosition + 1) % enabledIndexes.length
  } else if (event.key === 'ArrowLeft') {
    nextPosition =
      (currentPosition - 1 + enabledIndexes.length) % enabledIndexes.length
  } else if (event.key === 'Home') {
    nextPosition = 0
  } else if (event.key === 'End') {
    nextPosition = enabledIndexes.length - 1
  }

  const nextIndex = enabledIndexes[nextPosition]
  selectTab(tabs[nextIndex])

  await nextTick()
  tabButtons.value[nextIndex]?.focus()
}
</script>

<template>
  <div class="tabs">
    <div class="tab-list" role="tablist" aria-label="Fases del procesamiento de contratos">
      <button
        v-for="(tab, index) in tabs"
        :id="`tab-${tab.id}`"
        :key="tab.id"
        :ref="(element) => setTabButton(element, index)"
        class="tab"
        :class="{
          'tab--active': activeTabId === tab.id,
          'tab--disabled': !tab.enabled
        }"
        type="button"
        role="tab"
        :disabled="!tab.enabled"
        :aria-selected="activeTabId === tab.id"
        :aria-controls="`panel-${tab.id}`"
        :tabindex="activeTabId === tab.id ? 0 : -1"
        :title="tab.enabled ? undefined : 'Disponible en una etapa posterior'"
        @click="selectTab(tab)"
        @keydown="handleTabKeydown"
      >
        <span class="tab__label">{{ tab.label }}</span>
        <span v-if="!tab.enabled" class="tab__state">Bloqueada</span>
      </button>
    </div>

    <div
      :id="`panel-${activeTab.id}`"
      class="tab-panel"
      role="tabpanel"
      :aria-labelledby="`tab-${activeTab.id}`"
      tabindex="0"
    >
      <KeepAlive>
        <component :is="activeTab.component" />
      </KeepAlive>
    </div>
  </div>
</template>

<style scoped>
.tabs {
  width: 100%;
}

.tab-list {
  display: flex;
  align-items: flex-end;
  gap: 4px;
  overflow-x: auto;
  padding: 0 10px;
  border-bottom: 1px solid var(--color-border-strong);
  scrollbar-width: thin;
  scrollbar-color: var(--color-border-strong) transparent;
}

.tab {
  display: inline-flex;
  align-items: center;
  gap: 8px;
  flex: 0 0 auto;
  margin-bottom: -1px;
  padding: 10px 16px;
  background-color: transparent;
  border: 1px solid transparent;
  border-radius: 9px 9px 0 0;
  color: var(--color-text-secondary);
  font-size: 0.84rem;
  font-weight: 500;
  line-height: 1.3;
  white-space: nowrap;
  transition:
    background-color 120ms ease,
    border-color 120ms ease,
    color 120ms ease;
}

.tab:hover:not(:disabled) {
  background-color: var(--color-surface-muted);
  color: var(--color-text);
}

.tab--active {
  background-color: var(--color-surface);
  border-color: var(--color-border-strong);
  border-bottom-color: var(--color-surface);
  color: var(--color-accent-strong);
  font-weight: 650;
}

.tab--active:hover:not(:disabled) {
  background-color: var(--color-surface);
  color: var(--color-accent-strong);
}

.tab--disabled {
  color: var(--color-text-muted);
  cursor: not-allowed;
  opacity: 0.62;
}

.tab__label {
  display: inline-block;
}

.tab__state {
  padding: 1px 5px;
  background-color: var(--color-surface-sunken);
  border: 1px solid var(--color-border);
  border-radius: 4px;
  color: var(--color-text-muted);
  font-size: 0.6rem;
  font-weight: 600;
  letter-spacing: 0.04em;
  text-transform: uppercase;
}

.tab-panel {
  min-height: 500px;
  padding: 28px;
  background-color: var(--color-surface);
  border: 1px solid var(--color-border-strong);
  border-top: 0;
  border-radius: 0 12px 12px 12px;
}

@media (max-width: 760px) {
  .tab-list {
    padding: 0 4px;
  }

  .tab {
    padding: 9px 12px;
    font-size: 0.8rem;
  }

  .tab__state {
    display: none;
  }

  .tab-panel {
    padding: 20px 16px;
    border-radius: 0 10px 10px 10px;
  }
}
</style>
