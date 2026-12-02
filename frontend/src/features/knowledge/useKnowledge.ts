import { computed, onScopeDispose, reactive, ref, shallowRef, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { useAuthStore } from '../auth/store'
import {
  listOperationProfiles,
  listOperations,
  type OperationProfile,
  type OperationRecord,
} from '../operations/api'
import { OperationController, type OperationClientState } from '../operations/controller'
import { ApiError, getApiSessionVersion, subscribeApiSessionReset } from '../../shared/api/client'
import * as api from './api'
import {
  isStage,
  parametersFor,
  STAGES,
  upstreamCandidates,
  type KnowledgeStage,
} from './presentation'

export function useKnowledge() {
  const auth = useAuthStore(),
    route = useRoute(),
    router = useRouter()
  const permitted = (permission: string) =>
    auth.principal?.permissions?.includes(permission) ?? false
  const canUpload = computed(() => permitted('knowledge:write')),
    canRun = computed(() => permitted('operation:write'))
  const canReadOperations = computed(() => permitted('operation:read'))
  const canSearch = computed(() => permitted('chat:write') && auth.config?.features.rag)
  const tab = ref<'sources' | 'operations' | 'search'>('sources')
  const status = ref<api.KnowledgeStatus | null>(null),
    sources = ref<api.SourceRecord[]>([]),
    sourceCursor = ref('')
  const selectedSource = ref<api.SourceRecord | null>(null),
    sourceText = ref<string | null>(null),
    sourceIds = ref<string[]>([])
  const sourceId = computed(() =>
    typeof route.query.source === 'string' ? route.query.source : '',
  )
  const operationId = computed(() =>
    typeof route.query.operation === 'string' ? route.query.operation : '',
  )
  const profiles = ref<OperationProfile[]>([]),
    operations = ref<OperationRecord[]>([]),
    operationCursor = ref<string | null>(null)
  const operationState = shallowRef<OperationClientState>({
    status: 'idle',
    operation: null,
    request: null,
    error: null,
  })
  const artifacts = ref<api.ArtifactRecord[]>([]),
    artifactId = ref(''),
    logText = ref(''),
    logOffset = ref(0)
  const stage = ref<KnowledgeStage>('prepare'),
    profileId = ref(''),
    upstreamId = ref(''),
    launchOpen = ref(false),
    launchError = ref('')
  const parameterValues = reactive<Record<string, string | boolean>>({})
  const query = ref(''),
    topK = ref('5'),
    searchResult = ref<api.SearchResult | null>(null)
  const uploadOpen = ref(false),
    files = shallowRef<File[]>([]),
    uploading = ref(false),
    fileError = ref('')
  const uploads = ref<{ name: string; status: string; error?: string }[]>([])
  const busy = reactive<Record<string, boolean>>({}),
    errors = reactive<Record<string, unknown>>({})
  const requests = new Map<string, AbortController>()
  let disposed = false,
    controller: OperationController | null = null,
    unsubscribeOperation: (() => void) | null = null
  const profile = computed(() => profiles.value.find((item) => item.id === profileId.value))
  const stageProfiles = computed(() => profiles.value.filter((item) => item.kind === stage.value))
  const upstream = computed(() => upstreamCandidates(profiles.value, operations.value, stage.value))
  const job = computed(() => operationState.value.operation)
  const nextStage = computed(() => {
    const kind = profiles.value.find((item) => item.id === job.value?.profile)?.kind
    return kind && isStage(kind) ? STAGES[STAGES.indexOf(kind) + 1] : undefined
  })
  const current = (version: number) => !disposed && version === getApiSessionVersion()
  /** Независимые каналы отмены не позволяют старой карточке или аккаунту заменить новые данные. */
  async function read<T>(
    key: string,
    request: (signal: AbortSignal) => Promise<T>,
    apply: (result: T) => void,
  ) {
    requests.get(key)?.abort()
    const abort = new AbortController(),
      version = getApiSessionVersion()
    requests.set(key, abort)
    busy[key] = true
    errors[key] = null
    try {
      const result = await request(abort.signal)
      if (current(version) && requests.get(key) === abort && !abort.signal.aborted) apply(result)
    } catch (error) {
      if (current(version) && requests.get(key) === abort && !abort.signal.aborted)
        errors[key] = error
    } finally {
      if (current(version) && requests.get(key) === abort) {
        busy[key] = false
        requests.delete(key)
      }
    }
  }
  async function loadSources(append = false) {
    await read(
      'sources',
      (signal) => api.listSources(append ? sourceCursor.value : '', signal),
      (items) => {
        const known = new Set(append ? sources.value.map((item) => item.id) : [])
        sources.value = [
          ...(append ? sources.value : []),
          ...items.filter((item) => !known.has(item.id)),
        ]
        sourceCursor.value = items.length === 50 ? items.at(-1)!.id : ''
      },
    )
  }
  async function loadOperations(append = false) {
    if (!canReadOperations.value) return
    await read(
      'operations',
      (signal) =>
        listOperations(
          {
            limit: 50,
            ...(append && operationCursor.value ? { cursor: operationCursor.value } : {}),
          },
          signal,
        ),
      (page) => {
        const known = new Set(append ? operations.value.map((item) => item.id) : [])
        operations.value = [
          ...(append ? operations.value : []),
          ...page.items.filter(
            (item) =>
              !known.has(item.id) &&
              isStage(profiles.value.find((entry) => entry.id === item.profile)?.kind || ''),
          ),
        ]
        operationCursor.value = page.next_cursor ?? null
      },
    )
  }
  async function refresh() {
    const version = getApiSessionVersion()
    await Promise.all([
      read('status', api.knowledgeStatus, (value) => {
        status.value = value
      }),
      loadSources(),
      canReadOperations.value
        ? read('profiles', listOperationProfiles, (value) => {
            profiles.value = value
          })
        : Promise.resolve(),
    ])
    if (current(version)) await loadOperations()
  }
  function toggleSource(id: string, checked: boolean) {
    sourceIds.value = checked
      ? [...new Set([...sourceIds.value, id])]
      : sourceIds.value.filter((value) => value !== id)
  }
  async function openSource(id: string) {
    tab.value = 'sources'
    await router.replace({ query: { ...route.query, source: id } })
  }
  function closeSource() {
    selectedSource.value = null
    sourceText.value = null
    requests.get('source')?.abort()
    requests.get('source-file')?.abort()
    void router.replace({
      query: Object.fromEntries(Object.entries(route.query).filter(([key]) => key !== 'source')),
    })
  }
  function chooseFiles(event: Event) {
    files.value = [...((event.target as HTMLInputElement).files ?? [])]
    uploads.value = []
    fileError.value = ''
  }
  async function upload() {
    if (!canUpload.value || uploading.value) return
    const maximum = auth.config?.limits.upload_max_bytes ?? 0
    if (
      !files.value.length ||
      files.value.some(
        (file) => !/\.(pdf|txt|html|csv)$/i.test(file.name) || !file.size || file.size > maximum,
      )
    ) {
      fileError.value = 'Выберите PDF, TXT, HTML или CSV в пределах лимита загрузки.'
      return
    }
    const version = getApiSessionVersion(),
      snapshot = [...files.value]
    uploading.value = true
    uploads.value = snapshot.map((file) => ({ name: file.name, status: 'Ожидает' }))
    try {
      for (const [index, file] of snapshot.entries()) {
        if (!current(version)) return
        uploads.value[index]!.status = 'Загружается'
        try {
          const saved = await api.uploadSource(file)
          if (!current(version)) return
          uploads.value[index]!.status = 'Загружен'
          toggleSource(saved.id, true)
        } catch (error) {
          if (!current(version)) return
          uploads.value[index] = { name: file.name, status: 'Ошибка', error: message(error) }
        }
      }
      if (current(version)) {
        files.value = []
        await loadSources()
      }
    } finally {
      if (current(version)) uploading.value = false
    }
  }
  function downloadBlob(blob: Blob, name: string) {
    const url = URL.createObjectURL(blob),
      link = document.createElement('a')
    link.href = url
    link.download = name
    link.click()
    setTimeout(() => URL.revokeObjectURL(url), 1000)
  }
  async function downloadSource() {
    const source = selectedSource.value
    if (source)
      await read(
        'download',
        (signal) => api.sourceFile(source.id, signal),
        (blob) => downloadBlob(blob, source.name),
      )
  }
  async function previewSource() {
    const source = selectedSource.value
    if (!source || !/\.(txt|html|csv)$/i.test(source.name)) return
    await read(
      'source-file',
      async (signal) => (await api.sourceFile(source.id, signal)).slice(0, 65536).text(),
      (text) => {
        if (selectedSource.value?.id === source.id) sourceText.value = text
      },
    )
  }
  async function deleteSelectedSource() {
    const source = selectedSource.value
    if (!source || !canUpload.value || busy.delete) return false
    let deleted = false
    await read(
      'delete',
      () => api.deleteSource(source.id),
      () => {
        deleted = true
        sourceIds.value = sourceIds.value.filter((id) => id !== source.id)
        sources.value = sources.value.filter((item) => item.id !== source.id)
        if (selectedSource.value?.id === source.id) closeSource()
      },
    )
    return deleted
  }
  function discardController() {
    unsubscribeOperation?.()
    unsubscribeOperation = null
    controller?.dispose()
    controller = null
  }
  function connectOperation() {
    discardController()
    const instance = new OperationController()
    controller = instance
    const version = getApiSessionVersion()
    unsubscribeOperation = instance.subscribe((state) => {
      if (controller !== instance || !current(version)) return
      operationState.value = state
      if (state.operation) {
        const index = operations.value.findIndex((item) => item.id === state.operation!.id)
        if (index >= 0) operations.value[index] = state.operation
        else operations.value.unshift(state.operation)
        void loadLogs(state.operation.id)
        if (state.operation.status === 'completed') void loadArtifacts(state.operation.id)
      }
    })
    return instance
  }
  async function selectOperation(id: string) {
    tab.value = 'operations'
    await router.replace({ query: { ...route.query, operation: id } })
  }
  async function loadArtifacts(id: string) {
    await read(
      'artifacts',
      (signal) => api.listArtifacts(id, signal),
      (items) => {
        if (job.value?.id !== id) return
        artifacts.value = items
        if (!items.some((item) => item.id === artifactId.value))
          artifactId.value =
            items.find((item) => item.name === 'manifest.json')?.id || items[0]?.id || ''
      },
    )
  }
  async function loadLogs(id = job.value?.id, fromStart = false) {
    if (!id) return
    await read(
      'logs',
      (signal) => api.operationLogs(id, fromStart ? 0 : logOffset.value, signal),
      (result) => {
        if (job.value?.id !== id) return
        logText.value = ((fromStart ? '' : logText.value) + result.text).slice(-200_000)
        logOffset.value = result.next_offset
      },
    )
  }
  function beginStage(value: KnowledgeStage, inputId = '') {
    stage.value = value
    upstreamId.value = inputId
    profileId.value = ''
    launchError.value = ''
    if (value === 'prepare' && stageProfiles.value.length === 1)
      profileId.value = stageProfiles.value[0]!.id
    launchOpen.value = true
  }
  watch(profile, (value) => {
    Object.keys(parameterValues).forEach((key) => delete parameterValues[key])
    for (const key of value?.parameters ?? []) {
      const initial = value?.parameter_schema?.[key]?.default
      parameterValues[key] = typeof initial === 'boolean' ? initial : String(initial ?? '')
    }
  })
  async function launch() {
    if (
      !canRun.value ||
      !profile.value?.worker_ready ||
      operationState.value.status === 'submitting'
    )
      return
    launchError.value = ''
    if (
      (stage.value === 'prepare' && !sourceIds.value.length) ||
      (stage.value !== 'prepare' && !upstreamId.value)
    ) {
      launchError.value = 'Выберите входные файлы или завершённую операцию.'
      return
    }
    const version = getApiSessionVersion()
    try {
      const parameters = parametersFor(profile.value, parameterValues),
        instance = connectOperation()
      artifacts.value = []
      artifactId.value = ''
      logText.value = ''
      logOffset.value = 0
      const result = await instance.start({
        profile: profile.value.id,
        parameters,
        ...(stage.value === 'prepare'
          ? { source_ids: [...sourceIds.value] }
          : { upstream_id: upstreamId.value }),
      })
      if (!current(version) || controller !== instance) return
      launchOpen.value = false
      tab.value = 'operations'
      if (result) await router.replace({ query: { ...route.query, operation: result.id } })
    } catch (error) {
      if (!current(version)) return
      launchError.value = message(error)
      if (operationState.value.status === 'unknown') {
        launchOpen.value = false
        tab.value = 'operations'
      }
    }
  }
  async function retrySubmit() {
    const instance = controller,
      version = getApiSessionVersion()
    if (!instance || !canRun.value) return
    try {
      const result = await instance.retrySubmit()
      if (result && current(version) && controller === instance) await selectOperation(result.id)
    } catch {
      /* Snapshot и ошибка остаются в контроллере. */
    }
  }
  async function cancel() {
    if (canRun.value) {
      try {
        await controller?.cancel()
      } catch {
        /* Ошибка отмены остаётся в контроллере. */
      }
    }
  }
  async function saveArtifact() {
    const item = artifacts.value.find((entry) => entry.id === artifactId.value),
      id = job.value?.id
    if (item && id)
      await read(
        'download',
        (signal) => api.downloadArtifact(id, item.id, signal),
        (blob) => downloadBlob(blob, item.name.split('/').at(-1)!),
      )
  }
  async function search() {
    if (
      !canSearch.value ||
      busy.search ||
      !query.value.trim() ||
      status.value?.compatible === false
    )
      return
    const count = Number(topK.value)
    if (!Number.isInteger(count) || count < 1 || count > 20) {
      errors.search = new Error('Количество результатов должно быть от 1 до 20.')
      return
    }
    searchResult.value = null
    await read(
      'search',
      (signal) => api.searchKnowledge(query.value.trim(), count, signal),
      (result) => {
        searchResult.value = result
      },
    )
  }
  watch(
    sourceId,
    (id) => {
      selectedSource.value = null
      sourceText.value = null
      errors['source-file'] = null
      requests.get('source')?.abort()
      requests.get('source-file')?.abort()
      if (id)
        void read(
          'source',
          (signal) => api.sourceMetadata(id, signal),
          (value) => {
            if (sourceId.value === id) selectedSource.value = value
          },
        )
    },
    { immediate: true },
  )
  watch(
    operationId,
    (id) => {
      if (!canReadOperations.value || !id || job.value?.id === id) return
      tab.value = 'operations'
      artifacts.value = []
      artifactId.value = ''
      logText.value = ''
      logOffset.value = 0
      void connectOperation()
        .watch(id)
        .catch(() => {
          /* Ошибка доступна в operationState. */
        })
    },
    { immediate: true },
  )
  function reset() {
    requests.forEach((value) => value.abort())
    requests.clear()
    discardController()
    status.value = null
    sources.value = []
    sourceIds.value = []
    selectedSource.value = null
    sourceText.value = null
    sourceCursor.value = ''
    files.value = []
    uploads.value = []
    uploadOpen.value = false
    uploading.value = false
    profiles.value = []
    operations.value = []
    operationCursor.value = null
    artifacts.value = []
    artifactId.value = ''
    logText.value = ''
    logOffset.value = 0
    operationState.value = { status: 'idle', operation: null, request: null, error: null }
    launchOpen.value = false
    upstreamId.value = ''
    profileId.value = ''
    launchError.value = ''
    fileError.value = ''
    searchResult.value = null
    query.value = ''
    tab.value = 'sources'
    for (const object of [parameterValues, errors, busy])
      Object.keys(object).forEach((key) => delete object[key])
  }
  const unsubscribe = subscribeApiSessionReset(reset)
  onScopeDispose(() => {
    disposed = true
    reset()
    unsubscribe()
  })
  return {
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
  }
}
export function message(error: unknown) {
  return error instanceof ApiError
    ? error.message
    : error instanceof Error
      ? error.message
      : 'Не удалось выполнить запрос.'
}
export function requestId(error: unknown) {
  return error instanceof ApiError ? error.requestId : null
}
