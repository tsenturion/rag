<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { Eye } from 'lucide-vue-next'
import type { MultiAgentResponse } from './api'
import { duration, roleLabel, statusLabel, timestamp } from './presentation'
import RunGraph from './RunGraph.vue'
import RunTimeline from './RunTimeline.vue'
import RunSources from './RunSources.vue'
import UsageSummary from './UsageSummary.vue'
import UiAlert from '../../shared/ui/UiAlert.vue'
import UiBadge from '../../shared/ui/UiBadge.vue'
import UiButton from '../../shared/ui/UiButton.vue'
import UiDialog from '../../shared/ui/UiDialog.vue'
import UiRichText from '../../shared/ui/UiRichText.vue'
import UiRecordDetails from '../../shared/ui/UiRecordDetails.vue'
import UiTable from '../../shared/ui/UiTable.vue'

const props = defineProps<{ result: MultiAgentResponse }>()
const tab = ref('answer'),
  taskId = ref('')
const tabs = [
  { id: 'answer', label: 'Ответ' },
  { id: 'plan', label: 'План и подзадачи' },
  { id: 'graph', label: 'Граф' },
  { id: 'timeline', label: 'Временная шкала' },
  { id: 'models', label: 'Модели' },
  { id: 'review', label: 'Критик' },
]
const task = computed(() => props.result.tasks?.find((item) => item.id === taskId.value))
const taskResults = computed(
  () => props.result.task_results?.filter((item) => item.task_id === taskId.value) ?? [],
)
const taskOpen = computed({
  get: () => !!taskId.value,
  set: (value) => {
    if (!value) taskId.value = ''
  },
})
const tasks = computed(() =>
  (props.result.tasks ?? []).map((item) => ({
    ...item,
    _role: roleLabel(item.assigned_to || '—'),
    _state: statusLabel(
      props.result.task_results?.find((result) => result.task_id === item.id)?.state ?? item.state,
    ),
    _position: item.position + 1,
  })),
)
const calls = computed(() =>
  (props.result.llm_calls ?? []).map((call, index) => ({
    ...call,
    id: String(index),
    _role: roleLabel(call.role),
    _time: timestamp(call.started_at),
    _duration: duration(call.usage?.duration_ms ?? 0),
    _tokens: `${call.usage?.input_tokens ?? 0} / ${call.usage?.output_tokens ?? 0}`,
  })),
)
const configured = computed(() =>
  (props.result.llm_routes ?? []).map((route) => ({
    ...route,
    id: route.role,
    _role: roleLabel(route.role),
  })),
)
watch(
  () => props.result.run_id,
  () => {
    tab.value = 'answer'
    taskId.value = ''
  },
)
function moveTab(event: KeyboardEvent, delta: number) {
  tab.value =
    tabs[(tabs.findIndex((item) => item.id === tab.value) + tabs.length + delta) % tabs.length]!.id
  ;(event.currentTarget as HTMLElement).parentElement
    ?.querySelector<HTMLElement>(`#run-tab-${tab.value}`)
    ?.focus()
}
</script>
<template>
  <section class="run-details" aria-label="Результат запуска">
    <header>
      <h2>Результат запуска</h2>
      <UiBadge :tone="result.degraded ? 'warning' : 'success'">{{
        result.degraded ? 'С ограничениями' : 'Завершён'
      }}</UiBadge>
    </header>
    <p class="run-id">
      {{ result.run_id }} ·
      {{ result.execution_mode === 'parallel' ? 'Параллельно' : 'Последовательно' }}
    </p>
    <UiAlert v-if="result.degraded" tone="warning"
      >Не все шаги завершились успешно. Проверьте подзадачи и события.</UiAlert
    >
    <UsageSummary v-if="result.usage" :usage="result.usage" />
    <div class="run-tabs" role="tablist" aria-label="Подробности запуска">
      <button
        v-for="item in tabs"
        :id="`run-tab-${item.id}`"
        :key="item.id"
        type="button"
        role="tab"
        :aria-selected="tab === item.id"
        :aria-controls="`run-panel-${item.id}`"
        :tabindex="tab === item.id ? 0 : -1"
        @click="tab = item.id"
        @keydown.right.prevent="moveTab($event, 1)"
        @keydown.left.prevent="moveTab($event, -1)"
      >
        {{ item.label }}
      </button>
    </div>
    <section
      :id="`run-panel-${tab}`"
      role="tabpanel"
      :aria-labelledby="`run-tab-${tab}`"
      tabindex="0"
    >
      <template v-if="tab === 'answer'"
        ><UiRichText :text="result.answer" format="markdown" /><RunSources
          :citations="result.citations ?? []"
      /></template>
      <template v-else-if="tab === 'plan'">
        <UiTable
          :rows="tasks"
          :columns="[
            { key: '_position', label: '№', width: '60px' },
            { key: 'title', label: 'Подзадача' },
            { key: '_role', label: 'Роль', width: '180px' },
            { key: '_state', label: 'Состояние', width: '140px' },
            { key: '_actions', label: 'Детали', width: '80px' },
          ]"
          caption="План запуска"
        >
          <template #cell-_actions="{ row }"
            ><UiButton
              icon-only
              :label="`Открыть подзадачу: ${row.title}`"
              @click="taskId = String(row.id)"
              ><template #icon><Eye :size="18" /></template></UiButton
          ></template>
        </UiTable>
      </template>
      <RunGraph v-else-if="tab === 'graph'" :response="result" @select-task="taskId = $event" />
      <RunTimeline v-else-if="tab === 'timeline'" :response="result" />
      <template v-else-if="tab === 'models'">
        <h3>Фактические вызовы</h3>
        <UiTable
          :rows="calls"
          :columns="[
            { key: '_role', label: 'Роль' },
            { key: 'provider', label: 'Провайдер' },
            { key: 'model', label: 'Модель' },
            { key: '_time', label: 'Время' },
            { key: '_duration', label: 'Длительность' },
            { key: '_tokens', label: 'Ввод / вывод' },
          ]"
          caption="Фактические LLM-вызовы"
          empty-text="Вызовы не зафиксированы в этом запуске."
        />
        <details>
          <summary>Настроенные маршруты ролей</summary>
          <UiTable
            :rows="configured"
            :columns="[
              { key: '_role', label: 'Роль' },
              { key: 'profile', label: 'Профиль' },
              { key: 'provider', label: 'Провайдер' },
              { key: 'model', label: 'Модель' },
            ]"
            caption="Маршруты ролей"
          />
        </details>
      </template>
      <template v-else-if="tab === 'review'">
        <UiRichText v-if="result.review" :text="result.review" format="markdown" />
        <p v-else class="ui-empty">Заключение критика отсутствует.</p>
        <UiRecordDetails
          v-if="result.quality"
          :record="{
            Оценка: result.quality.score,
            Проверки: result.quality.checks,
            Замечания: result.quality.notes,
          }"
        />
      </template>
    </section>
    <UiDialog v-model:open="taskOpen" :title="task?.title || 'Подзадача'">
      <template v-if="task"
        ><UiRichText :text="task.instruction" format="plain" /><UiRecordDetails
          :record="{
            id: task.id,
            Роль: roleLabel(task.assigned_to || '—'),
            capability: task.capability,
            Инструменты: task.required_tools,
          }"
      /></template>
      <article v-for="(item, index) in taskResults" :key="index" class="run-task-result">
        <h3>{{ roleLabel(item.agent_name) }} · {{ statusLabel(item.state) }}</h3>
        <UiAlert v-if="item.error" tone="danger">{{ item.error }}</UiAlert
        ><UiRichText :text="item.content" format="markdown" /><UsageSummary
          v-if="item.usage"
          :usage="item.usage"
        /><RunSources :citations="item.citations ?? []" /><UiRecordDetails
          :record="{
            Инструменты: item.tool_calls,
            Начало: item.started_at,
            Окончание: item.finished_at,
          }"
        />
      </article>
      <p v-if="!taskResults.length" class="ui-empty">Результат подзадачи отсутствует.</p>
    </UiDialog>
  </section>
</template>
<style scoped>
.run-details {
  min-width: 0;
}
header {
  display: flex;
  justify-content: space-between;
  align-items: start;
  gap: 16px;
}
h2 {
  font-size: 1.125rem;
  margin: 0;
}
h3 {
  font-size: 1rem;
}
.run-id {
  color: var(--ui-muted);
  overflow-wrap: anywhere;
  font-size: 0.8125rem;
}
.run-tabs {
  display: flex;
  gap: 4px;
  flex-wrap: wrap;
  border-bottom: 1px solid var(--ui-border);
  margin: 20px 0;
}
.run-tabs button {
  padding: 10px 12px;
  border: 0;
  border-bottom: 3px solid transparent;
  color: var(--ui-muted);
  background: transparent;
  cursor: pointer;
  font: inherit;
}
.run-tabs button[aria-selected='true'] {
  border-bottom-color: var(--ui-accent);
  color: var(--ui-foreground);
}
details {
  margin: 16px 0;
}
summary {
  cursor: pointer;
  padding: 8px 0;
}
.run-task-result {
  border-top: 1px solid var(--ui-border);
  margin-top: 16px;
  padding-top: 12px;
}
:deep(.ui-table) {
  min-width: 760px;
}
</style>
