<script setup lang="ts">
import { computed, onMounted, onScopeDispose, ref } from 'vue'
import {
  ChevronRight,
  Download,
  Eye,
  FileText,
  Play,
  RefreshCw,
  Search,
  Square,
  Trash2,
  Upload,
  X,
} from 'lucide-vue-next'
import { useKnowledge, message, requestId } from '../features/knowledge/useKnowledge'
import {
  active,
  date,
  inspectionData,
  parameterLabels,
  safeExternalUrl,
  size,
  STAGES,
  stageLabels,
  statusLabels,
} from '../features/knowledge/presentation'
import type { SearchResult } from '../features/knowledge/api'
import ArtifactViewer from '../features/knowledge/ArtifactViewer.vue'
import { subscribeApiSessionReset } from '../shared/api/client'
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

const {
  auth,
  canUpload,
  canRun,
  canReadOperations,
  canSearch,
  tab,
  status,
  sources,
  sourceCursor,
  sourceIds,
  selectedSource,
  sourceId,
  sourceText,
  uploadOpen,
  files,
  uploads,
  uploading,
  fileError,
  profiles,
  operations,
  operationCursor,
  operationState,
  job,
  nextStage,
  artifacts,
  artifactId,
  logText,
  logOffset,
  launchOpen,
  stage,
  profileId,
  profile,
  stageProfiles,
  upstreamId,
  upstream,
  parameterValues,
  launchError,
  query,
  topK,
  searchResult,
  busy,
  errors,
  refresh,
  loadSources,
  loadOperations,
  openSource,
  closeSource,
  toggleSource,
  chooseFiles,
  upload,
  downloadSource,
  previewSource,
  deleteSelectedSource,
  beginStage,
  launch,
  retrySubmit,
  cancel,
  selectOperation,
  loadLogs,
  saveArtifact,
  search,
} = useKnowledge()
const sourceDeleteOpen = ref(false),
  citation = ref<NonNullable<SearchResult['citations']>[number] | null>(null)
const citationOpen = computed({
  get: () => citation.value !== null,
  set: (value) => {
    if (!value) citation.value = null
  },
})
const unsubscribe = subscribeApiSessionReset(() => {
  sourceDeleteOpen.value = false
  citation.value = null
})
onScopeDispose(unsubscribe)
onMounted(() => {
  if (job.value) tab.value = 'operations'
  void refresh()
})
const sourceColumns = [
  { key: '_select', label: 'Выбор', width: '90px' },
  { key: 'name', label: 'Источник', sortable: true },
  { key: '_size', label: 'Размер', width: '120px' },
  { key: '_date', label: 'Загружен', width: '190px' },
  { key: '_actions', label: 'Детали', width: '80px' },
]
const operationColumns = [
  { key: '_title', label: 'Операция' },
  { key: '_status', label: 'Состояние', width: '180px' },
  { key: '_date', label: 'Создана', width: '190px' },
  { key: '_actions', label: 'Детали', width: '80px' },
]
const sourceRows = computed(() =>
  sources.value.map((item) => ({
    ...item,
    _size: size(item.size_bytes),
    _date: date(item.created_at),
  })),
)
const operationRows = computed(() =>
  operations.value.map((item) => ({
    ...item,
    _title: profiles.value.find((entry) => entry.id === item.profile)?.title || item.profile,
    _status: statusLabels[item.status],
    _date: date(item.created_at),
  })),
)
const profileOptions = computed(() => [
  { value: '', label: 'Выберите профиль' },
  ...stageProfiles.value.map((item) => ({
    value: item.id,
    label: item.title + (item.worker_ready ? '' : ' — worker недоступен'),
  })),
])
const upstreamOptions = computed(() => [
  { value: '', label: 'Выберите завершённый запуск' },
  ...upstream.value.map((item) => ({
    value: item.id,
    label: `${date(item.created_at)} · ${item.id.slice(0, 8)}`,
  })),
])
const artifactOptions = computed(() =>
  artifacts.value.map((item) => ({
    value: item.id,
    label: `${item.name} · ${size(item.size_bytes)}`,
  })),
)
async function removeSource() {
  if (await deleteSelectedSource()) sourceDeleteOpen.value = false
}
</script>

