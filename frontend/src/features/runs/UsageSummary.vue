<script setup lang="ts">
import type { UsageMetrics } from './api'
import { cost, duration } from './presentation'
defineProps<{ usage?: UsageMetrics; estimated?: boolean }>()
</script>
<template>
  <dl v-if="usage" class="usage-summary">
    <div>
      <dt>Длительность</dt>
      <dd>{{ duration(usage.duration_ms ?? 0) }}</dd>
    </div>
    <div>
      <dt>Токены ввода / вывода</dt>
      <dd>{{ usage.input_tokens ?? 0 }} / {{ usage.output_tokens ?? 0 }}</dd>
    </div>
    <div>
      <dt>Оценённые токены</dt>
      <dd>{{ usage.estimated_tokens ?? 0 }}{{ estimated ? ' · оценка single-agent' : '' }}</dd>
    </div>
    <div>
      <dt>LLM / tools</dt>
      <dd>{{ usage.llm_calls ?? 0 }} / {{ usage.tool_calls ?? 0 }}</dd>
    </div>
    <div>
      <dt>Оценка стоимости</dt>
      <dd>{{ cost(usage) }}</dd>
    </div>
    <div v-if="usage.exchange_rate_source">
      <dt>Курс</dt>
      <dd>
        {{ usage.exchange_rate_source }} ·
        {{ Object.values(usage.exchange_rate_dates ?? {}).join(', ')
        }}{{ usage.exchange_rate_stale ? ' · сохранённый курс' : '' }}
      </dd>
    </div>
  </dl>
</template>
<style scoped>
.usage-summary {
  display: flex;
  flex-wrap: wrap;
  gap: 16px 28px;
  margin: 16px 0;
}
dt {
  font-size: 0.8125rem;
  color: var(--ui-muted);
}
dd {
  margin: 4px 0 0;
  overflow-wrap: anywhere;
}
</style>
