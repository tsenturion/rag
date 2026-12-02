<script setup lang="ts">
import { computed, onScopeDispose, ref, watch } from 'vue'
import { ChevronRight, Eye, RotateCcw } from 'lucide-vue-next'
import { ApiError, getApiSessionVersion, subscribeApiSessionReset } from '../../shared/api/client'
import { previewArtifact, type ArtifactPreview } from './api'
import { inspectionData, previewRows } from './presentation'
import UiAlert from '../../shared/ui/UiAlert.vue'
import UiButton from '../../shared/ui/UiButton.vue'
import UiDialog from '../../shared/ui/UiDialog.vue'
import UiRecordDetails from '../../shared/ui/UiRecordDetails.vue'
import UiTable from '../../shared/ui/UiTable.vue'

const props = defineProps<{ operationId: string; artifactId: string }>()
const preview = ref<ArtifactPreview | null>(null),
  busy = ref(false),
  error = ref<unknown>(null)
const offset = ref(0),
  selected = ref<Record<string, unknown> | null>(null)
const dialogOpen = computed({
  get: () => selected.value !== null,
  set: (value) => {
    if (!value) selected.value = null
  },
})
const rows = computed(() => previewRows(preview.value?.items ?? []))
const columns = [
  { key: '_id', label: 'ID', width: '210px' },
  { key: '_text', label: 'Текст' },
  { key: '_source', label: 'Источник', width: '180px' },
  { key: '_tokens', label: 'Токены', width: '90px' },
  { key: '_actions', label: 'Детали', width: '80px' },
]
let controller: AbortController | null = null,
  disposed = false
async function load(next = 0) {
  if (!props.operationId || !props.artifactId) return
  controller?.abort()
  const current = new AbortController()
  controller = current
  const version = getApiSessionVersion()
  busy.value = true
  error.value = null
  preview.value = null
  try {
    const result = await previewArtifact(props.operationId, props.artifactId, next, current.signal)
    if (disposed || current !== controller || version !== getApiSessionVersion()) return
    preview.value = result
    offset.value = next
  } catch (failure) {
    if (
      !disposed &&
      current === controller &&
      !current.signal.aborted &&
      version === getApiSessionVersion()
    )
      error.value = failure
  } finally {
    if (!disposed && current === controller && version === getApiSessionVersion())
      busy.value = false
  }
}
watch(
  () => [props.operationId, props.artifactId],
  () => {
    selected.value = null
    void load()
  },
  { immediate: true },
)
const unsubscribe = subscribeApiSessionReset(() => {
  controller?.abort()
  controller = null
  preview.value = null
  selected.value = null
  error.value = null
  busy.value = false
})
onScopeDispose(() => {
  disposed = true
  controller?.abort()
  unsubscribe()
})
</script>

<template>
  <section aria-label="Просмотр артефакта" class="artifact-viewer">
    <UiAlert v-if="error" tone="danger" title="Не удалось открыть артефакт">
      <p>{{ error instanceof ApiError ? error.message : 'Просмотр недоступен.' }}</p>
      <p v-if="error instanceof ApiError && error.requestId">Запрос: {{ error.requestId }}</p>
    </UiAlert>
    <p v-else-if="busy" class="ui-empty" role="status">Загрузка…</p>
    <template v-else-if="preview">
      <UiTable
        v-if="preview.items"
        :columns="columns"
        :rows="rows"
        caption="Документы и чанки"
        row-key="id"
      >
        <template #cell-_actions="{ row }"
          ><UiButton
            icon-only
            :label="`Открыть фрагмент: ${row._id}`"
            @click="selected = inspectionData(row._record)"
            ><template #icon><Eye :size="18" /></template></UiButton
        ></template>
      </UiTable>
      <UiRecordDetails v-else :record="inspectionData(preview.data)" />
      <div v-if="preview.items" class="ui-panel__footer">
        <UiButton :disabled="!offset" @click="load()"
          ><template #icon><RotateCcw :size="18" /></template>Сначала</UiButton
        >
        <UiButton :disabled="preview.next_offset == null" @click="load(preview.next_offset ?? 0)"
          >Дальше<template #icon><ChevronRight :size="18" /></template
        ></UiButton>
      </div>
    </template>
    <UiDialog v-model:open="dialogOpen" title="Фрагмент и метаданные"
      ><UiRecordDetails v-if="selected" :record="selected"
    /></UiDialog>
  </section>
</template>

<style scoped>
.artifact-viewer {
  min-width: 0;
  margin-top: 16px;
}
.artifact-viewer :deep(.ui-table) {
  min-width: 920px;
}
</style>
