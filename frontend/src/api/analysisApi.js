const DEFAULT_API_URL = 'http://localhost:8000'
const REQUEST_TIMEOUT_MS = 30000

export const API_URL = (import.meta.env.VITE_API_URL || DEFAULT_API_URL).replace(/\/+$/, '')

/**
 * @typedef {'json' | 'xsd'} AnalysisMode
 *
 * @typedef {Object} PhaseError
 * @property {'lexical' | 'syntactic' | 'semantic' | 'automaton'} phase
 * @property {string} message
 * @property {number | null} [fila]
 * @property {number | null} [col]
 *
 * @typedef {Object} LexicalError
 * @property {string} lexema
 * @property {number} fila
 * @property {number} col
 * @property {number} longitud
 * @property {string} mensaje
 *
 * @typedef {Object} TokenPreview
 * @property {string} token
 * @property {string} lexema
 * @property {number} fila
 * @property {number} col
 * @property {number} repeticiones
 *
 * @typedef {Object} LexicalResult
 * @property {boolean} valid
 * @property {number} total_tokens
 * @property {number} significant_tokens
 * @property {number} error_count
 * @property {LexicalError[]} errors
 * @property {TokenPreview[]} preview_tokens
 *
 * @typedef {Object} AnalyzeResponse
 * @property {boolean} success
 * @property {string[]} unlocked_tabs
 * @property {PhaseError | null} [error]
 * @property {LexicalResult | null} [lexical]
 * @property {Object | null} [syntactic]
 * @property {Object | null} [semantic]
 * @property {Object | null} [automaton]
 *
 * @typedef {Object} PayloadValidateResponse
 * @property {boolean} accepted
 * @property {number} tropical_weight
 * @property {'schema' | 'lexical' | 'dpda'} stage
 * @property {string} message
 * @property {number | null} [fila]
 * @property {number | null} [col]
 * @property {number} tokens_evaluated
 *
 * @typedef {Object} TestPayloadItem
 * @property {string} slug
 * @property {string} schema_slug
 * @property {string} name
 * @property {'valid' | 'invalid'} kind
 * @property {boolean} expected_valid
 * @property {'lexer' | 'parser' | 'semantic' | 'dpda'} expected_stage
 * @property {string} notes
 * @property {string} payload_text
 *
 * @typedef {Object} TestSchemaSuite
 * @property {string} slug
 * @property {string} name
 * @property {'json' | 'xsd'} format
 * @property {string} description
 * @property {string[]} tags
 * @property {string} schema_text
 * @property {TestPayloadItem[]} payloads
 *
 * @typedef {Object} TestSuitesResponse
 * @property {TestSchemaSuite[]} suites
 */

function extractErrorMessage(payload, status) {
  const detail = payload?.detail

  if (typeof detail === 'string') {
    return detail
  }

  if (Array.isArray(detail)) {
    const messages = detail
      .map((item) => (typeof item?.msg === 'string' ? item.msg : null))
      .filter(Boolean)

    if (messages.length > 0) {
      return messages.join(' ')
    }
  }

  return `El servidor respondió con estado ${status}.`
}

/**
 * Envía el esquema al backend para ejecutar la fase de análisis léxico.
 *
 * @param {{ mode: AnalysisMode, schemaText: string }} request
 * @returns {Promise<AnalyzeResponse>}
 */
export async function analyzeSchema({ mode, schemaText }) {
  const controller = new AbortController()
  const timeoutId = setTimeout(() => controller.abort(), REQUEST_TIMEOUT_MS)

  let response

  try {
    response = await fetch(`${API_URL}/api/analyze`, {
      method: 'POST',
      headers: {
        'Content-Type': 'application/json'
      },
      body: JSON.stringify({
        mode,
        schema_text: schemaText
      }),
      signal: controller.signal
    })
  } catch (error) {
    if (error instanceof DOMException && error.name === 'AbortError') {
      throw new Error('El servidor tardó demasiado en responder. Inténtalo de nuevo.')
    }

    throw new Error(
      `No se pudo conectar con el servidor de análisis en ${API_URL}. Verifica que FastAPI esté en ejecución.`
    )
  } finally {
    clearTimeout(timeoutId)
  }

  let payload = null

  try {
    payload = await response.json()
  } catch {
    payload = null
  }

  if (!response.ok) {
    throw new Error(extractErrorMessage(payload, response.status))
  }

  if (!payload || typeof payload !== 'object') {
    throw new Error('El servidor devolvió una respuesta inválida.')
  }

  return payload
}

/**
 * Valida un payload JSON contra el esquema compilado mediante el DPDA ponderado.
 *
 * @param {{ mode: AnalysisMode, schemaText: string, payloadText: string }} request
 * @returns {Promise<PayloadValidateResponse>}
 */
export async function validatePayload({ mode, schemaText, payloadText }) {
  const controller = new AbortController()
  const timeoutId = setTimeout(() => controller.abort(), REQUEST_TIMEOUT_MS)

  let response

  try {
    response = await fetch(`${API_URL}/api/validate-payload`, {
      method: 'POST',
      headers: {
        'Content-Type': 'application/json'
      },
      body: JSON.stringify({
        mode,
        schema_text: schemaText,
        payload_text: payloadText
      }),
      signal: controller.signal
    })
  } catch (error) {
    if (error instanceof DOMException && error.name === 'AbortError') {
      throw new Error('El servidor tardó demasiado en responder. Inténtalo de nuevo.')
    }

    throw new Error(
      `No se pudo conectar con el servidor de validación en ${API_URL}. Verifica que FastAPI esté en ejecución.`
    )
  } finally {
    clearTimeout(timeoutId)
  }

  let payload = null

  try {
    payload = await response.json()
  } catch {
    payload = null
  }

  if (!response.ok) {
    throw new Error(extractErrorMessage(payload, response.status))
  }

  if (!payload || typeof payload !== 'object') {
    throw new Error('El servidor devolvió una respuesta inválida.')
  }

  return payload
}

/**
 * Obtiene el catálogo de suites de prueba con sus payloads enlazados.
 *
 * @param {{ format?: AnalysisMode }} [options]
 * @returns {Promise<TestSuitesResponse>}
 */
export async function fetchTestSuites({ format } = {}) {
  const controller = new AbortController()
  const timeoutId = setTimeout(() => controller.abort(), REQUEST_TIMEOUT_MS)

  const params = new URLSearchParams()

  if (format === 'json' || format === 'xsd') {
    params.set('format', format)
  }

  const query = params.toString()
  const url = `${API_URL}/api/test-suites${query ? `?${query}` : ''}`

  let response

  try {
    response = await fetch(url, { signal: controller.signal })
  } catch (error) {
    if (error instanceof DOMException && error.name === 'AbortError') {
      throw new Error('El servidor tardó demasiado en responder. Inténtalo de nuevo.')
    }

    throw new Error(
      `No se pudieron cargar las suites de prueba desde ${API_URL}. Verifica que FastAPI esté en ejecución.`
    )
  } finally {
    clearTimeout(timeoutId)
  }

  let payload = null

  try {
    payload = await response.json()
  } catch {
    payload = null
  }

  if (!response.ok) {
    throw new Error(extractErrorMessage(payload, response.status))
  }

  if (!payload || typeof payload !== 'object' || !Array.isArray(payload.suites)) {
    throw new Error('El servidor devolvió un catálogo de suites inválido.')
  }

  return payload
}
