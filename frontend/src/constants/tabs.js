export const TAB_IDS = Object.freeze({
  SCHEMA: 'schema',
  LEXICAL: 'lexical',
  SYNTAX: 'syntax',
  SEMANTIC: 'semantic',
  PAYLOAD: 'payload'
})

export const TAB_BACKEND_KEYS = Object.freeze({
  [TAB_IDS.SCHEMA]: 'esquema',
  [TAB_IDS.LEXICAL]: 'lexico',
  [TAB_IDS.SYNTAX]: 'sintactico',
  [TAB_IDS.SEMANTIC]: 'semantico',
  [TAB_IDS.PAYLOAD]: 'payload'
})

export const INITIAL_UNLOCKED_TABS = Object.freeze([TAB_BACKEND_KEYS[TAB_IDS.SCHEMA]])
