<script setup lang="ts">
import { computed, onMounted, onScopeDispose, reactive, ref, useId } from 'vue'
import { useRoute } from 'vue-router'
import { ChevronRight, Pencil, Plus, RefreshCw, Trash2, X } from 'lucide-vue-next'
import { useAuthStore } from '../features/auth/store'
import { useMemory } from '../features/memory/useMemory'
import * as requests from '../features/memory/api'
import type { MemoryRecord, MemoryScope, MemoryType } from '../features/memory/api'
import {
  date,
  expired,
  expiresAt,
  managedEntity,
  parseTags,
  scopeOptions,
  sourceLabels,
  ttlLabel,
  typeLabel,
  typeOptions,
} from '../features/memory/presentation'
import { ApiError, getApiSessionVersion, subscribeApiSessionReset } from '../shared/api/client'
import { useNotifications } from '../shared/lib/notifications'
import UiAlert from '../shared/ui/UiAlert.vue'
import UiBadge from '../shared/ui/UiBadge.vue'
import UiButton from '../shared/ui/UiButton.vue'
import UiCheckbox from '../shared/ui/UiCheckbox.vue'
import UiDialog from '../shared/ui/UiDialog.vue'
import UiRecordDetails from '../shared/ui/UiRecordDetails.vue'
import UiRichText from '../shared/ui/UiRichText.vue'
import UiSelect from '../shared/ui/UiSelect.vue'
import UiTable from '../shared/ui/UiTable.vue'
import UiTextField from '../shared/ui/UiTextField.vue'
import type { TableColumn } from '../shared/ui/table'

const auth = useAuthStore()
const memory = useMemory()
const notices = useNotifications()
const route = useRoute()
const tab = ref<'records' | 'context'>('records')
const filters = reactive({
  scope: 'all' as MemoryScope,
  sessionId: '',
  type: '' as MemoryType | '',
})
const contextSession = ref(typeof route.query.session === 'string' ? route.query.session : '')
const suggestionId = useId()
const suggestions = ref<string[]>([])
const sessionCursor = ref<string | null>(null)
const sessionsBusy = ref(false)
const clock = ref(Date.now())
const canWrite = computed(() => auth.principal?.permissions?.includes('memory:write') ?? false)
const canReadContext = computed(
  () => auth.principal?.permissions?.includes('session:read') ?? false,
)
const editorOpen = ref(false)
const editing = ref<MemoryRecord | null>(null)
const deleting = ref<MemoryRecord | null>(null)
const mutationBusy = ref(false)
const formError = ref<ApiError | null>(null)
const localError = ref('')
const form = reactive({
  key: '',
  value: '',
  type: 'fact' as MemoryType,
  scope: 'global',
  sessionId: '',
  tags: '',
  importance: '3',
  unlimited: true,
  ttl: '86400',
})
let sessionsController: AbortController | null = null
let disposed = false
const timer = setInterval(() => {
  clock.value = Date.now()
}, 30_000)
const columns: TableColumn[] = [
  { key: 'key', label: 'Ключ', width: '220px' },
  { key: 'memory_type', label: 'Тип', width: '130px' },
  { key: 'session_id', label: 'Область', width: '180px' },
  { key: 'source', label: 'Происхождение', width: '140px' },
  { key: 'ttl_seconds', label: 'Осталось', width: '110px' },
  { key: '_actions', label: 'Действия', width: '70px' },
]
const selectableTypes = computed(() => typeOptions.filter((item) => item.value !== 'summary'))
const maxValueChars = computed(() =>
  editing.value?.memory_type === 'summary'
    ? (auth.config?.limits.max_summary_chars ?? 4000)
    : 12000,
)
const selectedMetadata = computed<Record<string, unknown>>(() => {
  const record = memory.selected.value
  if (!record) return {}
  const expiry = expiresAt(record)
  return {
    id: record.id,
    source: sourceLabels[record.source],
    session_id: record.session_id,
    created_at: date(record.created_at),
    updated_at: date(record.updated_at),
    'Последнее чтение': date(record.last_accessed_at),
    'Число чтений': record.access_count,
    Важность: record.importance,
    'TTL, с': record.ttl_seconds,
    Истекает: expiry !== null ? date(new Date(expiry).toISOString()) : 'Без срока',
    metadata: record.metadata,
  }
})

