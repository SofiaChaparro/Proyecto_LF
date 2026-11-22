import { computed, reactive } from 'vue'
import { analyzeSchema, fetchTestSuites } from '../api/analysisApi'
import { INITIAL_UNLOCKED_TABS, TAB_BACKEND_KEYS, TAB_IDS } from '../constants/tabs'

const DEFAULT_SCHEMA = `{
  "$schema": "https://json-schema.org/draft/2020-12/schema",
  "title": "Contrato de servicios",
  "type": "object",
  "required": ["contract_id", "amount", "currency"],
  "properties": {
    "contract_id": { "type": "string" },
    "amount": { "type": "number", "minimum": 0 },
    "currency": { "type": "string", "enum": ["USD", "EUR"] },
    "active": { "type": "boolean" }
  }
}`

const KNOWN_BACKEND_TABS = new Set(Object.values(TAB_BACKEND_KEYS))

const state = reactive({
  mode: 'json',
  schemaText: DEFAULT_SCHEMA,
  analyzedSchemaText: '',
  lastPayloadText: '',
  unlockedTabs: [...INITIAL_UNLOCKED_TABS],
  analysisData: null,
  isLoading: false,
  requestError: '',
  testSuites: [],
  testSuitesLoading: false,
  testSuitesError: '',
  selectedSuite: null
})

const statusMessage = computed(() => {
  if (state.isLoading) {
    return 'Analizando el esquema...'
  }

  if (state.requestError) {
    return state.requestError
  }

  if (state.analysisData) {
    if (!state.analysisData.success) {
      return state.analysisData.error?.message || 'El análisis no pudo completarse.'
    }

    const lexical = state.analysisData.lexical
    const syntactic = state.analysisData.syntactic
    const semantic = state.analysisData.semantic

    if (semantic?.valid) {
      return `Análisis léxico, sintáctico y semántico completados: ${lexical?.total_tokens ?? 0} tokens, ${syntactic?.trace_steps ?? 0} pasos de derivación y ${semantic.symbol_table?.length ?? 0} símbolos indexados.`
    }

    if (syntactic?.valid) {
      return `Análisis léxico y sintáctico completados: ${lexical?.total_tokens ?? 0} tokens y ${syntactic.trace_steps} pasos de derivación.`
    }

    if (lexical) {
      return `Análisis léxico completado: ${lexical.total_tokens} tokens procesados y ${lexical.error_count} errores.`
    }

    return 'Análisis completado correctamente.'
  }

  if (!state.schemaText.trim()) {
    return 'El esquema está vacío. Ingresa contenido para analizarlo.'
  }

  return 'Listo para analizar. Pulsa Iniciar para ejecutar el análisis léxico.'
})

const statusTone = computed(() => {
  if (state.isLoading) {
    return 'loading'
  }

  if (state.requestError || state.analysisData?.success === false) {
    return 'error'
  }

  if (state.analysisData?.success) {
    return 'success'
  }

  return 'idle'
})

const isSchemaModified = computed(
  () =>
    Boolean(state.selectedSuite) &&
    state.schemaText !== state.selectedSuite.schema_text
)

const selectedSuitePayloads = computed(() => state.selectedSuite?.payloads ?? [])

function resetAnalysis() {
  state.analysisData = null
  state.analyzedSchemaText = ''
  state.requestError = ''
  state.unlockedTabs = [...INITIAL_UNLOCKED_TABS]
}

async function loadTestSuites({ force = false } = {}) {
  if (state.testSuitesLoading) {
    return
  }

  if (!force && state.testSuites.length > 0) {
    return
  }

  state.testSuitesLoading = true
  state.testSuitesError = ''

  try {
    const data = await fetchTestSuites()
    state.testSuites = data.suites

    if (state.selectedSuite) {
      const refreshed = state.testSuites.find(
        (suite) => suite.slug === state.selectedSuite.slug
      )

      state.selectedSuite = refreshed ?? null
    }
  } catch (error) {
    state.testSuitesError =
      error instanceof Error
        ? error.message
        : 'No se pudieron cargar las suites de prueba.'
  } finally {
    state.testSuitesLoading = false
  }
}

function selectSuite(suite) {
  if (!suite) {
    return
  }

  state.selectedSuite = suite
  state.schemaText = suite.schema_text
  state.mode = suite.format === 'xsd' ? 'xsd' : 'json'
  resetAnalysis()
}

function clearSelectedSuite() {
  state.selectedSuite = null
}

function normalizeUnlockedTabs(tabs, success = false) {
  const unlocked = new Set(INITIAL_UNLOCKED_TABS)

  if (Array.isArray(tabs)) {
    for (const tab of tabs) {
      if (KNOWN_BACKEND_TABS.has(tab)) {
        unlocked.add(tab)
      }
    }
  }

  if (success) {
    unlocked.add(TAB_BACKEND_KEYS[TAB_IDS.SEMANTIC])
    unlocked.add(TAB_BACKEND_KEYS[TAB_IDS.PAYLOAD])
  }

  return Array.from(unlocked)
}

async function runAnalysis() {
  if (state.isLoading) {
    return null
  }

  const schemaSnapshot = state.schemaText
  const modeSnapshot = state.mode

  state.isLoading = true
  state.requestError = ''
  state.analysisData = null
  state.analyzedSchemaText = ''
  state.unlockedTabs = [...INITIAL_UNLOCKED_TABS]

  try {
    const data = await analyzeSchema({
      mode: modeSnapshot,
      schemaText: schemaSnapshot
    })

    state.analysisData = data
    state.analyzedSchemaText = schemaSnapshot
    state.unlockedTabs = normalizeUnlockedTabs(data.unlocked_tabs, data.success)

    return data
  } catch (error) {
    state.requestError =
      error instanceof Error ? error.message : 'No se pudo completar la solicitud de análisis.'

    return null
  } finally {
    state.isLoading = false
  }
}

export function useAnalysisStore() {
  return {
    state,
    statusMessage,
    statusTone,
    isSchemaModified,
    selectedSuitePayloads,
    runAnalysis,
    loadTestSuites,
    selectSuite,
    clearSelectedSuite
  }
}
