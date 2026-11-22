<script setup>
import { computed, nextTick, ref, watch } from 'vue'
import TabEsquema from './TabEsquema.vue'
import TabLexico from './TabLexico.vue'
import TabSintactico from './TabSintactico.vue'
import TabSemantico from './TabSemantico.vue'
import TabPayload from './TabPayload.vue'
import TabPerformance from './TabPerformance.vue'
import TabTestBench from './TabTestBench.vue'
import TabErrorBoundary from './TabErrorBoundary.vue'
import { TAB_BACKEND_KEYS, TAB_IDS } from '../constants/tabs'
import { useAnalysisStore } from '../stores/analysisStore'

const { state } = useAnalysisStore()

const baseTabs = [
  {
    id: TAB_IDS.SCHEMA,
    label: 'Esquema',
    component: TabEsquema
  },
  {
    id: TAB_IDS.LEXICAL,
    label: 'Análisis léxico',
    component: TabLexico
  },
  {
    id: TAB_IDS.SYNTAX,
    label: 'Análisis sintáctico',
    component: TabSintactico
  },
  {
    id: TAB_IDS.SEMANTIC,
    label: 'Análisis semántico',
    component: TabSemantico
  },
  {
    id: TAB_IDS.PAYLOAD,
    label: 'Valida payload contra el esquema',
    component: TabPayload
  },
  {
    id: TAB_IDS.PERFORMANCE,
    label: 'Comparación de rendimiento',
    component: TabPerformance
  },
  {
    id: TAB_IDS.TESTBENCH,
    label: 'Banco de pruebas',
    component: TabTestBench
  }
]

const unlockedTabs = computed(() => new Set(state.unlockedTabs))

const tabs = computed(() =>
  baseTabs.map((tab) => ({
    ...tab,
    enabled: unlockedTabs.value.has(TAB_BACKEND_KEYS[tab.id])
  }))
)

const activeTabId = ref(TAB_IDS.SCHEMA)
const tabButtons = ref([])

const activeTab = computed(
  () => tabs.value.find((tab) => tab.id === activeTabId.value) ?? tabs.value[0]
)

function setTabButton(element, index) {
  if (element) {
    tabButtons.value[index] = element
  }
}

function selectTab(tab) {
  if (!tab?.enabled) {
    return
  }

  activeTabId.value = tab.id
}

function handleAnalysisComplete() {
  const semantic = state.analysisData?.semantic

  if (semantic && semantic.valid === false) {
    const semanticTab = tabs.value.find((tab) => tab.id === TAB_IDS.SEMANTIC)

    if (semanticTab?.enabled) {
      activeTabId.value = TAB_IDS.SEMANTIC
      return
    }
  }

  const syntactic = state.analysisData?.syntactic

  if (syntactic && syntactic.valid === false) {
    const syntaxTab = tabs.value.find((tab) => tab.id === TAB_IDS.SYNTAX)

    if (syntaxTab?.enabled) {
      activeTabId.value = TAB_IDS.SYNTAX
      return
    }
  }

  const lexicalTab = tabs.value.find((tab) => tab.id === TAB_IDS.LEXICAL)

  if (lexicalTab?.enabled) {
    activeTabId.value = TAB_IDS.LEXICAL
  }
}

watch(
  tabs,
  (nextTabs) => {
    const currentTab = nextTabs.find((tab) => tab.id === activeTabId.value)

    if (currentTab?.enabled) {
      return
    }

    const fallback = nextTabs.find((tab) => tab.id === TAB_IDS.SCHEMA) ?? nextTabs[0]
    activeTabId.value = fallback.id
  },
  { immediate: true }
)

async function handleTabKeydown(event) {
  const handledKeys = ['ArrowRight', 'ArrowLeft', 'Home', 'End']

  if (!handledKeys.includes(event.key)) {
    return
  }

  event.preventDefault()

  const enabledIndexes = tabs.value
    .map((tab, index) => (tab.enabled ? index : -1))
    .filter((index) => index !== -1)

  if (enabledIndexes.length === 0) {
    return
  }

  const activeIndex = tabs.value.findIndex((tab) => tab.id === activeTabId.value)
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
  selectTab(tabs.value[nextIndex])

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
        :title="tab.enabled ? undefined : 'Disponible tras ejecutar el análisis'"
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
        <TabErrorBoundary :key="activeTab.id" :tab-id="activeTab.label">
          <component :is="activeTab.component" @analysis-complete="handleAnalysisComplete" />
        </TabErrorBoundary>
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
