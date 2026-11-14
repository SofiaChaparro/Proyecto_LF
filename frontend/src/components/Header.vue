<script setup>
const links = [
  { label: 'Documentación', href: '#' },
  { label: 'Acerca de', href: '#' }
]
</script>

<template>
  <header class="site-header">
    <div class="site-header__inner">
      <div class="brand">
        <span class="brand__rule" aria-hidden="true"></span>
        <div class="brand__text">
          <h1 class="brand__title">DPDA sobre JSON Schema y XSD</h1>
          <p class="brand__subtitle">Procesamiento y validación de contratos</p>
        </div>
      </div>

      <nav class="site-nav" aria-label="Navegación principal">
        <a
          v-for="link in links"
          :key="link.label"
          class="site-nav__link"
          :href="link.href"
          @click.prevent
        >
          {{ link.label }}
        </a>
      </nav>
    </div>
  </header>
</template>

<style scoped>
.site-header {
  background-color: var(--color-surface);
  border-bottom: 1px solid var(--color-border);
}

.site-header__inner {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 24px;
  width: 100%;
  max-width: 1180px;
  margin: 0 auto;
  padding: 16px 24px;
}

.brand {
  display: flex;
  align-items: stretch;
  gap: 14px;
  min-width: 0;
}

.brand__rule {
  flex: 0 0 3px;
  background-color: var(--color-accent);
  border-radius: 2px;
}

.brand__text {
  width: max-content;
  max-width: 100%;
  min-width: 0;
}

.brand__title {
  margin: 0;
  color: var(--color-text);
  font-size: 1.08rem;
  font-weight: 650;
  line-height: 1.3;
  letter-spacing: -0.01em;
  white-space: nowrap;
}

.brand__subtitle {
  margin: 3px 0 0;
  color: var(--color-text-muted);
  font-size: 0.78rem;
  line-height: 1.35;
}

.site-nav {
  display: flex;
  flex: 0 0 auto;
  align-items: center;
  gap: 22px;
}

.site-nav__link {
  color: var(--color-text-secondary);
  font-size: 0.86rem;
  font-weight: 500;
  text-decoration: none;
  white-space: nowrap;
  transition: color 120ms ease;
}

.site-nav__link:hover {
  color: var(--color-accent);
  text-decoration: none;
}

@media (max-width: 780px) {
  .site-header__inner {
    flex-wrap: wrap;
    gap: 14px;
  }
}

@media (max-width: 640px) {
  .site-header__inner {
    padding: 14px 16px;
  }

  .brand__title {
    font-size: 0.98rem;
  }

  .brand__subtitle {
    font-size: 0.74rem;
  }

  .site-nav {
    gap: 18px;
    padding-left: 17px;
  }
}
</style>
