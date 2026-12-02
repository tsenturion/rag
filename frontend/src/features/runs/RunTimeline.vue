<script setup lang="ts">
import { computed } from 'vue'
import type { MultiAgentResponse } from './api'
import { buildRunGraph } from './graph'

const props = defineProps<{ response: MultiAgentResponse }>()
const events = computed(() => buildRunGraph(props.response).events)
const dateFormat = new Intl.DateTimeFormat('ru-RU', { dateStyle: 'short', timeStyle: 'medium' })
const durationFormat = new Intl.NumberFormat('ru-RU', { maximumFractionDigits: 1 })

function duration(ms: number): string {
  return ms < 1000 ? `${ms} мс` : `${durationFormat.format(ms / 1000)} с`
}
</script>

<template>
  <section class="run-timeline" aria-label="Хронология выполнения">
    <ol v-if="events.length">
      <li v-for="event in events" :key="event.id">
        <time :datetime="event.timestamp">{{ dateFormat.format(event.time) }}</time>
        <div>
          <strong>{{ event.label }}</strong>
          <span v-if="event.detail">{{ event.detail }}</span>
          <span v-if="event.durationMs !== undefined">{{ duration(event.durationMs) }}</span>
        </div>
      </li>
    </ol>
    <p v-else>Событий с отметкой времени нет.</p>
  </section>
</template>

<style scoped>
.run-timeline {
  min-width: 0;
}
.run-timeline ol {
  list-style: none;
  margin: 0;
  padding: 0;
}
.run-timeline li {
  display: grid;
  grid-template-columns: minmax(130px, 175px) minmax(0, 1fr);
  gap: var(--ui-space-4);
  padding: var(--ui-space-3) 0;
  border-bottom: 1px solid var(--ui-border);
  overflow-wrap: anywhere;
}
.run-timeline time {
  color: var(--ui-muted);
  font-variant-numeric: tabular-nums;
}
.run-timeline li div {
  display: flex;
  flex-wrap: wrap;
  gap: var(--ui-space-2);
}
.run-timeline strong {
  font-weight: 650;
}
.run-timeline li span {
  color: var(--ui-muted);
}
.run-timeline p {
  color: var(--ui-muted);
}
@media (max-width: 600px) {
  .run-timeline li {
    grid-template-columns: 1fr;
    gap: 2px;
  }
}
</style>
