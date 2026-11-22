<script setup>
import { onErrorCaptured, ref } from 'vue'

const props = defineProps({
  tabId: {
    type: String,
    default: 'pestaña'
  }
})

const error = ref(null)
const renderKey = ref(0)

onErrorCaptured((err) => {
  error.value = err instanceof Error ? err : new Error(String(err))
  return false
})

function retry() {
  error.value = null
  renderKey.value += 1
}
</script>

<template>
  <div v-if="error" class="tab-error-boundary" role="alert">
    <h3 class="tab-error-boundary__title">Error en {{ tabId }}</h3>
    <p class="tab-error-boundary__message">
      {{ error?.message || 'Se produjo un error inesperado al renderizar esta pestaña.' }}
    </p>
    <button class="button button--secondary" type="button" @click="retry">
      Reintentar
    </button>
  </div>
  <div v-else :key="renderKey">
    <slot />
  </div>
</template>

<style scoped>
.tab-error-boundary {
  padding: 24px;
  border: 1px solid #fecaca;
  border-radius: 12px;
  background-color: #fff1f2;
  color: #991b1b;
}

.tab-error-boundary__title {
  margin: 0 0 8px;
  font-size: 1rem;
}

.tab-error-boundary__message {
  margin: 0 0 12px;
  font-family: var(--font-mono);
  font-size: 0.78rem;
  white-space: pre-wrap;
}

.tab-error-boundary .button {
  width: auto;
}
</style>