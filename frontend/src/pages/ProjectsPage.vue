<script setup lang="ts">
import { computed, onMounted, onScopeDispose, reactive, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { ChevronRight, Eye, Pencil, Plus, RefreshCw, RotateCcw, Trash2, X } from 'lucide-vue-next'
import { useAuthStore } from '../features/auth/store'
import {
  TASK_STATUSES,
  createProject,
  createTask,
  deleteProject,
  deleteTask,
  getProject,
  listProjects,
  metadata,
  projectName,
  updateProject,
  updateTask,
  type MemoryRecord,
  type ProjectDetail,
  type TaskStatus,
} from '../features/projects/api'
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
  { key: '_name', label: 'Проект', sortable: true },
  { key: '_goal', label: 'Цель' },
  { key: '_deadline', label: 'Срок', width: '150px' },
  { key: '_actions', label: 'Действия', width: '110px' },
]
const taskColumns: TableColumn[] = [
  { key: '_title', label: 'Задача' },
  { key: '_status', label: 'Состояние', width: '150px' },
  { key: '_due', label: 'Срок', width: '130px' },
  { key: '_owner', label: 'Ответственный', width: '150px' },
  { key: '_actions', label: 'Действия', width: '100px' },
]
const auth = useAuthStore()
const route = useRoute()
const router = useRouter()
const items = ref<MemoryRecord[]>([])
const cursor = ref('')
const nextCursor = ref<string | null>(null)
const loading = ref(false)
const loadError = ref<unknown>(null)
const selected = ref<ProjectDetail | null>(null)
const detailError = ref<unknown>(null)
const detailBusy = ref(false)
const tasksBusy = ref(false)
const tasksError = ref<unknown>(null)
const createOpen = ref(false)
const editOpen = ref(false)
const taskOpen = ref(false)
const deleteOpen = ref(false)
const deleteTaskId = ref('')
const editingTaskId = ref('')
const deleteTaskOpen = computed({
  get: () => Boolean(deleteTaskId.value),
  set: (open: boolean) => {
    if (!open) deleteTaskId.value = ''
  },
})
const mutationBusy = ref(false)
const mutationError = ref<unknown>(null)
let detailController: AbortController | null = null
let listController: AbortController | null = null
let tasksController: AbortController | null = null
let disposed = false
let selectionEpoch = 0
let mutationEpoch = 0
const projectForm = reactive({ name: '', goal: '', deadline: '' })
const taskForm = reactive({ title: '', status: 'todo' as TaskStatus, dueDate: '', owner: '' })
const canWrite = computed(() => (auth.principal?.permissions || []).includes('memory:write'))
const selectedId = computed(() => (typeof route.query.id === 'string' ? route.query.id : ''))
const taskStatusOptions = TASK_STATUSES.map((value) => ({ value, label: taskStatusLabel(value) }))
const rows = computed(() =>
  items.value.map((project) => ({
    ...project,
    _name: projectName(project),
    _goal: String(metadata(project).goal || '—'),
    _deadline: String(metadata(project).deadline || '—'),
  })),
)
const tasks = computed(() =>
  (selected.value?.tasks.items || []).map((task) => ({
    ...task,
    _title: String(metadata(task).task_title || task.value || '—'),
    _status: String(metadata(task).status || 'todo'),
    _due: String(metadata(task).due_date || '—'),
    _owner: String(metadata(task).owner || '—'),
  })),
)
function taskStatusLabel(value: string) {
  return (
    (
      {
        todo: 'К выполнению',
        in_progress: 'В работе',
        blocked: 'Заблокирована',
        done: 'Готово',
      } as Record<string, string>
    )[value] || value
  )
}
function sourceLabel(value: MemoryRecord['source']) {
  return (
    { user: 'Пользователь', assistant: 'Ассистент', tool: 'Инструмент', system: 'Система' } as const
  )[value]
}
function errorText(error: unknown) {
  return error instanceof ApiError ? error.message : 'Сервер недоступен. Повторите попытку.'
}
function isAbortError(error: unknown) {
  return error instanceof Error && error.name === 'AbortError'
}
function requestId(error: unknown) {
  return error instanceof ApiError ? error.requestId : null
}
function fieldError(field: string) {
  return mutationError.value instanceof ApiError
    ? mutationError.value.validationErrors.find((issue) => issue.field === field)?.message || ''
    : ''
}
async function loadPage(next = cursor.value) {
  if (disposed) return
  listController?.abort()
  const controller = new AbortController()
  listController = controller
  const version = getApiSessionVersion()
  loading.value = true
  loadError.value = null
  try {
    const page = await listProjects(next, controller.signal)
    if (disposed || controller !== listController || version !== getApiSessionVersion()) return
    items.value = page.items
    cursor.value = next
    nextCursor.value = page.next_cursor || null
  } catch (error) {
    if (
      !controller.signal.aborted &&
      !isAbortError(error) &&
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
  if (disposed) return
  if (id !== selectedId.value) {
    await router.replace({ query: { ...route.query, id } })
    return
  }
  detailController?.abort()
  tasksController?.abort()
  tasksController = null
  const controller = new AbortController()
  detailController = controller
  const epoch = ++selectionEpoch
  const version = getApiSessionVersion()
  selected.value = null
  detailBusy.value = true
  detailError.value = null
  tasksBusy.value = false
  tasksError.value = null
  try {
    const record = await getProject(id, '', controller.signal)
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
      !isAbortError(error) &&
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
      id === selectedId.value &&
      version === getApiSessionVersion()
    )
      detailBusy.value = false
  }
}
async function loadMoreTasks() {
  const id = selected.value?.project.id
  const next = selected.value?.tasks.next_cursor
  if (!id || !next || tasksBusy.value || detailBusy.value || id !== selectedId.value || disposed)
    return
  tasksController?.abort()
  const controller = new AbortController()
  tasksController = controller
  const epoch = selectionEpoch
  const version = getApiSessionVersion()
  tasksBusy.value = true
  tasksError.value = null
  const current = () =>
    !disposed &&
    !controller.signal.aborted &&
    controller === tasksController &&
    epoch === selectionEpoch &&
    version === getApiSessionVersion() &&
    id === selectedId.value &&
    id === selected.value?.project.id
  try {
    const page = await getProject(id, next, controller.signal)
    if (!current()) return
    const known = new Set(selected.value!.tasks.items.map((task) => task.id))
    selected.value!.tasks.items.push(...page.tasks.items.filter((task) => !known.has(task.id)))
    selected.value!.tasks.next_cursor = page.tasks.next_cursor ?? null
    selected.value!.status_counts = page.status_counts
  } catch (error) {
    if (current() && !isAbortError(error)) tasksError.value = error
  } finally {
    if (current()) tasksBusy.value = false
  }
}
function clearPrivateState() {
  mutationEpoch += 1
  selectionEpoch += 1
  listController?.abort()
  detailController?.abort()
  tasksController?.abort()
  listController = null
  detailController = null
  tasksController = null
  items.value = []
  cursor.value = ''
  nextCursor.value = null
  selected.value = null
  loading.value = false
  detailBusy.value = false
  tasksBusy.value = false
  loadError.value = null
  detailError.value = null
  tasksError.value = null
  mutationBusy.value = false
  mutationError.value = null
  createOpen.value = false
  editOpen.value = false
  taskOpen.value = false
  deleteOpen.value = false
  deleteTaskId.value = ''
  editingTaskId.value = ''
  Object.assign(projectForm, { name: '', goal: '', deadline: '' })
  Object.assign(taskForm, { title: '', status: 'todo', dueDate: '', owner: '' })
}
function closeSelection() {
  if (disposed) return
  clearSelection()
  void router.replace({
    query: Object.fromEntries(Object.entries(route.query).filter(([key]) => key !== 'id')),
  })
}
function clearSelection() {
  mutationEpoch += 1
  selectionEpoch += 1
  detailController?.abort()
  tasksController?.abort()
  detailController = null
  tasksController = null
  selected.value = null
  detailError.value = null
  tasksError.value = null
  detailBusy.value = false
  tasksBusy.value = false
  mutationBusy.value = false
  mutationError.value = null
  editOpen.value = false
  taskOpen.value = false
  deleteOpen.value = false
  deleteTaskId.value = ''
  editingTaskId.value = ''
  Object.assign(projectForm, { name: '', goal: '', deadline: '' })
  Object.assign(taskForm, { title: '', status: 'todo', dueDate: '', owner: '' })
}
function resetProject() {
  Object.assign(projectForm, { name: '', goal: '', deadline: '' })
  mutationError.value = null
}
function openCreate() {
  resetProject()
  createOpen.value = true
}
function openEdit() {
  if (!selected.value) return
  const fields = metadata(selected.value.project)
  Object.assign(projectForm, {
    name: projectName(selected.value.project),
    goal: String(fields.goal || ''),
    deadline: String(fields.deadline || ''),
  })
  mutationError.value = null
  editOpen.value = true
}
function resetTask() {
  Object.assign(taskForm, { title: '', status: 'todo', dueDate: '', owner: '' })
  mutationError.value = null
}
function openNewTask() {
  resetTask()
  taskOpen.value = true
}
function mutationCurrent(version: number, epoch: number, routeId: string, projectId?: string) {
  return (
    !disposed &&
    version === getApiSessionVersion() &&
    epoch === mutationEpoch &&
    routeId === selectedId.value &&
    (!projectId || projectId === routeId)
  )
}
async function submitProject() {
  if (mutationBusy.value || disposed) return
  const version = getApiSessionVersion()
  const epoch = mutationEpoch
  const routeId = selectedId.value
  mutationBusy.value = true
  mutationError.value = null
  try {
    const project = await createProject({
      project_name: projectForm.name,
      goal: projectForm.goal,
      deadline: projectForm.deadline || null,
    })
    if (!mutationCurrent(version, epoch, routeId)) return
    createOpen.value = false
    resetProject()
    await loadPage(cursor.value)
    if (!mutationCurrent(version, epoch, routeId)) return
    await select(project.id)
  } catch (error) {
    if (mutationCurrent(version, epoch, routeId) && !isAbortError(error))
      mutationError.value = error
  } finally {
    if (mutationCurrent(version, epoch, routeId)) mutationBusy.value = false
  }
}
async function saveProject() {
  if (!selected.value || mutationBusy.value || disposed) return
  const id = selected.value.project.id
  const version = getApiSessionVersion()
  const epoch = mutationEpoch
  const routeId = selectedId.value
  mutationBusy.value = true
  mutationError.value = null
  try {
    await updateProject(id, {
      goal: projectForm.goal,
      deadline: projectForm.deadline || null,
    })
    if (!mutationCurrent(version, epoch, routeId, id)) return
    editOpen.value = false
    await select(id)
    if (!mutationCurrent(version, epoch, routeId, id)) return
    await loadPage(cursor.value)
  } catch (error) {
    if (mutationCurrent(version, epoch, routeId, id) && !isAbortError(error))
      mutationError.value = error
  } finally {
    if (mutationCurrent(version, epoch, routeId, id)) mutationBusy.value = false
  }
}
async function submitTask() {
  if (!selected.value || mutationBusy.value || disposed) return
  const id = selected.value.project.id
  const taskId = editingTaskId.value
  const version = getApiSessionVersion()
  const epoch = mutationEpoch
  const routeId = selectedId.value
  mutationBusy.value = true
  mutationError.value = null
  try {
    if (taskId) {
      await updateTask(id, taskId, {
        status: taskForm.status,
        due_date: taskForm.dueDate || null,
        owner: taskForm.owner || null,
      })
    } else
      await createTask(id, {
        task_title: taskForm.title,
        status: taskForm.status,
        due_date: taskForm.dueDate || null,
        owner: taskForm.owner || null,
      })
    if (!mutationCurrent(version, epoch, routeId, id) || taskId !== editingTaskId.value) return
    taskOpen.value = false
    editingTaskId.value = ''
    resetTask()
    await select(id)
  } catch (error) {
    if (
      mutationCurrent(version, epoch, routeId, id) &&
      taskId === editingTaskId.value &&
      !isAbortError(error)
    )
      mutationError.value = error
  } finally {
    if (mutationCurrent(version, epoch, routeId, id)) mutationBusy.value = false
  }
}
function openTaskEdit(task: Record<string, unknown>) {
  const fields = metadata(task as MemoryRecord)
  Object.assign(taskForm, {
    title: String(fields.task_title || task.value || ''),
    status: String(fields.status || 'todo') as TaskStatus,
    dueDate: String(fields.due_date || ''),
    owner: String(fields.owner || ''),
  })
  editingTaskId.value = String(task.id)
  taskOpen.value = true
}
async function setTaskStatus(task: Record<string, unknown>, status: string) {
  if (!selected.value || mutationBusy.value || disposed) return
  const id = selected.value.project.id
  const taskId = String(task.id)
  const version = getApiSessionVersion()
  const epoch = mutationEpoch
  const routeId = selectedId.value
  mutationBusy.value = true
  mutationError.value = null
  try {
    await updateTask(id, taskId, { status: status as TaskStatus })
    if (!mutationCurrent(version, epoch, routeId, id)) return
    await select(id)
  } catch (error) {
    if (mutationCurrent(version, epoch, routeId, id) && !isAbortError(error))
      mutationError.value = error
  } finally {
    if (mutationCurrent(version, epoch, routeId, id)) mutationBusy.value = false
  }
}
async function confirmDelete() {
  if (!selected.value || mutationBusy.value || disposed) return
  const id = selected.value.project.id
  const version = getApiSessionVersion()
  const epoch = mutationEpoch
  const routeId = selectedId.value
  mutationBusy.value = true
  mutationError.value = null
  try {
    await deleteProject(id)
    if (!mutationCurrent(version, epoch, routeId, id)) return
    closeSelection()
    await loadPage('')
  } catch (error) {
    if (mutationCurrent(version, epoch, routeId, id) && !isAbortError(error))
      mutationError.value = error
  } finally {
    if (mutationCurrent(version, epoch, routeId, id)) mutationBusy.value = false
  }
}
async function confirmDeleteTask() {
  if (!selected.value || !deleteTaskId.value || mutationBusy.value || disposed) return
  const id = selected.value.project.id
  const taskId = deleteTaskId.value
  const version = getApiSessionVersion()
  const epoch = mutationEpoch
  const routeId = selectedId.value
  mutationBusy.value = true
  mutationError.value = null
  try {
    await deleteTask(id, taskId)
    if (!mutationCurrent(version, epoch, routeId, id) || taskId !== deleteTaskId.value) return
    deleteTaskId.value = ''
    await select(id)
  } catch (error) {
    if (
      mutationCurrent(version, epoch, routeId, id) &&
      taskId === deleteTaskId.value &&
      !isAbortError(error)
    )
      mutationError.value = error
  } finally {
    if (mutationCurrent(version, epoch, routeId, id)) mutationBusy.value = false
  }
}
watch(
  selectedId,
  (id) => {
    clearSelection()
    if (id) void select(id)
  },
  { immediate: true },
)
const unsubscribe = subscribeApiSessionReset(clearPrivateState)
onScopeDispose(() => {
  disposed = true
  clearPrivateState()
  unsubscribe()
})
onMounted(() => void loadPage(''))
</script>

<template>
  <section class="resource-workflow" aria-label="Проекты">
    <header class="page-heading">
      <h1>Проекты</h1>
      <div class="ui-panel__actions">
        <UiButton icon-only label="Обновить" :busy="loading" @click="loadPage()">
          <template #icon><RefreshCw :size="18" /></template>
        </UiButton>
        <UiButton v-if="canWrite" variant="primary" @click="openCreate">
          <template #icon><Plus :size="18" /></template>
          Создать
        </UiButton>
      </div>
    </header>
    <UiAlert v-if="loadError" tone="danger" title="Не удалось загрузить проекты">
      <p>{{ errorText(loadError) }}</p>
      <p v-if="requestId(loadError)">Запрос: {{ requestId(loadError) }}</p>
    </UiAlert>
    <UiAlert
      v-if="mutationError && !createOpen && !editOpen && !taskOpen && !deleteOpen && !deleteTaskId"
      tone="danger"
    >
      <p>{{ errorText(mutationError) }}</p>
      <p v-if="requestId(mutationError)">Запрос: {{ requestId(mutationError) }}</p>
    </UiAlert>
    <div
      v-if="!loadError"
      class="resource-workflow__grid"
      :class="{ 'resource-workflow__grid--detail': selectedId }"
    >
      <div class="resource-workflow__list">
        <UiTable
          :columns="columns"
          :rows="rows"
          caption="Проекты"
          row-key="id"
          :busy="loading"
          empty-text="Проектов на этой странице нет."
        >
          <template #cell-_actions="{ row }">
            <UiButton icon-only :label="`Открыть: ${row._name}`" @click="select(String(row.id))">
              <template #icon><Eye :size="18" /></template>
            </UiButton>
          </template>
        </UiTable>
        <div class="ui-panel__footer">
          <UiButton :disabled="loading || !cursor" @click="loadPage('')">
            <template #icon><RotateCcw :size="18" /></template>
            Сначала
          </UiButton>
          <UiButton :disabled="loading || !nextCursor" @click="loadPage(nextCursor || '')">
            Дальше
            <template #icon><ChevronRight :size="18" /></template>
          </UiButton>
        </div>
      </div>
      <aside v-if="selectedId" class="resource-workflow__detail">
        <div class="resource-workflow__detail-head">
          <h2>
            {{ selected?.project.id === selectedId ? projectName(selected.project) : 'Проект' }}
          </h2>
          <UiButton icon-only label="Закрыть карточку" @click="closeSelection">
            <template #icon><X :size="18" /></template>
          </UiButton>
        </div>
        <p v-if="detailBusy" class="ui-empty">Загрузка…</p>
        <UiAlert v-else-if="detailError" tone="danger">
          <p>{{ errorText(detailError) }}</p>
          <p v-if="requestId(detailError)">Запрос: {{ requestId(detailError) }}</p>
        </UiAlert>
        <template v-else-if="selected && selected.project.id === selectedId">
          <div class="resource-workflow__detail-actions">
            <UiButton v-if="canWrite" icon-only label="Изменить проект" @click="openEdit">
              <template #icon><Pencil :size="18" /></template>
            </UiButton>
            <UiButton
              v-if="canWrite"
              icon-only
              variant="danger"
              label="Удалить проект"
              @click="deleteOpen = true"
            >
              <template #icon><Trash2 :size="18" /></template>
            </UiButton>
          </div>
          <UiRecordDetails
            :record="{
              goal: metadata(selected.project).goal,
              Срок: metadata(selected.project).deadline,
              source: `${sourceLabel(selected.project.source)} (${selected.project.source})`,
            }"
          />
          <div class="project-tasks">
            <div class="project-tasks__head">
              <h3>Задачи</h3>
              <UiButton v-if="canWrite" icon-only label="Добавить задачу" @click="openNewTask">
                <template #icon><Plus :size="18" /></template>
              </UiButton>
            </div>
            <div class="project-tasks__counts" aria-label="Задачи по состоянию">
              <UiBadge v-for="status in TASK_STATUSES" :key="status">
                {{ taskStatusLabel(status) }}: {{ selected.status_counts[status] || 0 }}
              </UiBadge>
            </div>
            <UiTable
              :columns="taskColumns"
              :rows="tasks"
              caption="Задачи проекта"
              row-key="id"
              empty-text="Задач пока нет."
            >
              <template #cell-_status="{ row }">
                <UiSelect
                  v-if="canWrite"
                  :model-value="String(row._status)"
                  label="Состояние"
                  :aria-label="`Состояние: ${row._title}`"
                  :options="taskStatusOptions"
                  :disabled="mutationBusy"
                  @update:model-value="setTaskStatus(row, $event)"
                />
                <UiBadge v-else>{{ taskStatusLabel(String(row._status)) }}</UiBadge>
              </template>
              <template #cell-_actions="{ row }">
                <UiButton
                  v-if="canWrite"
                  icon-only
                  :label="`Изменить: ${row._title}`"
                  @click="openTaskEdit(row)"
                >
                  <template #icon><Pencil :size="18" /></template>
                </UiButton>
                <UiButton
                  v-if="canWrite"
                  icon-only
                  variant="danger"
                  :label="`Удалить: ${row._title}`"
                  @click="deleteTaskId = String(row.id)"
                >
                  <template #icon><Trash2 :size="18" /></template>
                </UiButton>
              </template>
            </UiTable>
            <UiAlert v-if="tasksError" tone="danger">
              <p>{{ errorText(tasksError) }}</p>
              <p v-if="requestId(tasksError)">Запрос: {{ requestId(tasksError) }}</p>
            </UiAlert>
            <div v-if="selected.tasks.next_cursor" class="project-tasks__footer">
              <UiButton :busy="tasksBusy" @click="loadMoreTasks">Показать ещё задачи</UiButton>
            </div>
          </div>
          <details class="project-diagnostics">
            <summary>Происхождение и технические данные</summary>
            <UiRecordDetails :record="selected.project" />
          </details>
        </template>
      </aside>
    </div>
    <UiDialog v-model:open="createOpen" title="Новый проект" :busy="mutationBusy">
      <form id="project-create" class="resource-form" @submit.prevent="submitProject">
        <UiAlert v-if="mutationError" tone="danger">
          <p>{{ errorText(mutationError) }}</p>
          <p v-if="requestId(mutationError)">Запрос: {{ requestId(mutationError) }}</p>
        </UiAlert>
        <UiTextField
          v-model="projectForm.name"
          label="Название"
          :error="fieldError('project_name')"
          required
          maxlength="300"
          :disabled="mutationBusy"
        />
        <UiTextField
          v-model="projectForm.goal"
          label="Цель"
          :error="fieldError('goal')"
          multiline
          required
          maxlength="12000"
          :disabled="mutationBusy"
        />
        <UiTextField
          v-model="projectForm.deadline"
          label="Срок"
          :error="fieldError('deadline')"
          maxlength="200"
          :disabled="mutationBusy"
        />
      </form>
      <template #footer>
        <UiButton :disabled="mutationBusy" @click="createOpen = false">Отмена</UiButton>
        <UiButton variant="primary" type="submit" form="project-create" :busy="mutationBusy">
          Создать
        </UiButton>
      </template>
    </UiDialog>
    <UiDialog v-model:open="editOpen" title="Изменение проекта" :busy="mutationBusy">
      <form id="project-edit" class="resource-form" @submit.prevent="saveProject">
        <UiAlert v-if="mutationError" tone="danger">
          <p>{{ errorText(mutationError) }}</p>
          <p v-if="requestId(mutationError)">Запрос: {{ requestId(mutationError) }}</p>
        </UiAlert>
        <UiTextField v-model="projectForm.name" label="Название" disabled />
        <UiTextField
          v-model="projectForm.goal"
          label="Цель"
          :error="fieldError('goal')"
          multiline
          required
          maxlength="12000"
          :disabled="mutationBusy"
        />
        <UiTextField
          v-model="projectForm.deadline"
          label="Срок"
          :error="fieldError('deadline')"
          maxlength="200"
          :disabled="mutationBusy"
        />
      </form>
      <template #footer>
        <UiButton :disabled="mutationBusy" @click="editOpen = false">Отмена</UiButton>
        <UiButton variant="primary" type="submit" form="project-edit" :busy="mutationBusy">
          Сохранить
        </UiButton>
      </template>
    </UiDialog>
    <UiDialog
      v-model:open="taskOpen"
      :title="editingTaskId ? 'Изменение задачи' : 'Новая задача'"
      :busy="mutationBusy"
    >
      <form id="task-create" class="resource-form" @submit.prevent="submitTask">
        <UiAlert v-if="mutationError" tone="danger">
          <p>{{ errorText(mutationError) }}</p>
          <p v-if="requestId(mutationError)">Запрос: {{ requestId(mutationError) }}</p>
        </UiAlert>
        <UiTextField
          v-model="taskForm.title"
          label="Название"
          :error="fieldError('task_title')"
          required
          maxlength="300"
          :disabled="mutationBusy || Boolean(editingTaskId)"
        />
        <UiSelect
          v-model="taskForm.status"
          label="Состояние"
          :options="taskStatusOptions"
          :disabled="mutationBusy"
        />
        <UiTextField
          v-model="taskForm.dueDate"
          label="Срок"
          maxlength="200"
          :disabled="mutationBusy"
        />
        <UiTextField
          v-model="taskForm.owner"
          label="Ответственный"
          maxlength="200"
          :disabled="mutationBusy"
        />
      </form>
      <template #footer>
        <UiButton :disabled="mutationBusy" @click="taskOpen = false">Отмена</UiButton>
        <UiButton variant="primary" type="submit" form="task-create" :busy="mutationBusy">
          {{ editingTaskId ? 'Сохранить' : 'Создать' }}
        </UiButton>
      </template>
    </UiDialog>
    <UiDialog
      v-model:open="deleteOpen"
      title="Удалить проект"
      description="Проект и все его задачи будут удалены."
      :busy="mutationBusy"
    >
      <UiAlert v-if="mutationError" tone="danger">
        <p>{{ errorText(mutationError) }}</p>
        <p v-if="requestId(mutationError)">Запрос: {{ requestId(mutationError) }}</p>
      </UiAlert>
      <template #footer>
        <UiButton :disabled="mutationBusy" @click="deleteOpen = false">Отмена</UiButton>
        <UiButton variant="danger" :busy="mutationBusy" @click="confirmDelete">Удалить</UiButton>
      </template>
    </UiDialog>
    <UiDialog v-model:open="deleteTaskOpen" title="Удалить задачу" :busy="mutationBusy">
      <UiAlert v-if="mutationError" tone="danger">
        <p>{{ errorText(mutationError) }}</p>
        <p v-if="requestId(mutationError)">Запрос: {{ requestId(mutationError) }}</p>
      </UiAlert>
      <template #footer>
        <UiButton :disabled="mutationBusy" @click="deleteTaskId = ''">Отмена</UiButton>
        <UiButton variant="danger" :busy="mutationBusy" @click="confirmDeleteTask">
          Удалить
        </UiButton>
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
  min-width: 0;
}
.resource-workflow__grid--detail {
  grid-template-columns: minmax(0, 1fr) minmax(0, 430px);
}
.resource-workflow__list {
  min-width: 0;
}
.resource-workflow__list :deep(.ui-table) {
  min-width: 760px;
}
.project-tasks :deep(.ui-table) {
  min-width: 940px;
}
.resource-workflow__detail {
  border: 1px solid var(--ui-border);
  padding: 16px;
  min-width: 0;
}
.resource-workflow__detail-head,
.resource-workflow__detail-actions,
.project-tasks__head {
  display: flex;
  gap: 8px;
  align-items: start;
  justify-content: space-between;
}
.resource-workflow__detail-head h2 {
  margin: 0;
  font-size: 18px;
  overflow-wrap: anywhere;
}
.resource-workflow__detail-actions {
  margin: 16px 0;
  justify-content: flex-end;
}
.resource-form {
  display: grid;
  gap: 14px;
}
.project-tasks {
  margin-top: 22px;
}
.project-diagnostics {
  margin-top: 22px;
  padding-top: 16px;
  border-top: 1px solid var(--ui-border);
}
.project-diagnostics summary {
  cursor: pointer;
  margin-bottom: 16px;
}
.project-tasks h3 {
  font-size: 16px;
  margin: 0;
}
.project-tasks__counts {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
  margin: 12px 0;
}
.project-tasks__footer {
  display: flex;
  justify-content: flex-end;
  margin-top: 12px;
}
@media (max-width: 1100px) {
  .resource-workflow__grid--detail {
    grid-template-columns: minmax(0, 1fr);
  }
}
</style>
