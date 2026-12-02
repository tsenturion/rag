<script setup lang="ts">
import type { ComparisonReport } from './api'
import { duration, roleLabel } from './presentation'
import UsageSummary from './UsageSummary.vue'
import RunSources from './RunSources.vue'
import UiRichText from '../../shared/ui/UiRichText.vue'
import UiRecordDetails from '../../shared/ui/UiRecordDetails.vue'
import UiAlert from '../../shared/ui/UiAlert.vue'
defineProps<{ report: ComparisonReport }>()
</script>
<template>
  <section class="run-comparison" aria-label="Сравнение single-agent и multi-agent">
    <h2>Сравнение single-agent и multi-agent</h2>
    <article v-for="item in report.cases" :key="item.id">
      <UiRichText :text="item.request" format="plain" />
      <div class="compare-grid">
        <section
          v-for="mode in [item.single, item.multi]"
          :key="mode.mode"
          :aria-label="mode.mode === 'single' ? 'Single-agent' : 'Multi-agent'"
        >
          <h3>{{ mode.mode === 'single' ? 'Single-agent' : 'Multi-agent' }}</h3>
          <UiAlert v-if="mode.degraded" tone="warning"
            >Режим завершён с ограничениями; проверьте ошибки запуска.</UiAlert
          >
          <UsageSummary :usage="mode.usage" :estimated="mode.mode === 'single'" />
          <UiRichText :text="mode.answer" format="markdown" />
          <RunSources :citations="mode.citations ?? []" />
          <details>
            <summary>Критерии и инструменты</summary>
            <UiRecordDetails
              :record="{
                Оценка: mode.quality.score,
                Проверки: mode.quality.checks,
                Инструменты: mode.tool_calls,
                Роли: mode.selected_agents?.map(roleLabel),
              }"
            />
          </details>
        </section>
      </div>
      <UiRecordDetails
        :record="{
          'Разница длительности (multi − single)': duration(item.duration_delta_ms),
          'Разница токенов': item.token_delta,
          'Разница оценки': item.quality_delta,
          'Разница стоимости, RUB': item.cost_delta_rub ?? 'Недоступна',
        }"
      />
    </article>
    <details>
      <summary>Данные о конвертации стоимости</summary>
      <UiRecordDetails
        :record="{
          'Single по валютам': report.total_single_costs_by_currency,
          'Multi по валютам': report.total_multi_costs_by_currency,
          'Single, RUB': report.total_single_cost_rub,
          'Multi, RUB': report.total_multi_cost_rub,
        }"
      />
    </details>
  </section>
</template>
<style scoped>
h2 {
  font-size: 1.125rem;
}
h3 {
  font-size: 1rem;
}
.compare-grid {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 24px;
  margin: 20px 0;
}
.compare-grid > section {
  min-width: 0;
  border-top: 1px solid var(--ui-border);
  padding-top: 12px;
}
details {
  margin: 16px 0;
}
summary {
  cursor: pointer;
}
@media (max-width: 1000px) {
  .compare-grid {
    grid-template-columns: minmax(0, 1fr);
  }
}
</style>
