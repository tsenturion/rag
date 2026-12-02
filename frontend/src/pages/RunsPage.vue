<script setup lang="ts">
import { computed, onMounted } from 'vue'
import { ChevronRight, Eye, GitCompareArrows, Play, RefreshCw, Square } from 'lucide-vue-next'
import { useRuns, errorText, errorRequestId } from '../features/runs/useRuns'
import { duration, roleLabel, timestamp } from '../features/runs/presentation'
import { active, statusLabels } from '../features/knowledge/presentation'
import RunDetails from '../features/runs/RunDetails.vue'
import RunComparison from '../features/runs/RunComparison.vue'
import UiAlert from '../shared/ui/UiAlert.vue'
import UiBadge from '../shared/ui/UiBadge.vue'
import UiButton from '../shared/ui/UiButton.vue'
import UiDialog from '../shared/ui/UiDialog.vue'
import UiSelect from '../shared/ui/UiSelect.vue'
import UiTable from '../shared/ui/UiTable.vue'
import UiTextField from '../shared/ui/UiTextField.vue'

const {
  auth,
  canLaunch,
  canOperate,
  profiles,
  stageProfiles,
  selectedProfile,
  operations,
  history,
  operationCursor,
  historyCursor,
  run,
  comparison,
  mode,
  profileId,
  message,
  launchOpen,
  state,
  log,
  busy,
  errors,
  refresh,
  loadOperations,
  loadHistory,
  begin,
  launch,
  retry,
  cancel,
  selectOperation,
  selectRun,
  loadResult,
  loadLogs,
} = useRuns()
const profileOptions = computed(() => [
  { value: '', label: 'Выберите профиль' },
  ...stageProfiles.value.map((item) => ({ value: item.id, label: item.title })),
])
const jobs = computed(() =>
  operations.value.map((item) => ({
    ...item,
    _title:
      item.request.message ||
      profiles.value.find((profile) => profile.id === item.profile)?.title ||
      item.profile,
    _status: statusLabels[item.status],
    _time: timestamp(item.created_at),
  })),
)
const runs = computed(() =>
  history.value.map((item) => ({
    ...item,
    id: item.run_id,
    _time: item.lifecycle?.[0]?.created_at
      ? timestamp(item.lifecycle[0].created_at)
      : 'Не записано',
    _roles: item.selected_agents?.map(roleLabel).join(', ') || '—',
    _duration: duration(item.usage?.duration_ms ?? 0),
  })),
)
onMounted(() => void refresh())
</script>
<template>
  <section class="runs-page" aria-label="Запуски агентов">
    <header class="page-heading">
      <h1>Запуски агентов</h1>
      <div class="runs-toolbar">
        <UiButton
          icon-only
          label="Обновить запуски"
          :busy="Boolean(busy.operations || busy.history)"
          @click="refresh"
          ><template #icon><RefreshCw :size="18" /></template
        ></UiButton>
        <UiButton v-if="canLaunch" @click="begin('agent-compare')"
          ><template #icon><GitCompareArrows :size="18" /></template>Сравнить режимы</UiButton
        >
        <UiButton v-if="canLaunch" variant="primary" @click="begin('multi-agent')"
          ><template #icon><Play :size="18" /></template>Новая задача</UiButton
        >
      </div>
    </header>
    <UiAlert
      v-for="key in ['profiles', 'operations', 'history']"
      v-show="errors[key]"
      :key="key"
      tone="danger"
      ><p>{{ errorText(errors[key]) }}</p>
      <p v-if="errorRequestId(errors[key])">Запрос: {{ errorRequestId(errors[key]) }}</p></UiAlert
    >
    <UiTable
      v-if="canOperate"
      :rows="jobs"
      :columns="[
        { key: '_title', label: 'Задача' },
        { key: 'profile', label: 'Профиль', width: '180px' },
        { key: '_status', label: 'Состояние', width: '160px' },
        { key: '_time', label: 'Создана', width: '180px' },
        { key: '_actions', label: 'Детали', width: '80px' },
      ]"
      caption="Задания агентов"
      :busy="Boolean(busy.operations)"
      empty-text="Заданий пока нет."
    >
      <template #cell-_status="{ row }"
        ><UiBadge
          :tone="
            row.status === 'completed' ? 'success' : row.status === 'failed' ? 'danger' : 'neutral'
          "
          >{{ row._status }}</UiBadge
        ></template
      >
      <template #cell-_actions="{ row }"
        ><UiButton
          icon-only
          :label="`Открыть задание: ${row.id}`"
          @click="selectOperation(String(row.id))"
          ><template #icon><Eye :size="18" /></template></UiButton
      ></template>
    </UiTable>
    <UiButton v-if="operationCursor" :busy="Boolean(busy.operations)" @click="loadOperations(true)"
      >Ещё задания<template #icon><ChevronRight :size="18" /></template
    ></UiButton>
    <section
      v-if="state.operation || state.error || state.status === 'unknown'"
      class="runs-job"
      aria-label="Задание агента"
    >
      <header>
        <h2>{{ state.operation?.request.message || 'Отправка задания' }}</h2>
        <UiBadge>{{ statusLabels[state.status] }}</UiBadge>
      </header>
      <p class="runs-id">{{ state.operation?.id }}</p>
      <UiAlert v-if="state.error || state.operation?.error" tone="danger"
        ><p>{{ state.operation?.error || errorText(state.error) }}</p>
        <p v-if="errorRequestId(state.error)">Запрос: {{ errorRequestId(state.error) }}</p></UiAlert
      >
      <UiAlert v-if="state.status === 'unknown'" tone="warning" title="Сервер мог принять задачу"
        ><UiButton v-if="canLaunch" @click="retry">Повторить с прежним ключом</UiButton></UiAlert
      >
      <div class="runs-toolbar">
        <UiButton
          v-if="state.operation && active(state.operation.status) && canLaunch"
          variant="danger"
          @click="cancel"
          ><template #icon><Square :size="16" /></template>Запросить отмену</UiButton
        ><UiButton
          v-if="state.operation"
          icon-only
          label="Обновить журнал"
          :busy="Boolean(busy.logs)"
          @click="loadLogs()"
          ><template #icon><RefreshCw :size="18" /></template
        ></UiButton>
      </div>
      <details>
        <summary>Журнал выполнения</summary>
        <pre class="runs-log" tabindex="0">{{ log || 'Записей пока нет.' }}</pre>
        <UiAlert v-if="errors.logs" tone="danger">{{ errorText(errors.logs) }}</UiAlert>
      </details>
    </section>
    <p v-if="busy.result" role="status">Загрузка результата…</p>
    <UiAlert v-if="errors.result" tone="danger"
      ><p>{{ errorText(errors.result) }}</p>
      <UiButton v-if="state.operation" @click="loadResult()">Повторить чтение</UiButton></UiAlert
    >
    <RunDetails v-if="run" :result="run" />
    <RunComparison v-if="comparison" :report="comparison" />
    <details class="runs-archive" :open="!state.operation && !run && !comparison">
      <summary>Сохранённые запуски</summary>
      <UiTable
        :rows="runs"
        :columns="[
          { key: '_time', label: 'Время', width: '190px' },
          { key: '_roles', label: 'Роли' },
          { key: '_duration', label: 'Длительность', width: '130px' },
          { key: '_actions', label: 'Детали', width: '80px' },
        ]"
        caption="Сохранённые запуски"
        :busy="Boolean(busy.history)"
        empty-text="Запусков пока нет."
        ><template #cell-_actions="{ row }"
          ><UiButton
            icon-only
            :label="`Открыть запуск: ${row.run_id}`"
            @click="selectRun(String(row.run_id))"
            ><template #icon><Eye :size="18" /></template></UiButton></template
      ></UiTable>
      <UiButton v-if="historyCursor" :busy="Boolean(busy.history)" @click="loadHistory(true)"
        >Ещё запуски<template #icon><ChevronRight :size="18" /></template
      ></UiButton>
    </details>
    <UiDialog
      v-model:open="launchOpen"
      :title="mode === 'multi-agent' ? 'Новая задача' : 'Сравнить режимы'"
      :busy="Boolean(busy.launch)"
    >
      <form id="agent-launch" class="runs-form" @submit.prevent="launch">
        <UiSelect
          v-model="profileId"
          label="Профиль запуска"
          :options="profileOptions"
          required
          :disabled="Boolean(busy.launch)"
        />
        <UiBadge
          v-if="selectedProfile"
          :tone="selectedProfile.worker_ready ? 'success' : 'warning'"
          >{{ selectedProfile.worker_ready ? 'Worker готов' : 'Worker недоступен' }}</UiBadge
        >
        <UiTextField
          v-model="message"
          label="Задача"
          multiline
          required
          :rows="6"
          :maxlength="auth.config?.limits.request_max_chars ?? 10000"
          :disabled="Boolean(busy.launch)"
        />
        <UiAlert tone="warning">{{
          mode === 'agent-compare'
            ? 'Запрос будет выполнен дважды: single-agent и multi-agent. Вызовы API оплачиваются отдельно.'
            : 'Агенты могут вызывать модели и инструменты. Вызовы API оплачиваются отдельно.'
        }}</UiAlert>
        <UiAlert v-if="errors.launch" tone="danger"
          ><p>{{ errorText(errors.launch) }}</p>
          <p v-if="errorRequestId(errors.launch)">
            Запрос: {{ errorRequestId(errors.launch) }}
          </p></UiAlert
        >
      </form>
      <template #footer
        ><UiButton :disabled="Boolean(busy.launch)" @click="launchOpen = false">Отмена</UiButton
        ><UiButton
          type="submit"
          form="agent-launch"
          variant="primary"
          :busy="Boolean(busy.launch)"
          :disabled="!message.trim() || !selectedProfile?.worker_ready"
          ><template #icon><Play :size="18" /></template>Запустить</UiButton
        ></template
      >
    </UiDialog>
  </section>
</template>
<style scoped>
.runs-page {
  min-width: 0;
}
.runs-toolbar {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 8px;
}
.runs-job {
  border-top: 1px solid var(--ui-border);
  padding: 20px 0;
  margin-top: 20px;
}
.runs-job header {
  display: flex;
  align-items: start;
  justify-content: space-between;
  gap: 16px;
}
h2 {
  font-size: 1.125rem;
  overflow-wrap: anywhere;
  margin: 0;
}
.runs-id {
  overflow-wrap: anywhere;
  font-size: 0.8125rem;
  color: var(--ui-muted);
}
.runs-log {
  max-height: 320px;
  overflow: auto;
  padding: 16px;
  background: var(--ui-code);
  font: 0.8125rem/1.6 var(--ui-mono);
}
.runs-archive {
  margin: 24px 0;
}
summary {
  cursor: pointer;
  padding: 12px 0;
}
.runs-form {
  display: grid;
  gap: 16px;
}
:deep(.ui-table) {
  min-width: 780px;
}
@media (max-width: 700px) {
  .page-heading {
    align-items: start;
    flex-direction: column;
  }
}
</style>
