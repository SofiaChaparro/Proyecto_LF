/**
 * Construye las líneas del esquema con los fragmentos que el backend marcó como error.
 *
 * @param {string} schemaText
 * @param {import('../api/analysisApi').LexicalError[]} [errors]
 * @returns {Array<{ number: number, segments: Array<{ text: string, error?: boolean, description?: string }> }>}
 */
export function buildHighlightedLines(schemaText, errors = []) {
  const safeText = typeof schemaText === 'string' ? schemaText : ''
  const lines = safeText.split('\n')
  const errorsByLine = new Map()

  for (const error of errors) {
    if (!Number.isInteger(error.fila) || !Number.isInteger(error.col)) {
      continue
    }

    const lineErrors = errorsByLine.get(error.fila) ?? []
    lineErrors.push(error)
    errorsByLine.set(error.fila, lineErrors)
  }

  return lines.map((line, index) => {
    const lineNumber = index + 1
    const lineErrors = (errorsByLine.get(lineNumber) ?? [])
      .map((error) => {
        const start = Math.max(0, error.col - 1)
        const length = Math.max(1, Number(error.longitud) || 1)

        return {
          start,
          end: Math.min(line.length, start + length),
          message: error.mensaje
        }
      })
      .sort((left, right) => left.start - right.start)

    if (lineErrors.length === 0) {
      return {
        number: lineNumber,
        segments: [{ text: line }]
      }
    }

    const segments = []
    let cursor = 0

    for (const error of lineErrors) {
      const start = Math.max(cursor, Math.min(error.start, line.length))
      const end = Math.min(line.length, Math.max(start + 1, error.end))

      if (start > cursor) {
        segments.push({ text: line.slice(cursor, start) })
      }

      if (end > start) {
        segments.push({
          text: line.slice(start, end),
          error: true,
          description: error.message
        })
        cursor = end
      }
    }

    if (cursor < line.length) {
      segments.push({ text: line.slice(cursor) })
    }

    if (segments.length === 0) {
      segments.push({ text: line })
    }

    return {
      number: lineNumber,
      segments
    }
  })
}
