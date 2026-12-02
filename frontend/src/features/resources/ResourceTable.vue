<script setup lang="ts">
import { computed, ref } from 'vue'
import { Eye, RefreshCw } from 'lucide-vue-next'
import { ApiError } from '../../shared/api/client'
import { useResource, resourceRows, type ResourceKind } from './queries'
import { resourceStatusLabel } from './status'
import UiButton from '../../shared/ui/UiButton.vue'
import UiTextField from '../../shared/ui/UiTextField.vue'
import UiSelect from '../../shared/ui/UiSelect.vue'
import UiTable from '../../shared/ui/UiTable.vue'
import UiAlert from '../../shared/ui/UiAlert.vue'
import UiBadge from '../../shared/ui/UiBadge.vue'
import UiDialog from '../../shared/ui/UiDialog.vue'
import UiRecordDetails from '../../shared/ui/UiRecordDetails.vue'
import { useNotifications } from '../../shared/lib/notifications'
import type { TableColumn } from '../../shared/ui/table'

const props = defineProps<{ kind: ResourceKind; title: string }>()
const query = useResource(props.kind)
const notices = useNotifications()
const search = ref('')
const state = ref('')
const selected = ref<Record<string, unknown> | null>(null)
const detailOpen = ref(false)
const columns: TableColumn[] = [
  { key: '_label', label: 'Название', sortable: true },
  { key: '_status', label: 'Состояние', sortable: true, width: '170px' },
  { key: '_id', label: 'Идентификатор', mono: true, width: '220px' },
  { key: '_actions', label: 'Просмотр', width: '110px' },
]
const rows = computed(() =>
  resourceRows(query.data.value).map((row) => ({
    ...row,
    _label: String(
      row.title ||
        row.name ||
        row.display_name ||
        row.key ||
        row.profile ||
        row.session_id ||
        row.id ||
        row.run_id ||
        row.username ||
        '',
    ),
    _status: resourceStatusLabel(row.status, row.active),
    _id: String(row.id || row.run_id || row.session_id || row.username || '—'),
  })),
)
const states = computed(() => [
  { value: '', label: 'Все состояния' },
  ...[...new Set(rows.value.map((row) => row._status))]
    .filter((label) => label !== '—')
    .map((label) => ({ value: label, label })),
])
const filtered = computed(() =>
  rows.value.filter(
    (row) =>
      (!state.value || row._status === state.value) &&
      [row._label, row._id, row._status]
        .join(' ')
        .toLocaleLowerCase('ru')
        .includes(search.value.trim().toLocaleLowerCase('ru')),
  ),
)
function open(row: Record<string, unknown>) {
  // Служебные поля таблицы не являются частью серверного контракта записи.
  selected.value = Object.fromEntries(Object.entries(row).filter(([key]) => !key.startsWith('_')))
  detailOpen.value = true
}
async function refresh() {
  const result = await query.refetch()
  if (!result.error) notices.notify('Список обновлён.', 'success')
}
function tone(status: unknown): 'neutral' | 'success' | 'danger' | 'warning' | 'info' {
  if (['failed', 'interrupted'].includes(String(status))) return 'danger'
  if (['completed', 'resolved', 'active'].includes(String(status))) return 'success'
  if (['cancel_requested', 'reviewing'].includes(String(status))) return 'warning'
  if (['running', 'in_progress'].includes(String(status))) return 'info'
  return 'neutral'
}
</script>

<template>
  <section :aria-label="title">
    <header class="page-heading">
      <h1>{{ title }}</h1>
      <UiButton icon-only label="Обновить" :busy="query.isFetching.value" @click="refresh">
        <template #icon><RefreshCw :size="18" /></template>
      </UiButton>
    </header>
    <UiAlert v-if="query.error.value" tone="danger">
      <p>
        {{
          query.error.value instanceof ApiError ? query.error.value.message : 'Сервер недоступен.'
        }}
      </p>
      <p v-if="query.error.value instanceof ApiError && query.error.value.requestId">
        Запрос: {{ query.error.value.requestId }}
      </p>
    </UiAlert>
    <template v-else>
      <div v-if="rows.length" class="resource-filters" aria-label="Фильтры списка">
        <UiTextField v-model="search" label="Поиск в загруженных записях" type="search" />
        <UiSelect v-model="state" label="Состояние" :options="states" />
      </div>
      <UiTable
        :columns="columns"
        :rows="filtered"
        :caption="title"
        row-key="_id"
        :busy="query.isPending.value"
        :empty-text="rows.length ? 'Подходящих записей нет.' : 'Записей пока нет.'"
      >
        <template #cell-_status="{ row }">
          <UiBadge :tone="tone(row.status)">{{ row._status }}</UiBadge>
        </template>
        <template #cell-_actions="{ row }">
          <UiButton icon-only :label="`Просмотреть: ${row._label}`" @click="open(row)">
            <template #icon><Eye :size="18" /></template>
          </UiButton>
        </template>
      </UiTable>
    </template>
    <UiDialog
      v-model:open="detailOpen"
      :title="String(selected?.title || selected?.name || selected?.key || 'Просмотр записи')"
      :description="title"
    >
      <UiRecordDetails v-if="selected" :record="selected" />
      <template #footer><UiButton @click="detailOpen = false">Закрыть</UiButton></template>
    </UiDialog>
  </section>
</template>