function asMemory(row: Record<string, unknown>) {
  return row as MemoryRecord
}
function fieldError(field: string) {
  return (
    formError.value?.validationErrors.find(
      (issue) => issue.field === field || issue.field.startsWith(field + '.'),
    )?.message || ''
  )
}
function normalizeError(error: unknown) {
  return error instanceof ApiError ? error : new ApiError(0, null, null, { kind: 'network' })
}
function validSession(value: string) {
  return value.length > 0 && value.length <= 128 && /^[\p{L}\p{N}_.@+-]+$/u.test(value)
}
function applyFilters() {
  localError.value = ''
  if (filters.scope === 'session' && !validSession(filters.sessionId.trim())) {
    localError.value = 'Укажите корректный идентификатор сессии.'
    return
  }
  memory.close()
  void memory.load({ ...filters, sessionId: filters.sessionId.trim() })
}
function selectTab(value: 'records' | 'context') {
  tab.value = value
  localError.value = ''
}
function switchTab(event: KeyboardEvent) {
  if (!canReadContext.value || !['ArrowLeft', 'ArrowRight', 'Home', 'End'].includes(event.key))
    return
  event.preventDefault()
  selectTab(
    event.key === 'Home'
      ? 'records'
      : event.key === 'End'
        ? 'context'
        : tab.value === 'records'
          ? 'context'
          : 'records',
  )
  document.getElementById(`memory-tab-${tab.value}`)?.focus()
}
async function loadSuggestions(more = false) {
  if (!canReadContext.value || !auth.principal) return
  sessionsController?.abort()
  const controller = new AbortController()
  sessionsController = controller
  const version = getApiSessionVersion()
  sessionsBusy.value = true
  try {
    const page = await requests.listSessions(
      auth.principal.subject,
      more ? sessionCursor.value : null,
      controller.signal,
    )
    if (disposed || controller.signal.aborted || version !== getApiSessionVersion()) return
    const ids = (page.items ?? []).map((item) => item.session_id)
    suggestions.value = [...new Set([...(more ? suggestions.value : []), ...ids])]
    sessionCursor.value = page.next_cursor ?? null
  } catch (error) {
    if (!disposed && !controller.signal.aborted && version === getApiSessionVersion())
      memory.contextError.value = normalizeError(error)
  } finally {
    if (sessionsController === controller) sessionsBusy.value = false
  }
}
function showContext() {
  localError.value = ''
  const id = contextSession.value.trim()
  if (!validSession(id)) {
    localError.value = 'Укажите корректный идентификатор сессии.'
    return
  }
  void memory.loadContext(id)
}
function openEditor(record: MemoryRecord | null = null) {
  if (!canWrite.value || (record && (managedEntity(record) || expired(record)))) return
  editing.value = record
  form.key = record?.key || ''
  form.value = record?.value || ''
  form.type = record?.memory_type || 'fact'
  form.scope = record?.session_id ? 'session' : 'global'
  form.sessionId = record?.session_id || contextSession.value
  form.tags = record?.tags?.join(', ') || ''
  form.importance = String(record?.importance ?? 3)
  form.unlimited = record?.ttl_seconds == null
  form.ttl = String(record?.ttl_seconds ?? 86400)
  formError.value = null
  localError.value = ''
  editorOpen.value = true
}
async function submit() {
  if (!canWrite.value || mutationBusy.value) return
  const tags = parseTags(form.tags),
    importance = Number(form.importance),
    ttl = form.unlimited ? null : Number(form.ttl)
  localError.value = ''
  formError.value = null
  if (!form.value.trim() || form.value.length > maxValueChars.value) {
    localError.value = 'Проверьте длину текста записи.'
    return
  }
  if (tags.length > 30 || tags.some((tag) => tag.length > 100)) {
    localError.value = 'Допустимо не более 30 тегов по 100 символов.'
    return
  }
  if (
    !Number.isInteger(importance) ||
    importance < 1 ||
    importance > 5 ||
    (ttl !== null && (!Number.isInteger(ttl) || ttl < 1 || ttl > 31536000))
  ) {
    localError.value = 'Проверьте важность и срок хранения.'
    return
  }
  if (!editing.value && /^(project:|task:|session_summary:)/i.test(form.key.trim())) {
    localError.value = 'Этот ключ зарезервирован для структурированной памяти.'
    return
  }
  if (!editing.value && form.scope === 'session' && !validSession(form.sessionId.trim())) {
    localError.value = 'Укажите корректный идентификатор сессии.'
    return
  }
  const version = getApiSessionVersion()
  mutationBusy.value = true
  try {
    const record = editing.value
      ? await requests.updateMemory(editing.value.id, {
          value: form.value,
          importance,
          tags,
          ttl_seconds: ttl,
        })
      : await requests.createMemory({
          key: form.key.trim(),
          value: form.value,
          memory_type: form.type,
          session_id: form.scope === 'session' ? form.sessionId.trim() : null,
          importance,
          tags,
          ttl_seconds: ttl,
        })
    if (disposed || version !== getApiSessionVersion()) return
    editorOpen.value = false
    form.value = ''
    notices.notify('Запись памяти сохранена.', 'success')
    await memory.load()
    if (disposed || version !== getApiSessionVersion()) return
    await memory.open(record.id)
    if (disposed || version !== getApiSessionVersion()) return
    if (memory.context.value?.summary?.id === record.id)
      await memory.loadContext(memory.context.value.session_id)
  } catch (error) {
    if (!disposed && version === getApiSessionVersion()) formError.value = normalizeError(error)
  } finally {
    if (version === getApiSessionVersion()) mutationBusy.value = false
  }
}
async function remove() {
  const record = deleting.value
  if (!record || !canWrite.value || mutationBusy.value) return
  const version = getApiSessionVersion()
  mutationBusy.value = true
  formError.value = null
  try {
    await requests.deleteMemory(record.id)
    if (disposed || version !== getApiSessionVersion()) return
    deleting.value = null
    if (memory.selected.value?.id === record.id) memory.close()
    notices.notify('Запись памяти удалена.', 'success')
    await memory.load()
    if (disposed || version !== getApiSessionVersion()) return
    if (memory.context.value?.summary?.id === record.id)
      await memory.loadContext(memory.context.value.session_id)
  } catch (error) {
    if (!disposed && version === getApiSessionVersion()) formError.value = normalizeError(error)
  } finally {
    if (version === getApiSessionVersion()) mutationBusy.value = false
  }
}
function askDelete(record: MemoryRecord) {
  formError.value = null
  localError.value = ''
  deleting.value = record
}
function clearForms() {
  editorOpen.value = false
  editing.value = null
  deleting.value = null
  form.key = ''
  form.value = ''
  form.tags = ''
  form.sessionId = ''
  suggestions.value = []
  sessionCursor.value = null
  contextSession.value = ''
  filters.scope = 'all'
  filters.sessionId = ''
  filters.type = ''
  tab.value = 'records'
  sessionsBusy.value = false
  formError.value = null
  localError.value = ''
  mutationBusy.value = false
  sessionsController?.abort()
}
const unsubscribe = subscribeApiSessionReset(clearForms)
onScopeDispose(() => {
  disposed = true
  clearInterval(timer)
  clearForms()
  unsubscribe()
})
onMounted(() => {
  void memory.load()
  void loadSuggestions()
  if (contextSession.value) {
    tab.value = 'context'
    showContext()
  }
})
</script>

