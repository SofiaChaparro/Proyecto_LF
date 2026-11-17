import { computed, reactive } from 'vue'
import { analyzeSchema } from '../api/analysisApi'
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
  unlockedTabs: [...INITIAL_UNLOCKED_TABS],
  analysisData: null,
  isLoading: false,
  requestError: ''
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
    runAnalysis
  }
}