<template>
  <section class="knowledge-page" aria-label="База знаний">
    <header class="page-heading">
      <h1>База знаний</h1>
      <div class="ui-panel__actions">
        <UiButton
          icon-only
          label="Обновить базу знаний"
          :busy="Boolean(busy.status || busy.sources)"
          @click="refresh"
          ><template #icon><RefreshCw :size="18" /></template
        ></UiButton>
        <UiButton v-if="canUpload" variant="primary" @click="uploadOpen = true"
          ><template #icon><Upload :size="18" /></template>Загрузить</UiButton
        >
      </div>
    </header>
    <UiAlert v-if="errors.status" tone="danger" title="Диагностика RAG недоступна">{{
      message(errors.status)
    }}</UiAlert>
    <section v-else-if="status" class="knowledge-status" aria-label="Профиль RAG">
      <dl>
        <div>
          <dt>Embedding-профиль</dt>
          <dd>
            {{ status.embedding?.provider || 'Не задан' }} · {{ status.embedding?.model || '—' }}
          </dd>
        </div>
        <div>
          <dt>Размерность</dt>
          <dd>{{ status.embedding?.dimensions || '—' }}</dd>
        </div>
        <div>
          <dt>Коллекция</dt>
          <dd>{{ status.collection?.name || 'Не задана' }}</dd>
        </div>
        <div>
          <dt>Точки</dt>
          <dd>{{ status.collection?.points_count ?? '—' }}</dd>
        </div>
      </dl>
      <UiBadge :tone="status.compatible === true ? 'success' : 'warning'">{{
        status.compatible === true
          ? 'Совместима'
          : status.compatible === false
            ? 'Несовместима'
            : 'Не проверена'
      }}</UiBadge>
      <UiAlert v-if="status.error || status.warnings?.length" tone="warning"
        ><p v-if="status.error">{{ status.error }}</p>
        <p v-for="warning in status.warnings" :key="warning">{{ warning }}</p></UiAlert
      >
    </section>
    <nav class="knowledge-tabs" aria-label="Разделы базы знаний">
      <UiButton
        :aria-current="tab === 'sources' ? 'page' : undefined"
        :variant="tab === 'sources' ? 'primary' : 'quiet'"
        @click="tab = 'sources'"
        >Источники</UiButton
      ><UiButton
        v-if="canReadOperations"
        :aria-current="tab === 'operations' ? 'page' : undefined"
        :variant="tab === 'operations' ? 'primary' : 'quiet'"
        @click="tab = 'operations'"
        >Обработка</UiButton
      ><UiButton
        v-if="canSearch"
        :aria-current="tab === 'search' ? 'page' : undefined"
        :variant="tab === 'search' ? 'primary' : 'quiet'"
        @click="tab = 'search'"
        >Поиск</UiButton
      >
    </nav>
    <UiAlert v-if="errors.download" tone="danger">{{ message(errors.download) }}</UiAlert>
    <div
      v-if="tab === 'sources'"
      class="knowledge-source-layout"
      :class="{ 'knowledge-source-layout--detail': sourceId }"
    >
      <section aria-label="Исходные файлы" class="knowledge-list">
        <div v-if="canRun" class="knowledge-toolbar">
          <UiBadge>Выбрано: {{ sourceIds.length }}</UiBadge
          ><UiButton :disabled="!sourceIds.length" @click="beginStage('prepare')"
            ><template #icon><Play :size="18" /></template>Подготовить</UiButton
          >
        </div>
        <UiAlert v-if="errors.sources" tone="danger">{{ message(errors.sources) }}</UiAlert>
        <UiTable
          :columns="sourceColumns"
          :rows="sourceRows"
          caption="Источники знаний"
          :busy="Boolean(busy.sources)"
          empty-text="Источников пока нет."
        >
          <template #cell-_select="{ row }"
            ><UiCheckbox
              :model-value="sourceIds.includes(String(row.id))"
              :label="`Выбрать: ${row.name}`"
              @update:model-value="toggleSource(String(row.id), $event)"
          /></template>
          <template #cell-_actions="{ row }"
            ><UiButton
              icon-only
              :label="`Открыть источник: ${row.name}`"
              @click="openSource(String(row.id))"
              ><template #icon><Eye :size="18" /></template></UiButton
          ></template>
        </UiTable>
        <div v-if="sourceCursor" class="ui-panel__footer">
          <UiButton :busy="Boolean(busy.sources)" @click="loadSources(true)"
            >Ещё источники<template #icon><ChevronRight :size="18" /></template
          ></UiButton>
        </div>
      </section>
      <aside v-if="sourceId" class="knowledge-detail" aria-label="Карточка источника">
        <header>
          <h2>{{ selectedSource?.name || 'Источник' }}</h2>
          <UiButton icon-only label="Закрыть источник" @click="closeSource"
            ><template #icon><X :size="18" /></template
          ></UiButton>
        </header>
        <p v-if="busy.source" role="status">Загрузка…</p>
        <UiAlert v-else-if="errors.source" tone="danger">{{ message(errors.source) }}</UiAlert>
        <template v-else-if="selectedSource"
          ><div class="knowledge-toolbar">
            <UiButton
              icon-only
              label="Скачать источник"
              :busy="Boolean(busy.download)"
              @click="downloadSource"
              ><template #icon><Download :size="18" /></template></UiButton
            ><UiButton
              v-if="/\.(txt|html|csv)$/i.test(selectedSource.name)"
              :busy="Boolean(busy['source-file'])"
              @click="previewSource"
              ><template #icon><FileText :size="18" /></template>Текст</UiButton
            ><UiButton
              v-if="canUpload"
              icon-only
              variant="danger"
              label="Удалить источник"
              @click="sourceDeleteOpen = true"
              ><template #icon><Trash2 :size="18" /></template
            ></UiButton>
          </div>
          <UiRecordDetails
            :record="{
              name: selectedSource.name,
              size_bytes: selectedSource.size_bytes,
              created_at: date(selectedSource.created_at),
              id: selectedSource.id,
            }"
          /><UiAlert v-if="errors['source-file']" tone="danger">{{
            message(errors['source-file'])
          }}</UiAlert>
          <section
            v-if="sourceText !== null"
            class="knowledge-source-text"
            aria-label="Текст источника"
          >
            <h3>Фрагмент файла</h3>
            <UiRichText :text="sourceText" format="plain" />
          </section>
        </template>
      </aside>
    </div>
    <section
      v-else-if="tab === 'operations' && canReadOperations"
      aria-label="Обработка базы знаний"
    >
      <div v-if="canRun" class="knowledge-toolbar">
        <UiButton v-for="item in STAGES" :key="item" @click="beginStage(item)"
          ><template #icon><Play :size="16" /></template>{{ stageLabels[item] }}</UiButton
        >
      </div>
      <UiAlert v-if="errors.profiles || errors.operations" tone="danger">{{
        message(errors.profiles || errors.operations)
      }}</UiAlert>
      <UiTable
        :columns="operationColumns"
        :rows="operationRows"
        caption="Операции базы знаний"
        :busy="Boolean(busy.operations)"
        empty-text="Операций пока нет."
        ><template #cell-_status="{ row }"
          ><UiBadge
            :tone="
              row.status === 'completed'
                ? 'success'
                : row.status === 'failed'
                  ? 'danger'
                  : 'neutral'
            "
            >{{ row._status }}</UiBadge
          ></template
        ><template #cell-_actions="{ row }"
          ><UiButton
            icon-only
            :label="`Открыть операцию: ${row.id}`"
            @click="selectOperation(String(row.id))"
            ><template #icon><Eye :size="18" /></template></UiButton></template
      ></UiTable>
      <div v-if="operationCursor" class="ui-panel__footer">
        <UiButton :busy="Boolean(busy.operations)" @click="loadOperations(true)"
          >Ещё операции<template #icon><ChevronRight :size="18" /></template
        ></UiButton>
      </div>
      <section
        v-if="job || operationState.status === 'unknown' || operationState.error"
        class="knowledge-job"
        aria-label="Карточка операции"
      >
        <header>
          <h2>
            {{
              job
                ? profiles.find((item) => item.id === job?.profile)?.title || job.profile
                : 'Отправка операции'
            }}
          </h2>
          <UiBadge>{{ statusLabels[operationState.status] }}</UiBadge>
        </header>
        <UiAlert v-if="operationState.error || job?.error" tone="danger"
          ><p>{{ job?.error || message(operationState.error) }}</p>
          <p v-if="requestId(operationState.error)">
            Запрос: {{ requestId(operationState.error) }}
          </p></UiAlert
        ><UiAlert
          v-if="operationState.status === 'unknown'"
          tone="warning"
          title="Сервер мог принять задание"
          ><UiButton v-if="canRun" @click="retrySubmit"
            >Повторить отправку с прежним ключом</UiButton
          ></UiAlert
        >
        <template v-if="job"
          ><p class="knowledge-id">{{ job.id }}</p>
          <div class="knowledge-toolbar">
            <UiButton v-if="canRun && active(job.status)" variant="danger" @click="cancel"
              ><template #icon><Square :size="16" /></template>Запросить отмену</UiButton
            ><UiButton
              v-if="canRun && job.status === 'completed' && nextStage"
              @click="beginStage(nextStage, job.id)"
              ><template #icon><Play :size="16" /></template>{{ stageLabels[nextStage] }}</UiButton
            ><UiButton
              icon-only
              label="Обновить журнал"
              :busy="Boolean(busy.logs)"
              @click="loadLogs()"
              ><template #icon><RefreshCw :size="18" /></template
            ></UiButton>
          </div>
          <UiAlert v-if="errors.logs" tone="danger">{{ message(errors.logs) }}</UiAlert>
          <details open>
            <summary>Журнал выполнения</summary>
            <pre class="knowledge-log" tabindex="0" aria-label="Журнал операции">{{
              logText || 'Записей пока нет.'
            }}</pre>
            <UiButton v-if="logOffset" variant="quiet" @click="loadLogs(job.id, true)"
              >Начало журнала</UiButton
            >
          </details>
          <details>
            <summary>Входы и параметры</summary>
            <UiRecordDetails :record="inspectionData(job.request)" />
          </details>
          <div v-if="artifacts.length" class="knowledge-artifact-toolbar">
            <UiSelect v-model="artifactId" label="Артефакт" :options="artifactOptions" /><UiButton
              icon-only
              label="Скачать артефакт"
              :busy="Boolean(busy.download)"
              @click="saveArtifact"
              ><template #icon><Download :size="18" /></template
            ></UiButton>
          </div>
          <UiAlert v-if="errors.artifacts" tone="danger">{{ message(errors.artifacts) }}</UiAlert
          ><ArtifactViewer v-if="artifactId" :operation-id="job.id" :artifact-id="artifactId" />
        </template>
      </section>
    </section>
    <section v-else-if="tab === 'search' && canSearch" aria-label="Тестовый поиск">
      <form class="knowledge-search" @submit.prevent="search">
        <UiTextField
          v-model="query"
          label="Поисковый запрос"
          required
          maxlength="2000"
          :disabled="Boolean(busy.search)"
        /><UiTextField
          v-model="topK"
          label="Результатов"
          type="number"
          min="1"
          max="20"
          required
          :disabled="Boolean(busy.search)"
        /><UiButton
          type="submit"
          variant="primary"
          :busy="Boolean(busy.search)"
          :disabled="status?.compatible === false"
          ><template #icon><Search :size="18" /></template>Найти</UiButton
        >
      </form>
      <UiAlert v-if="errors.search" tone="danger"
        ><p>{{ message(errors.search) }}</p>
        <p v-if="requestId(errors.search)">Запрос: {{ requestId(errors.search) }}</p></UiAlert
      >
      <template v-if="searchResult"
        ><UiAlert v-if="searchResult.error" tone="warning">{{ searchResult.error }}</UiAlert>
        <p class="knowledge-search-count">
          Найдено: {{ searchResult.retrieved_count }} · В контексте: {{ searchResult.used_count }} ·
          Токены: {{ searchResult.context_tokens }}
        </p>
        <p v-if="!searchResult.citations?.length" class="ui-empty">Фрагментов не найдено.</p>
        <article v-for="hit in searchResult.citations" :key="hit.point_id" class="knowledge-hit">
          <header>
            <h2>{{ hit.section || 'Фрагмент' }}</h2>
            <UiBadge>Score: {{ hit.score.toFixed(3) }}</UiBadge>
          </header>
          <UiRichText :text="hit.excerpt" format="plain" />
          <div class="knowledge-toolbar">
            <UiButton v-if="hit.source_id" @click="openSource(hit.source_id)"
              ><template #icon><FileText :size="18" /></template>Открыть источник</UiButton
            ><a
              v-else-if="safeExternalUrl(hit.source)"
              :href="safeExternalUrl(hit.source)!"
              target="_blank"
              rel="noopener noreferrer"
              >{{ hit.source }}</a
            ><span v-else class="knowledge-id">{{ hit.source || 'Источник не указан' }}</span
            ><UiButton icon-only label="Метаданные фрагмента" @click="citation = hit"
              ><template #icon><Eye :size="18" /></template
            ></UiButton>
          </div>
        </article>
      </template>
    </section>
    <UiDialog v-model:open="uploadOpen" title="Загрузка источников" :busy="uploading"
      ><form id="knowledge-upload" class="knowledge-form" @submit.prevent="upload">
        <label for="knowledge-files">Файлы</label
        ><input
          id="knowledge-files"
          type="file"
          multiple
          accept=".pdf,.txt,.html,.csv"
          :disabled="uploading"
          @change="chooseFiles"
        />
        <p>Лимит файла: {{ size(auth.config?.limits.upload_max_bytes ?? 0) }}</p>
        <UiAlert v-if="fileError" tone="danger">{{ fileError }}</UiAlert>
        <ul class="knowledge-upload-list">
          <li v-for="item in uploads" :key="item.name">
            <span>{{ item.name }}</span
            ><UiBadge
              :tone="
                item.status === 'Ошибка'
                  ? 'danger'
                  : item.status === 'Загружен'
                    ? 'success'
                    : 'neutral'
              "
              >{{ item.status }}</UiBadge
            >
            <p v-if="item.error">{{ item.error }}</p>
          </li>
        </ul>
      </form>
      <template #footer
        ><UiButton :disabled="uploading" @click="uploadOpen = false">Закрыть</UiButton
        ><UiButton
          type="submit"
          form="knowledge-upload"
          variant="primary"
          :busy="uploading"
          :disabled="!files.length"
          ><template #icon><Upload :size="18" /></template>Загрузить файлы</UiButton
        ></template
      ></UiDialog
    >
    <UiDialog
      v-model:open="sourceDeleteOpen"
      title="Удалить источник"
      description="Подготовленные артефакты и точки коллекции сохранятся."
      :busy="Boolean(busy.delete)"
      ><p>{{ selectedSource?.name }}</p>
      <UiAlert v-if="errors.delete" tone="danger">{{ message(errors.delete) }}</UiAlert
      ><template #footer
        ><UiButton :disabled="Boolean(busy.delete)" @click="sourceDeleteOpen = false"
          >Отмена</UiButton
        ><UiButton variant="danger" :busy="Boolean(busy.delete)" @click="removeSource"
          >Удалить</UiButton
        ></template
      ></UiDialog
    >
    <UiDialog
      v-model:open="launchOpen"
      :title="`Запустить: ${stageLabels[stage]}`"
      :busy="operationState.status === 'submitting'"
      ><form id="knowledge-launch" class="knowledge-form" @submit.prevent="launch">
        <UiSelect
          v-model="profileId"
          label="Профиль операции"
          :options="profileOptions"
          required
        /><UiBadge v-if="profile">{{
          profile.worker_ready ? 'Worker готов' : 'Worker недоступен'
        }}</UiBadge
        ><UiRecordDetails
          v-if="profile"
          :record="{
            'Embedding-провайдер': profile.embedding_provider,
            'Embedding-модель': profile.embedding_model,
            Размерность: profile.vector_size,
            Коллекция: profile.collection_name,
          }"
        /><UiAlert
          v-if="stage === 'embed' && profile?.embedding_provider !== 'local'"
          tone="warning"
          >Запуск обращается к embedding API и может расходовать оплачиваемый лимит.</UiAlert
        >
        <p v-if="stage === 'prepare'">Выбрано файлов: {{ sourceIds.length }}</p>
        <UiSelect
          v-else
          v-model="upstreamId"
          label="Входной запуск"
          :options="upstreamOptions"
          required
        /><template v-for="name in profile?.parameters || []" :key="name"
          ><UiCheckbox
            v-if="typeof parameterValues[name] === 'boolean'"
            :model-value="Boolean(parameterValues[name])"
            :label="parameterLabels[name] || name"
            @update:model-value="parameterValues[name] = $event" /><UiTextField
            v-else
            :model-value="String(parameterValues[name] ?? '')"
            :label="parameterLabels[name] || name"
            type="number"
            step="any"
            required
            @update:model-value="parameterValues[name] = $event" /></template
        ><UiAlert v-if="launchError" tone="danger">{{ launchError }}</UiAlert>
      </form>
      <template #footer
        ><UiButton :disabled="operationState.status === 'submitting'" @click="launchOpen = false"
          >Отмена</UiButton
        ><UiButton
          type="submit"
          form="knowledge-launch"
          variant="primary"
          :disabled="!profile?.worker_ready"
          :busy="operationState.status === 'submitting'"
          ><template #icon><Play :size="18" /></template>Запустить</UiButton
        ></template
      ></UiDialog
    >
    <UiDialog v-model:open="citationOpen" title="Найденный фрагмент"
      ><UiRecordDetails v-if="citation" :record="inspectionData(citation)"
    /></UiDialog>
  </section>
