<script setup lang="ts">
import { computed, onMounted, onScopeDispose, reactive, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { ChevronRight, Eye, Pencil, Plus, RefreshCw, RotateCcw, Trash2, X } from 'lucide-vue-next'
import { useAuthStore } from '../features/auth/store'
import {
  INCIDENT_PRIORITIES,
  INCIDENT_STATUSES,
  createIncident,
  deleteIncident,
  getIncident,
  listIncidents,
  updateIncident,
  type IncidentPriority,
  type IncidentRecord,
  type IncidentStatus,
} from '../features/incidents/api'
import { ApiError, getApiSessionVersion, subscribeApiSessionReset } from '../shared/api/client'
import UiAlert from '../shared/ui/UiAlert.vue'
import UiBadge from '../shared/ui/UiBadge.vue'
import UiButton from '../shared/ui/UiButton.vue'
import UiDialog from '../shared/ui/UiDialog.vue'
import UiRecordDetails from '../shared/ui/UiRecordDetails.vue'
import UiSelect from '../shared/ui/UiSelect.vue'
import UiTable from '../shared/ui/UiTable.vue'
import UiTextField from '../shared/ui/UiTextField.vue'
import type { TableColumn } from '../shared/ui/table'

const columns: TableColumn[] = [
  { key: 'title', label: 'Инцидент', sortable: true },
  { key: 'priority', label: 'Приоритет', sortable: true, width: '150px' },
  { key: 'status', label: 'Состояние', sortable: true, width: '170px' },
  { key: 'component', label: 'Компонент', width: '180px' },
  { key: '_actions', label: 'Действия', width: '132px' },
]
const auth = useAuthStore()
const route = useRoute()
const router = useRouter()
const items = ref<IncidentRecord[]>([])
const cursor = ref('')
const nextCursor = ref<string | null>(null)
const statusFilter = ref('')
const loading = ref(false)
const loadError = ref<unknown>(null)
const selected = ref<IncidentRecord | null>(null)
const detailError = ref<unknown>(null)
const detailBusy = ref(false)
const createOpen = ref(false)
const editOpen = ref(false)
const deleteOpen = ref(false)
const mutationBusy = ref(false)
const mutationError = ref<unknown>(null)
const form = reactive({
  title: '',
  description: '',
  priority: 'medium' as IncidentPriority,
  component: '',
  sessionId: '',
})
let detailController: AbortController | null = null
let listController: AbortController | null = null
let disposed = false
let selectionEpoch = 0
let mutationEpoch = 0
const canWrite = computed(() => (auth.principal?.permissions || []).includes('incident:write'))
const selectedId = computed(() => (typeof route.query.id === 'string' ? route.query.id : ''))
function statusLabel(value: string) {
  return (
    (
      { open: 'Открыт', in_progress: 'В работе', resolved: 'Решён', closed: 'Закрыт' } as Record<
        string,
        string
      >
    )[value] || value
  )
}
function priorityLabel(value: string) {
  return (
    (
      { low: 'Низкий', medium: 'Средний', high: 'Высокий', critical: 'Критический' } as Record<
        string,
        string
      >
    )[value] || value
  )
}
const statusOptions = [
  { value: '', label: 'Все состояния' },
  ...INCIDENT_STATUSES.map((value) => ({ value, label: statusLabel(value) })),
]
const priorityOptions = INCIDENT_PRIORITIES.map((value) => ({ value, label: priorityLabel(value) }))
const incidentStatusOptions = INCIDENT_STATUSES.map((value) => ({
  value,
  label: statusLabel(value),
}))
function errorText(error: unknown) {
  return error instanceof ApiError ? error.message : 'Сервер недоступен. Повторите попытку.'
}
function fieldError(field: string) {
  return mutationError.value instanceof ApiError
    ? mutationError.value.validationErrors.find((issue) => issue.field === field)?.message || ''
    : ''
}
function requestId(error: unknown) {
  return error instanceof ApiError ? error.requestId : null
}
function clearForm() {
  Object.assign(form, {
    title: '',
    description: '',
    priority: 'medium',
    component: '',
    sessionId: '',
  })
  mutationError.value = null
}
function setForm(record: IncidentRecord) {
  Object.assign(form, {
    title: record.title,
    description: record.description,
    priority: record.priority,
    component: record.component || '',
    sessionId: record.session_id || '',
  })
  mutationError.value = null
}
async function loadPage(next = cursor.value) {
  listController?.abort()
  const controller = new AbortController()
  listController = controller
  const version = getApiSessionVersion()
  loading.value = true
  loadError.value = null
  try {
    const page = await listIncidents(next, statusFilter.value, controller.signal)
    if (disposed || controller !== listController || version !== getApiSessionVersion()) return
    items.value = page.items
    cursor.value = next
    nextCursor.value = page.next_cursor || null
  } catch (error) {
    if (
      !controller.signal.aborted &&
      !disposed &&
      controller === listController &&
      version === getApiSessionVersion()
    )
      loadError.value = error
  } finally {
    if (!disposed && controller === listController && version === getApiSessionVersion())
      loading.value = false
  }
}
async function select(id: string) {
  if (id !== selectedId.value) {
    await router.replace({ query: { ...route.query, id } })
    return
  }
  detailController?.abort()
  const controller = new AbortController()
  detailController = controller
  const epoch = ++selectionEpoch
  const version = getApiSessionVersion()
  selected.value = null
  detailBusy.value = true
  detailError.value = null
  try {
    const record = await getIncident(id, controller.signal)
    if (
      !disposed &&
      controller === detailController &&
      epoch === selectionEpoch &&
      id === selectedId.value &&
      version === getApiSessionVersion()
    )
      selected.value = record
  } catch (error) {
    if (
      !controller.signal.aborted &&
      !disposed &&
      controller === detailController &&
      epoch === selectionEpoch &&
      id === selectedId.value &&
      version === getApiSessionVersion()
    ) {
      detailError.value = error
      if (error instanceof ApiError && error.status === 404) selected.value = null
    }
  } finally {
    if (
      !disposed &&
      controller === detailController &&
      epoch === selectionEpoch &&
      version === getApiSessionVersion()
    )
      detailBusy.value = false
  }
}
function closeSelection() {
  selectionEpoch += 1
  detailController?.abort()
  detailController = null
  selected.value = null
  detailError.value = null
  void router.replace({
    query: Object.fromEntries(Object.entries(route.query).filter(([key]) => key !== 'id')),
  })
}
function openCreate() {
  clearForm()
  createOpen.value = true
}
function openEdit() {
  if (!selected.value) return
  setForm(selected.value)
  editOpen.value = true
}
async function submitCreate() {
  if (!canWrite.value || mutationBusy.value) return
  const token = ++mutationEpoch
  const version = getApiSessionVersion()
  mutationBusy.value = true
  mutationError.value = null
  try {
    const record = await createIncident({
      title: form.title,
      description: form.description,
      priority: form.priority,
      component: form.component || null,
      session_id: form.sessionId || null,
    })
    if (disposed || token !== mutationEpoch || version !== getApiSessionVersion()) return
    createOpen.value = false
    clearForm()
    await loadPage(cursor.value)
    if (disposed || token !== mutationEpoch || version !== getApiSessionVersion()) return
    await select(record.id)
  } catch (error) {
    if (!disposed && token === mutationEpoch && version === getApiSessionVersion())
      mutationError.value = error
  } finally {
    if (!disposed && token === mutationEpoch && version === getApiSessionVersion())
      mutationBusy.value = false
  }
}
async function submitEdit() {
  if (!selected.value || !canWrite.value || mutationBusy.value) return
  const id = selected.value.id
  const token = ++mutationEpoch
  const version = getApiSessionVersion()
  mutationBusy.value = true
  mutationError.value = null
  try {
    const record = await updateIncident(id, {
      title: form.title,
      description: form.description,
      priority: form.priority,
      component: form.component || null,
    })
    if (disposed || token !== mutationEpoch || version !== getApiSessionVersion()) return
    if (selectedId.value === id) selected.value = record
    editOpen.value = false
    await loadPage(cursor.value)
  } catch (error) {
    if (!disposed && token === mutationEpoch && version === getApiSessionVersion())
      mutationError.value = error
  } finally {
    if (!disposed && token === mutationEpoch && version === getApiSessionVersion())
      mutationBusy.value = false
  }
}
async function changeStatus(status: string) {
  if (!selected.value || !canWrite.value || mutationBusy.value) return
  const id = selected.value.id
  const token = ++mutationEpoch
  const version = getApiSessionVersion()
  mutationBusy.value = true
  mutationError.value = null
  try {
    const record = await updateIncident(id, { status: status as IncidentStatus })
    if (disposed || token !== mutationEpoch || version !== getApiSessionVersion()) return
    if (selectedId.value === id) selected.value = record
    await loadPage(cursor.value)
  } catch (error) {
    if (!disposed && token === mutationEpoch && version === getApiSessionVersion())
      mutationError.value = error
  } finally {
    if (!disposed && token === mutationEpoch && version === getApiSessionVersion())
      mutationBusy.value = false
  }
}
async function confirmDelete() {
  if (!selected.value || !canWrite.value || mutationBusy.value) return
  const id = selected.value.id
  const token = ++mutationEpoch
  const version = getApiSessionVersion()
  mutationBusy.value = true
  mutationError.value = null
  try {
    await deleteIncident(id)
    if (disposed || token !== mutationEpoch || version !== getApiSessionVersion()) return
    deleteOpen.value = false
    if (selectedId.value === id) selected.value = null
    await loadPage('')
    if (disposed || token !== mutationEpoch || version !== getApiSessionVersion()) return
    if (selectedId.value === id) closeSelection()
  } catch (error) {
    if (!disposed && token === mutationEpoch && version === getApiSessionVersion())
      mutationError.value = error
  } finally {
    if (!disposed && token === mutationEpoch && version === getApiSessionVersion())
      mutationBusy.value = false
  }
}
watch(statusFilter, () => void loadPage(''))
watch(
  selectedId,
  (id) => {
    if (id) void select(id)
    else {
      detailController?.abort()
      selected.value = null
      detailError.value = null
    }
  },
  { immediate: true },
)
const unsubscribe = subscribeApiSessionReset(() => {
  mutationEpoch += 1
  selectionEpoch += 1
  listController?.abort()
  detailController?.abort()
  items.value = []
  selected.value = null
  cursor.value = ''
  nextCursor.value = null
  loadError.value = null
  detailError.value = null
  mutationError.value = null
  createOpen.value = false
  editOpen.value = false
  deleteOpen.value = false
  mutationBusy.value = false
  loading.value = false
  detailBusy.value = false
  clearForm()
})
onScopeDispose(() => {
  disposed = true
  mutationEpoch += 1
  selectionEpoch += 1
  listController?.abort()
  detailController?.abort()
  unsubscribe()
})
onMounted(() => void loadPage(''))
</script>

<template>
  <section class="resource-workflow" aria-label="Инциденты">
    <header class="page-heading">
      <h1>Инциденты</h1>
      <div class="ui-panel__actions">
        <UiButton icon-only label="Обновить" :busy="loading" @click="loadPage()">
          <template #icon><RefreshCw :size="18" /></template> </UiButton
        ><UiButton v-if="canWrite" variant="primary" @click="openCreate">
          <template #icon><Plus :size="18" /></template>Создать
        </UiButton>
      </div>
    </header>
    <UiAlert v-if="loadError" tone="danger" title="Не удалось загрузить инциденты">
      <p>{{ errorText(loadError) }}</p>
      <p v-if="requestId(loadError)">Запрос: {{ requestId(loadError) }}</p>
    </UiAlert>
    <UiAlert
      v-if="mutationError && !createOpen && !editOpen && !deleteOpen"
      tone="danger"
      title="Не удалось изменить инцидент"
    >
      <p>{{ errorText(mutationError) }}</p>
      <p v-if="requestId(mutationError)">Запрос: {{ requestId(mutationError) }}</p>
    </UiAlert>
    <template v-if="!loadError">
      <div class="resource-filters">
        <UiSelect v-model="statusFilter" label="Состояние" :options="statusOptions" />
      </div>
      <div
        class="resource-workflow__grid"
        :class="{ 'resource-workflow__grid--selected': selectedId }"
      >
        <div>
          <UiTable
            :columns="columns"
            :rows="items"
            caption="Инциденты"
            row-key="id"
            :busy="loading"
            empty-text="Инцидентов на этой странице нет."
          >
            <template #cell-priority="{ row }">
              <UiBadge
                :tone="
                  row.priority === 'critical'
                    ? 'danger'
                    : row.priority === 'high'
                      ? 'warning'
                      : 'neutral'
                "
              >
                {{ priorityLabel(String(row.priority)) }}
              </UiBadge> </template
            ><template #cell-status="{ row }">
              <UiBadge
                :tone="row.status === 'resolved' || row.status === 'closed' ? 'success' : 'info'"
              >
                {{ statusLabel(String(row.status)) }}
              </UiBadge> </template
            ><template #cell-component="{ row }">{{ row.component || '—' }}</template
            ><template #cell-_actions="{ row }">
              <UiButton icon-only :label="`Открыть: ${row.title}`" @click="select(String(row.id))">
                <template #icon><Eye :size="18" /></template>
              </UiButton>
            </template>
          </UiTable>
          <div class="ui-panel__footer">
            <UiButton :disabled="loading || !cursor" @click="loadPage('')">
              <template #icon><RotateCcw :size="18" /></template>Сначала </UiButton
            ><UiButton :disabled="loading || !nextCursor" @click="loadPage(nextCursor || '')">
              Дальше<template #icon><ChevronRight :size="18" /></template>
            </UiButton>
          </div>
        </div>
        <aside v-if="selectedId" class="resource-workflow__detail" aria-label="Карточка инцидента">
          <div class="resource-workflow__detail-head">
            <h2>{{ selected?.title || 'Инцидент' }}</h2>
            <UiButton icon-only label="Закрыть карточку" @click="closeSelection">
              <template #icon><X :size="18" /></template>
            </UiButton>
          </div>
          <p v-if="detailBusy" class="ui-empty">Загрузка…</p>
          <UiAlert v-else-if="detailError" tone="danger">
            <p>{{ errorText(detailError) }}</p>
            <p v-if="requestId(detailError)">Запрос: {{ requestId(detailError) }}</p> </UiAlert
          ><template v-else-if="selected">
            <div class="resource-workflow__detail-actions">
              <UiSelect
                v-if="canWrite"
                :model-value="selected.status"
                label="Состояние"
                :options="incidentStatusOptions"
                :disabled="mutationBusy"
                @update:model-value="changeStatus"
              /><UiButton v-if="canWrite" icon-only label="Изменить" @click="openEdit">
                <template #icon><Pencil :size="18" /></template> </UiButton
              ><UiButton
                v-if="canWrite"
                icon-only
                variant="danger"
                label="Удалить"
                @click="deleteOpen = true"
              >
                <template #icon><Trash2 :size="18" /></template>
              </UiButton>
            </div>
            <UiRecordDetails :record="selected" />
          </template>
        </aside>
      </div>
    </template>
    <UiDialog v-model:open="createOpen" title="Новый инцидент" :busy="mutationBusy">
      <form id="incident-create" class="resource-form" @submit.prevent="submitCreate">
        <UiAlert v-if="mutationError" tone="danger">
          <p>{{ errorText(mutationError) }}</p>
          <p v-if="requestId(mutationError)">Запрос: {{ requestId(mutationError) }}</p> </UiAlert
        ><UiTextField
          v-model="form.title"
          label="Название"
          :error="fieldError('title')"
          required
          maxlength="300"
          :disabled="mutationBusy"
        /><UiTextField
          v-model="form.description"
          multiline
          label="Описание"
          :error="fieldError('description')"
          required
          maxlength="12000"
          :disabled="mutationBusy"
        /><UiSelect
          v-model="form.priority"
          label="Приоритет"
          :options="priorityOptions"
          :disabled="mutationBusy"
        /><UiTextField
          v-model="form.component"
          label="Компонент"
          :error="fieldError('component')"
          maxlength="200"
          :disabled="mutationBusy"
        /><UiTextField
          v-model="form.sessionId"
          label="Сессия"
          :error="fieldError('session_id')"
          maxlength="128"
          :disabled="mutationBusy"
        />
      </form>
      <template #footer>
        <UiButton :disabled="mutationBusy" @click="createOpen = false">Отмена</UiButton
        ><UiButton variant="primary" type="submit" form="incident-create" :busy="mutationBusy">
          Создать
        </UiButton>
      </template>
    </UiDialog>
    <UiDialog v-model:open="editOpen" title="Изменение инцидента" :busy="mutationBusy">
      <form id="incident-edit" class="resource-form" @submit.prevent="submitEdit">
        <UiAlert v-if="mutationError" tone="danger">{{ errorText(mutationError) }}</UiAlert
        ><UiTextField
          v-model="form.title"
          label="Название"
          :error="fieldError('title')"
          required
          maxlength="300"
          :disabled="mutationBusy"
        /><UiTextField
          v-model="form.description"
          multiline
          label="Описание"
          :error="fieldError('description')"
          required
          maxlength="12000"
          :disabled="mutationBusy"
        /><UiSelect
          v-model="form.priority"
          label="Приоритет"
          :options="priorityOptions"
          :disabled="mutationBusy"
        /><UiTextField
          v-model="form.component"
          label="Компонент"
          :error="fieldError('component')"
          maxlength="200"
          :disabled="mutationBusy"
        />
      </form>
      <template #footer>
        <UiButton :disabled="mutationBusy" @click="editOpen = false">Отмена</UiButton
        ><UiButton variant="primary" type="submit" form="incident-edit" :busy="mutationBusy">
          Сохранить
        </UiButton>
      </template>
    </UiDialog>
    <UiDialog
      v-model:open="deleteOpen"
      title="Удалить инцидент"
      description="Действие нельзя отменить."
      :busy="mutationBusy"
    >
      <UiAlert v-if="mutationError" tone="danger">{{ errorText(mutationError) }}</UiAlert
      ><template #footer>
        <UiButton :disabled="mutationBusy" @click="deleteOpen = false">Отмена</UiButton
        ><UiButton variant="danger" :busy="mutationBusy" @click="confirmDelete"> Удалить </UiButton>
      </template>
    </UiDialog>
  </section>
</template>

<style scoped>
.resource-workflow__grid {
  display: grid;
  grid-template-columns: minmax(0, 1fr);
  gap: 16px;
  align-items: start;
}
.resource-workflow__grid--selected {
  grid-template-columns: minmax(0, 1fr) minmax(280px, 380px);
}
.resource-workflow__grid > div {
  min-width: 0;
}
.resource-workflow :deep(.ui-table) {
  min-width: 860px;
}
.resource-workflow__detail {
  border: 1px solid var(--ui-border);
  padding: 16px;
  min-width: 0;
}
.resource-workflow__detail-head,
.resource-workflow__detail-actions {
  display: flex;
  gap: 8px;
  align-items: start;
  justify-content: space-between;
}
.resource-workflow__detail-head h2 {
  font-size: 18px;
  margin: 0;
  overflow-wrap: anywhere;
}
.resource-workflow__detail-actions {
  margin: 16px 0;
  align-items: end;
}
.resource-workflow__detail-actions .ui-field {
  flex: 1;
}
.resource-form {
  display: grid;
  gap: 14px;
}
@media (max-width: 760px) {
  .resource-workflow__grid {
    grid-template-columns: minmax(0, 1fr);
  }
  .resource-workflow__detail {
    min-width: 0;
  }
}
</style>
