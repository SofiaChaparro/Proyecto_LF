<script setup>
import AppHeader from './components/Header.vue'
import TabsContainer from './components/TabsContainer.vue'
</script>

<template>
  <div class="app-shell">
    <AppHeader />

    <main class="app-main">
      <TabsContainer />
    </main>

    <footer class="app-footer">
      <div class="app-footer__inner">
        <p>
          Interfaz conectada al backend de análisis DPDA. El estado de cada ejecución se muestra
          en la pestaña Esquema.
        </p>
      </div>
    </footer>
  </div>
</template>

<style scoped>
.app-shell {
  display: flex;
  flex-direction: column;
  min-height: 100vh;
}

.app-main {
  flex: 1;
  width: 100%;
  max-width: 1180px;
  margin: 0 auto;
  padding: 30px 24px 44px;
}

.app-footer {
  border-top: 1px solid var(--color-border);
  background-color: var(--color-surface-muted);
}

.app-footer__inner {
  max-width: 1180px;
  margin: 0 auto;
  padding: 16px 24px;
}

.app-footer p {
  margin: 0;
  color: var(--color-text-muted);
  font-size: 0.78rem;
}

@media (max-width: 640px) {
  .app-main {
    padding: 20px 14px 32px;
  }

  .app-footer__inner {
    padding: 14px 16px;
  }
}
</style>