<template>
  <div class="memory-page">
    <header class="memory-heading">
      <h1>Память</h1>
      <UiButton v-if="canWrite" variant="primary" @click="openEditor()"
        ><template #icon><Plus :size="18" /></template>Новая запись</UiButton
      >
    </header>
    <div class="memory-tabs" role="tablist" aria-label="Виды памяти" @keydown="switchTab">
      <button
        id="memory-tab-records"
        role="tab"
        :aria-selected="tab === 'records'"
        aria-controls="memory-records"
        :tabindex="tab === 'records' ? 0 : -1"
        @click="selectTab('records')"
      >
        Долговременная память
      </button>
      <button
        v-if="canReadContext"
        id="memory-tab-context"
        role="tab"
        :aria-selected="tab === 'context'"
        aria-controls="memory-context"
        :tabindex="tab === 'context' ? 0 : -1"
        @click="selectTab('context')"
      >
        Контекст сессии
      </button>
    </div>
    <datalist :id="suggestionId">
      <option v-for="id in suggestions" :key="id" :value="id" />
    </datalist>
    <UiAlert v-if="localError && !editorOpen" tone="danger" title="Проверьте данные">{{
      localError
    }}</UiAlert>
    <section
      v-show="tab === 'records'"
      id="memory-records"
      role="tabpanel"
      aria-labelledby="memory-tab-records"
    >
      <form class="memory-filters" @submit.prevent="applyFilters">
        <UiSelect v-model="filters.scope" label="Область" :options="scopeOptions" />
        <UiTextField
          v-if="filters.scope === 'session'"
          v-model="filters.sessionId"
          label="Идентификатор сессии"
          :list="suggestionId"
          maxlength="128"
          required
        />
        <UiSelect
          v-model="filters.type"
          label="Тип"
          :options="[{ value: '', label: 'Все типы' }, ...typeOptions]"
        />
        <UiButton type="submit" :busy="memory.loading.value"
          ><template #icon><RefreshCw :size="17" /></template>Применить</UiButton
        >
      </form>
      <UiAlert v-if="memory.error.value" tone="danger" title="Запрос не выполнен"
        >{{ memory.error.value.message }}
        <p v-if="memory.error.value.requestId">
          Запрос <code>{{ memory.error.value.requestId }}</code>
        </p></UiAlert
      >
      <div
        :class="[
          'memory-workspace',
          { 'memory-workspace--detail': memory.selected.value || memory.loadingDetail.value },
        ]"
      >
        <div class="memory-list">
          <UiTable
            :columns="columns"
            :rows="memory.records.value"
            caption="Долговременные записи"
            :busy="memory.loading.value"
          >
            <template #cell-key="{ row }"
              ><button
                class="memory-key"
                :aria-label="`Открыть запись: ${row.key}`"
                @click="memory.open(String(row.id))"
              >
                {{ row.key }}
              </button></template
            >
            <template #cell-memory_type="{ row }">{{
              typeLabel(asMemory(row).memory_type)
            }}</template>
            <template #cell-session_id="{ row }"
              ><span class="memory-scope">{{ row.session_id || 'Глобальная' }}</span></template
            >
            <template #cell-source="{ row }">{{ sourceLabels[asMemory(row).source] }}</template>
            <template #cell-ttl_seconds="{ row }"
              ><UiBadge :tone="expired(asMemory(row), clock) ? 'danger' : 'neutral'">{{
                ttlLabel(asMemory(row), clock)
              }}</UiBadge></template
            >
            <template #cell-_actions="{ row }"
              ><UiButton
                icon-only
                variant="quiet"
                label="Открыть запись"
                @click="memory.open(String(row.id))"
                ><template #icon><ChevronRight :size="17" /></template></UiButton
            ></template>
          </UiTable>
          <UiButton
            v-if="memory.nextCursor.value"
            :busy="memory.loading.value"
            @click="memory.load(undefined, true)"
            >Показать ещё</UiButton
          >
        </div>
        <section
          v-if="memory.selected.value || memory.loadingDetail.value"
          class="memory-detail"
          aria-label="Карточка памяти"
        >
          <header class="memory-detail-heading">
            <h2>{{ memory.selected.value?.key || 'Загрузка…' }}</h2>
            <UiButton icon-only variant="quiet" label="Закрыть карточку" @click="memory.close()"
              ><template #icon><X :size="18" /></template
            ></UiButton>
          </header>
          <template v-if="memory.selected.value">
            <UiRichText :text="memory.selected.value.value" format="plain" />
            <div class="memory-tags">
              <UiBadge v-for="tag in memory.selected.value.tags" :key="tag">{{ tag }}</UiBadge>
            </div>
            <div v-if="canWrite && !managedEntity(memory.selected.value)" class="memory-actions">
              <UiButton
                :disabled="expired(memory.selected.value, clock)"
                @click="openEditor(memory.selected.value)"
                ><template #icon><Pencil :size="16" /></template>Изменить</UiButton
              ><UiButton
                variant="danger"
                :disabled="expired(memory.selected.value, clock)"
                @click="askDelete(memory.selected.value)"
                ><template #icon><Trash2 :size="16" /></template>Удалить</UiButton
              >
            </div>
            <RouterLink v-if="managedEntity(memory.selected.value)" to="/projects"
              >Открыть проекты и задачи</RouterLink
            >
            <UiRecordDetails :record="selectedMetadata" />
          </template>
        </section>
      </div>
    </section>
    <section
      v-if="canReadContext"
      v-show="tab === 'context'"
      id="memory-context"
      role="tabpanel"
      aria-labelledby="memory-tab-context"
    >
      <form class="memory-context-filter" @submit.prevent="showContext">
        <UiTextField
          v-model="contextSession"
          label="Сессия"
          :list="suggestionId"
          maxlength="128"
          placeholder="incident-42"
          required
        /><UiButton type="submit" :busy="memory.loadingContext.value"
          ><template #icon><RefreshCw :size="17" /></template>Показать контекст</UiButton
        ><UiButton v-if="sessionCursor" :busy="sessionsBusy" @click="loadSuggestions(true)"
          >Ещё сессии</UiButton
        >
      </form>
      <UiAlert v-if="memory.contextError.value" tone="danger" title="Контекст недоступен"
        >{{ memory.contextError.value.message }}
        <p v-if="memory.contextError.value.requestId">
          Запрос <code>{{ memory.contextError.value.requestId }}</code>
        </p></UiAlert
      >
      <p v-if="memory.loadingContext.value" role="status">Загрузка контекста…</p>
      <div v-else-if="memory.context.value" class="memory-context-layout">
        <section aria-label="Краткосрочная история">
          <header class="memory-detail-heading">
            <h2>Краткосрочная история</h2>
            <UiBadge
              >{{ memory.context.value.messages.length }} /
              {{ memory.context.value.max_history_messages }}</UiBadge
            >
          </header>
          <p class="memory-muted">{{ date(memory.context.value.updated_at) }}</p>
          <div class="memory-buffer" tabindex="0">
            <p v-if="!memory.context.value.messages.length" class="memory-empty">
              Сообщений в буфере пока нет.
            </p>
            <article
              v-for="(message, index) in memory.context.value.messages"
              :key="index"
              class="memory-buffer-message"
            >
              <strong>{{ message.role === 'user' ? 'Вы' : 'Ассистент' }}</strong
              ><UiRichText :text="message.content" format="plain" />
            </article>
          </div>
        </section>
        <section aria-label="Резюме сессии">
          <header class="memory-detail-heading">
            <h2>Резюме сессии</h2>
            <UiBadge>Summary</UiBadge>
          </header>
          <template v-if="memory.context.value.summary"
            ><p class="memory-muted">
              {{ sourceLabels[memory.context.value.summary.source] }} ·
              {{ date(memory.context.value.summary.updated_at) }}
            </p>
            <UiRichText :text="memory.context.value.summary.value" format="markdown" /><UiBadge>{{
              ttlLabel(memory.context.value.summary, clock)
            }}</UiBadge>
            <div v-if="canWrite" class="memory-actions">
              <UiButton @click="openEditor(memory.context.value.summary)"
                ><template #icon><Pencil :size="16" /></template>Изменить резюме</UiButton
              ><UiButton variant="danger" @click="askDelete(memory.context.value.summary)"
                ><template #icon><Trash2 :size="16" /></template>Удалить резюме</UiButton
              >
            </div></template
          >
          <p v-else class="memory-empty">Резюме ещё не создано.</p>
        </section>
      </div>
      <p v-else-if="!memory.contextError.value" class="memory-empty">Сессия не выбрана.</p>
    </section>
    <UiDialog
      v-model:open="editorOpen"
      :title="editing ? 'Изменить запись памяти' : 'Новая запись памяти'"
      :busy="mutationBusy"
    >
      <form id="memory-editor" class="memory-editor" @submit.prevent="submit">
        <UiAlert v-if="localError || formError" tone="danger" title="Запись не сохранена"
          >{{ localError || formError?.message }}
          <p v-if="formError?.requestId">
            Запрос <code>{{ formError.requestId }}</code>
          </p></UiAlert
        >
        <UiTextField
          v-model="form.key"
          label="Ключ"
          maxlength="200"
          :disabled="Boolean(editing)"
          :error="fieldError('key')"
          required
        />
        <UiSelect
          v-if="!editing"
          v-model="form.type"
          label="Тип записи"
          :options="selectableTypes"
        />
        <UiTextField
          v-model="form.value"
          label="Текст записи"
          multiline
          :rows="6"
          :maxlength="maxValueChars"
          :error="fieldError('value')"
          required
        />
        <div class="memory-form-row">
          <UiSelect
            v-model="form.scope"
            label="Область записи"
            :options="scopeOptions.filter((option) => option.value !== 'all')"
            :disabled="Boolean(editing)"
          /><UiTextField
            v-if="form.scope === 'session'"
            v-model="form.sessionId"
            label="Сессия записи"
            :list="suggestionId"
            maxlength="128"
            :disabled="Boolean(editing)"
            :error="fieldError('session_id')"
            required
          />
        </div>
        <div class="memory-form-row">
          <UiTextField
            v-model="form.tags"
            label="Теги"
            placeholder="сеть, инфраструктура"
            :error="fieldError('tags')"
          /><UiTextField
            v-model="form.importance"
            label="Важность"
            type="number"
            min="1"
            max="5"
            step="1"
            :error="fieldError('importance')"
            required
          />
        </div>
        <UiCheckbox v-model="form.unlimited" label="Без срока хранения" /><UiTextField
          v-if="!form.unlimited"
          v-model="form.ttl"
          label="TTL, секунд"
          type="number"
          min="1"
          max="31536000"
          step="1"
          :error="fieldError('ttl_seconds')"
          required
        />
      </form>
      <template #footer
        ><UiButton :disabled="mutationBusy" @click="editorOpen = false">Отмена</UiButton
        ><UiButton type="submit" form="memory-editor" variant="primary" :busy="mutationBusy"
          >Сохранить</UiButton
        ></template
      >
    </UiDialog>
    <UiDialog
      :open="Boolean(deleting)"
      title="Удалить запись памяти?"
      :description="deleting?.key || ''"
      :busy="mutationBusy"
      @update:open="
        (open) => {
          if (!open) deleting = null
        }
      "
      ><UiAlert v-if="formError" tone="danger" title="Удаление не подтверждено"
        >{{ formError.message }}
        <p v-if="formError.requestId">
          Запрос <code>{{ formError.requestId }}</code>
        </p></UiAlert
      >
      <p>Запись будет удалена без возможности восстановления.</p>
      <template #footer
        ><UiButton :disabled="mutationBusy" @click="deleting = null">Отмена</UiButton
        ><UiButton variant="danger" :busy="mutationBusy" @click="remove"
          ><template #icon><Trash2 :size="16" /></template>Удалить</UiButton
        ></template
      ></UiDialog
    >
  </div>