</template>

<style scoped>
.knowledge-page,
.knowledge-list {
  min-width: 0;
}
.knowledge-status {
  border-block: 1px solid var(--ui-border);
  padding: 16px 0;
}
.knowledge-status dl {
  display: flex;
  flex-wrap: wrap;
  gap: 16px 32px;
  margin: 0 0 12px;
}
.knowledge-status dt {
  color: var(--ui-muted);
  font-size: 0.8125rem;
}
.knowledge-status dd {
  margin: 4px 0 0;
  overflow-wrap: anywhere;
}
.knowledge-tabs,
.knowledge-toolbar {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
  align-items: center;
  margin: 16px 0;
}
.knowledge-source-layout {
  display: grid;
  grid-template-columns: minmax(0, 1fr);
  gap: 24px;
}
.knowledge-source-layout--detail {
  grid-template-columns: minmax(0, 1fr) minmax(280px, 360px);
}
.knowledge-detail {
  min-width: 0;
  border-left: 1px solid var(--ui-border);
  padding-left: 24px;
}
.knowledge-detail header,
.knowledge-job header,
.knowledge-hit header {
  display: flex;
  align-items: start;
  justify-content: space-between;
  gap: 16px;
}
.knowledge-detail h2,
.knowledge-job h2,
.knowledge-hit h2 {
  font-size: 1.125rem;
  margin: 0;
  overflow-wrap: anywhere;
}
.knowledge-job {
  margin-top: 24px;
  padding-top: 24px;
  border-top: 1px solid var(--ui-border);
}
.knowledge-job details {
  margin: 16px 0;
}
.knowledge-job summary {
  cursor: pointer;
  margin-bottom: 12px;
}
.knowledge-log {
  overflow: auto;
  max-height: 360px;
  background: var(--ui-code);
  padding: 16px;
  font: 0.8125rem/1.6 var(--ui-mono);
  border: 1px solid var(--ui-border);
  border-radius: var(--ui-radius);
}
.knowledge-artifact-toolbar {
  display: flex;
  align-items: end;
  gap: 12px;
}
.knowledge-artifact-toolbar .ui-field {
  flex: 1;
  min-width: 0;
}
.knowledge-page :deep(.ui-table) {
  min-width: 780px;
}
.knowledge-list :deep(.ui-checkbox-label > span) {
  position: absolute;
  width: 1px;
  height: 1px;
  overflow: hidden;
  clip-path: inset(50%);
  white-space: nowrap;
}
.knowledge-id {
  overflow-wrap: anywhere;
  color: var(--ui-muted);
  font-size: 0.8125rem;
}
.knowledge-form {
  display: grid;
  gap: 16px;
}
.knowledge-form input[type='file'] {
  max-width: 100%;
}
.knowledge-source-text {
  margin-top: 24px;
  max-height: 600px;
  overflow: auto;
}
.knowledge-source-text h3 {
  font-size: 1rem;
}
.knowledge-upload-list {
  display: grid;
  gap: 12px;
}
.knowledge-upload-list li {
  overflow-wrap: anywhere;
}
.knowledge-upload-list li > span {
  margin-right: 12px;
}
.knowledge-search {
  display: grid;
  grid-template-columns: minmax(0, 1fr) 110px auto;
  align-items: end;
  gap: 12px;
}
.knowledge-search-count {
  margin: 20px 0;
  color: var(--ui-muted);
}
.knowledge-hit {
  border-top: 1px solid var(--ui-border);
  padding: 20px 0;
}
.knowledge-hit .rich-text {
  margin-top: 16px;
}
@media (max-width: 1100px) {
  .knowledge-source-layout--detail {
    grid-template-columns: minmax(0, 1fr);
  }
  .knowledge-detail {
    border-left: 0;
    padding: 20px 0 0;
    border-top: 1px solid var(--ui-border);
  }
}
@media (max-width: 600px) {
  .knowledge-search {
    grid-template-columns: minmax(0, 1fr);
  }
  .knowledge-status dl {
    display: grid;
    grid-template-columns: minmax(0, 1fr) auto;
    gap: 12px;
  }
}
</style>
