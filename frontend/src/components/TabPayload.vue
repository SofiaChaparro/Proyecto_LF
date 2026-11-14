<template>
  <section class="payload-view">
    <header class="view-heading">
      <div class="view-heading__text">
        <h2 class="view-title">Valida payload contra el esquema</h2>
        <p class="view-description">
          Espacio destinado a contrastar un payload concreto con el esquema previamente validado.
        </p>
      </div>
      <span class="demo-badge">Vista de demostración</span>
    </header>

    <div
      class="placeholder-area"
      role="region"
      aria-label="Área reservada para la validación del payload contra el esquema"
      aria-disabled="true"
    >
      <div class="placeholder-area__body">
        <span class="readonly-tag">Solo lectura</span>
        <p class="placeholder-area__text">
          Área reservada para la validación del payload contra el esquema
        </p>
        <p class="placeholder-area__hint">
          Aquí se mostrará el resultado de la validación cuando se integre el backend.
        </p>
      </div>
      <span class="soon-badge">Próximamente</span>
    </div>

    <p class="demo-note">
      Esta sección no implementa lógica de validación en la versión actual.
    </p>
  </section>
</template>

<style scoped>
.payload-view {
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

.view-heading__text {
  min-width: 0;
}

.view-title {
  margin: 0;
  font-size: 1.15rem;
  font-weight: 650;
  letter-spacing: -0.01em;
}

.view-description {
  max-width: 720px;
  margin: 5px 0 0;
  color: var(--color-text-secondary);
  font-size: 0.83rem;
}

.demo-badge {
  flex: 0 0 auto;
  padding: 3px 9px;
  background-color: var(--color-surface-muted);
  border: 1px solid var(--color-border);
  border-radius: 999px;
  color: var(--color-text-muted);
  font-size: 0.67rem;
  font-weight: 600;
  letter-spacing: 0.03em;
  white-space: nowrap;
}

.placeholder-area {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 24px;
  min-height: 280px;
  padding: 32px;
  background-color: var(--color-surface-muted);
  border: 1px dashed var(--color-border-strong);
  border-radius: var(--radius-md);
}

.placeholder-area__body {
  max-width: 560px;
}

.readonly-tag {
  display: inline-block;
  margin-bottom: 12px;
  padding: 2px 7px;
  background-color: var(--color-surface);
  border: 1px solid var(--color-border);
  border-radius: 4px;
  color: var(--color-text-muted);
  font-size: 0.62rem;
  font-weight: 650;
  letter-spacing: 0.05em;
  text-transform: uppercase;
}

.placeholder-area__text {
  margin: 0;
  color: var(--color-text-secondary);
  font-family: var(--font-mono);
  font-size: 0.9rem;
  font-weight: 600;
  line-height: 1.6;
}

.placeholder-area__hint {
  margin: 10px 0 0;
  color: var(--color-text-muted);
  font-size: 0.78rem;
}

.soon-badge {
  flex: 0 0 auto;
  padding: 3px 9px;
  background-color: var(--color-surface);
  border: 1px solid var(--color-border);
  border-radius: 999px;
  color: var(--color-text-muted);
  font-size: 0.67rem;
  font-weight: 600;
  white-space: nowrap;
}

.demo-note {
  margin: 0;
  color: var(--color-text-muted);
  font-size: 0.72rem;
}

@media (max-width: 640px) {
  .view-heading {
    flex-direction: column;
    gap: 10px;
  }

  .placeholder-area {
    align-items: flex-start;
    flex-direction: column;
    justify-content: center;
    min-height: 220px;
    padding: 22px;
  }
}
</style>
