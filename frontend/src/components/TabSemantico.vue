<template>
  <section class="locked-view">
    <header class="view-heading">
      <div>
        <h2 class="view-title">Análisis Semántico</h2>
        <p class="view-description">
          Esta fase recorrerá el AST y lo validará contra el meta-esquema: resolución de
          referencias, detección de bucles y tipos válidos.
        </p>
      </div>
      <span class="locked-badge">Pendiente</span>
    </header>

    <div class="locked-placeholder">
      La fase semántica se habilitará en una próxima iteración.
    </div>
  </section>
</template>

<style scoped>
.locked-view {
  display: flex;
  flex-direction: column;
  gap: 20px;
}

.view-heading {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 20px;
}

.view-title {
  margin: 0;
  font-size: 1.15rem;
  font-weight: 650;
}

.view-description {
  max-width: 720px;
  margin: 5px 0 0;
  color: var(--color-text-secondary);
  font-size: 0.83rem;
}

.locked-badge {
  flex: 0 0 auto;
  padding: 2px 8px;
  background-color: var(--color-surface-sunken);
  border: 1px solid var(--color-border);
  border-radius: 999px;
  color: var(--color-text-muted);
  font-size: 0.64rem;
  font-weight: 600;
  white-space: nowrap;
}

.locked-placeholder {
  display: flex;
  align-items: center;
  justify-content: center;
  min-height: 260px;
  background-color: var(--color-surface-muted);
  border: 1px dashed var(--color-border-strong);
  border-radius: var(--radius-md);
  color: var(--color-text-muted);
  font-size: 0.82rem;
  text-align: center;
}
</style>
