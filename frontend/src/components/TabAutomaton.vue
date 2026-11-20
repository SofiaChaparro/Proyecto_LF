<script setup>
import { computed } from 'vue'
import { useAnalysisStore } from '../stores/analysisStore'

const { state } = useAnalysisStore()

const automaton = computed(() => state.analysisData?.automaton ?? null)
const nodes = computed(() => automaton.value?.graph?.nodes ?? [])
const edges = computed(() => automaton.value?.graph?.edges ?? [])
const metrics = computed(() => automaton.value?.metrics ?? null)

const layout = computed(() => {
  const list = nodes.value
  const radius = 180
  const cx = 260
  const cy = 260
  const positions = {}
  list.forEach((node, index) => {
    const angle = (2 * Math.PI * index) / Math.max(list.length, 1)
    positions[node.id] = {
      x: cx + radius * Math.cos(angle),
      y: cy + radius * Math.sin(angle)
    }
  })
  return { positions, radius, cx, cy }
})

const hasAutomaton = computed(() => Boolean(automaton.value))
</script>

<template>
  <section class="view">
    <header class="heading">
      <h2 class="title">Visualización del autómata DPDA</h2>
      <p class="desc">Grafo de estados y transiciones del DPDA ponderado generado para el esquema analizado.</p>
    </header>

    <div v-if="!hasAutomaton" class="empty">Analiza un esquema válido para visualizar el autómata.</div>

    <template v-else>
      <div class="metrics">
        <div class="metric"><span>Estados</span><strong>{{ metrics?.states_after_min ?? nodes.length }}</strong></div>
        <div class="metric"><span>Transiciones</span><strong>{{ edges.length }}</strong></div>
        <div class="metric"><span>Inicial</span><strong>q{{ automaton.initial_state }}</strong></div>
        <div class="metric"><span>Aceptación</span><strong>q{{ automaton.accept_state }}</strong></div>
        <div class="metric"><span>Determinista</span><strong>{{ automaton.deterministic ? 'Sí' : 'No' }}</strong></div>
      </div>

      <svg class="graph" viewBox="0 0 520 520" xmlns="http://www.w3.org/2000/svg">
        <defs>
          <marker id="arrow" markerWidth="8" markerHeight="8" refX="7" refY="4" orient="auto">
            <path d="M0,0 L8,4 L0,8 z" fill="#94a3b8" />
          </marker>
        </defs>
        <g>
          <line
            v-for="(edge, index) in edges"
            :key="index"
            :x1="layout.positions[edge.src]?.x ?? 0"
            :y1="layout.positions[edge.src]?.y ?? 0"
            :x2="layout.positions[edge.dst]?.x ?? 0"
            :y2="layout.positions[edge.dst]?.y ?? 0"
            stroke="#cbd5e1"
            stroke-width="1"
            marker-end="url(#arrow)"
            opacity="0.7"
          />
        </g>
        <g>
          <circle
            v-for="node in nodes"
            :key="node.id"
            :cx="layout.positions[node.id]?.x ?? 0"
            :cy="layout.positions[node.id]?.y ?? 0"
            r="16"
            :fill="node.is_accept ? '#ecfdf5' : node.is_initial ? '#fffbeb' : '#f1f5f9'"
            :stroke="node.is_accept ? '#10b981' : node.is_initial ? '#f59e0b' : '#94a3b8'"
            stroke-width="2"
          />
          <text
            v-for="node in nodes"
            :key="'t'+node.id"
            :x="layout.positions[node.id]?.x ?? 0"
            :y="(layout.positions[node.id]?.y ?? 0) + 4"
            text-anchor="middle"
            font-size="9"
            fill="#1e293b"
          >q{{ node.id }}</text>
        </g>
      </svg>
    </template>
  </section>
</template>

<style scoped>
.view { display:flex; flex-direction:column; gap:16px; }
.heading h2 { margin:0; font-size:1.1rem; }
.desc { margin:4px 0 0; color:#64748b; font-size:.82rem; }
.empty { padding:40px; text-align:center; color:#64748b; border:1px dashed #cbd5e1; border-radius:8px; }
.metrics { display:grid; grid-template-columns:repeat(5,minmax(0,1fr)); gap:10px; }
.metric { background:#f8fafc; border:1px solid #e2e8f0; border-radius:8px; padding:10px; display:flex; flex-direction:column; gap:4px; }
.metric span { color:#64748b; font-size:.62rem; text-transform:uppercase; }
.metric strong { color:#1e293b; font-family:monospace; }
.graph { width:100%; max-width:520px; height:auto; border:1px solid #e2e8f0; border-radius:8px; background:#fff; }
</style>
PY