</template>

<style scoped>
.memory-page,
.memory-list {
  min-width: 0;
}
.memory-heading,
.memory-detail-heading {
  display: flex;
  justify-content: space-between;
  align-items: center;
  gap: 12px;
}
.memory-heading {
  margin-bottom: 20px;
}
.memory-heading h1,
.memory-detail-heading h2 {
  margin: 0;
  overflow-wrap: anywhere;
  min-width: 0;
}
.memory-detail-heading {
  margin-bottom: 16px;
}
.memory-detail-heading h2 {
  font-size: 1rem;
}
.memory-tabs {
  display: flex;
  gap: 4px;
  border-bottom: 1px solid var(--ui-border);
  margin-bottom: 20px;
}
.memory-tabs button {
  padding: 12px 16px;
  border: 0;
  border-bottom: 3px solid transparent;
  color: var(--ui-muted);
  background: transparent;
}
.memory-tabs button[aria-selected='true'] {
  color: var(--ui-accent);
  border-bottom-color: var(--ui-accent);
}
.memory-filters,
.memory-context-filter {
  display: flex;
  flex-wrap: wrap;
  align-items: end;
  gap: 12px;
  margin-bottom: 20px;
}
.memory-filters > .ui-field,
.memory-context-filter > .ui-field {
  flex: 1 1 170px;
  min-width: 0;
}
.memory-context-filter > .ui-field {
  flex-basis: 260px;
  max-width: 550px;
}
.memory-workspace {
  min-width: 0;
}
.memory-workspace--detail {
  display: grid;
  grid-template-columns: minmax(0, 1fr) minmax(300px, 0.8fr);
  gap: 24px;
}
.memory-detail {
  padding-left: 24px;
  border-left: 1px solid var(--ui-border);
  min-width: 0;
  overflow-wrap: anywhere;
}
.memory-key {
  padding: 0;
  border: 0;
  background: transparent;
  color: var(--ui-accent);
  text-align: left;
  overflow-wrap: anywhere;
  text-decoration: underline;
  text-underline-offset: 3px;
}
.memory-scope {
  overflow-wrap: anywhere;
}
.memory-tags,
.memory-actions {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
  margin: 16px 0;
}
.memory-editor {
  display: grid;
  gap: 16px;
}
.memory-form-row {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 16px;
}
.memory-context-layout {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 24px;
  border-block: 1px solid var(--ui-border);
  padding-block: 20px;
}
.memory-context-layout > section {
  min-width: 0;
  overflow-wrap: anywhere;
}
.memory-context-layout > section + section {
  border-left: 1px solid var(--ui-border);
  padding-left: 24px;
}
.memory-buffer {
  max-height: 560px;
  overflow: auto;
}
.memory-buffer-message {
  padding: 16px 0;
  border-bottom: 1px solid var(--ui-border);
}
.memory-buffer-message strong {
  display: block;
  margin-bottom: 8px;
  font-size: 0.875rem;
}
.memory-muted,
.memory-empty {
  color: var(--ui-muted);
  font-size: 0.875rem;
}
.memory-empty {
  padding-block: 24px;
}
@media (max-width: 1100px) {
  .memory-workspace--detail {
    grid-template-columns: minmax(0, 1fr);
  }
  .memory-detail {
    border-left: 0;
    border-top: 1px solid var(--ui-border);
    padding: 20px 0 0;
  }
}
@media (max-width: 700px) {
  .memory-context-layout,
  .memory-form-row {
    grid-template-columns: minmax(0, 1fr);
  }
  .memory-context-layout > section + section {
    border-left: 0;
    border-top: 1px solid var(--ui-border);
    padding: 20px 0 0;
  }
  .memory-tabs button {
    padding-inline: 8px;
  }
}
</style>
