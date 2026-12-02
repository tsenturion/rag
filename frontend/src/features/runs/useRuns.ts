import { computed, onScopeDispose, reactive, ref, shallowRef, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { useAuthStore } from '../auth/store'
import { ApiError, getApiSessionVersion, subscribeApiSessionReset } from '../../shared/api/client'
import {
  listOperationProfiles,
  listOperations,
  getOperation as operationsGet,
  type OperationProfile,
  type OperationRecord,
} from '../operations/api'
import { OperationController, type OperationClientState } from '../operations/controller'
import { operationLogs } from '../knowledge/api'
import * as api from './api'

export function useRuns() {
  const auth = useAuthStore(),
    route = useRoute(),
    router = useRouter()
  const permitted = (permission: string) =>
    auth.principal?.permissions?.includes(permission) ?? false
  const canOperate = computed(() => permitted('operation:read'))
  const canLaunch = computed(
    () =>
      permitted('operation:read') && permitted('chat:write') && auth.config?.features.operations,
  )
  const profiles = ref<OperationProfile[]>([]),
    operations = ref<OperationRecord[]>([]),
    history = ref<api.MultiAgentResponse[]>([])
  const operationCursor = ref<string | null>(null),
    historyCursor = ref<string | null>(null)
  const run = ref<api.MultiAgentResponse | null>(null),
    comparison = ref<api.ComparisonReport | null>(null)
  const mode = ref<'multi-agent' | 'agent-compare'>('multi-agent'),
    profileId = ref(''),
    message = ref(''),
    launchOpen = ref(false)
  const state = shallowRef<OperationClientState>({
    status: 'idle',
    operation: null,
    request: null,
    error: null,
  })
  const log = ref(''),
    logOffset = ref(0),
    busy = reactive<Record<string, boolean>>({}),
    errors = reactive<Record<string, unknown>>({})
  const stageProfiles = computed(() =>
    profiles.value.filter((profile) => profile.kind === mode.value),
  )
  const selectedProfile = computed(() =>
    profiles.value.find((profile) => profile.id === profileId.value),
  )
  const operationId = computed(() =>
    typeof route.query.operation === 'string' ? route.query.operation : '',
  )
  const runId = computed(() => (typeof route.query.run === 'string' ? route.query.run : ''))
  const channels = new Map<string, AbortController>()
  let disposed = false,
    controller: OperationController | null = null,
    unsubscribeController: (() => void) | null = null
  const current = (version: number) => !disposed && version === getApiSessionVersion()
  async function read<T>(
    key: string,
    request: (signal: AbortSignal) => Promise<T>,
    apply: (value: T) => void,
  ) {
    channels.get(key)?.abort()
    const abort = new AbortController(),
      version = getApiSessionVersion()
    channels.set(key, abort)
    busy[key] = true
    errors[key] = null
    try {
      const value = await request(abort.signal)
      if (current(version) && channels.get(key) === abort && !abort.signal.aborted) apply(value)
    } catch (error) {
      if (current(version) && channels.get(key) === abort && !abort.signal.aborted)
        errors[key] = error
    } finally {
      if (current(version) && channels.get(key) === abort) {
        busy[key] = false
        channels.delete(key)
      }
    }
  }
  async function loadOperations(append = false) {
    if (!canOperate.value) return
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
        const allowed = new Set(profiles.value.map((profile) => profile.id))
        operations.value = [
          ...(append ? operations.value : []),
          ...page.items.filter((item) => allowed.has(item.profile) && !known.has(item.id)),
        ]
        operationCursor.value = page.next_cursor ?? null
      },
    )
  }
  async function loadHistory(append = false) {
    await read(
      'history',
      (signal) => api.listRuns(append ? historyCursor.value || '' : '', signal),
      (page) => {
        const known = new Set(append ? history.value.map((item) => item.run_id) : [])
        history.value = [
          ...(append ? history.value : []),
          ...page.items.filter((item) => !known.has(item.run_id)),
        ]
        historyCursor.value = page.next_cursor ?? null
      },
    )
  }
  async function refresh() {
    const version = getApiSessionVersion()
    await Promise.all([
      loadHistory(),
      canOperate.value
        ? read('profiles', listOperationProfiles, (items) => {
            profiles.value = items.filter((item) =>
              ['multi-agent', 'agent-compare'].includes(item.kind),
            )
          })
        : Promise.resolve(),
    ])
    if (current(version)) await loadOperations()
  }
  function discard() {
    unsubscribeController?.()
    unsubscribeController = null
    controller?.dispose()
    controller = null
  }
  function clearResult() {
    channels.get('result')?.abort()
    channels.get('logs')?.abort()
    run.value = null
    comparison.value = null
    log.value = ''
    logOffset.value = 0
    errors.result = null
    errors.logs = null
  }
  async function loadResult(id = state.value.operation?.id) {
    if (!id) return
    await read(
      'result',
      (signal) => api.getAgentResult(id, signal),
      (value) => {
        if (state.value.operation?.id !== id) return
        run.value = value.result ?? null
        comparison.value = value.comparison ?? null
      },
    )
  }
  async function loadLogs(id = state.value.operation?.id) {
    if (!id) return
    await read(
      'logs',
      (signal) => operationLogs(id, logOffset.value, signal),
      (value) => {
        if (state.value.operation?.id === id) {
          log.value = (log.value + value.text).slice(-200_000)
          logOffset.value = value.next_offset
        }
      },
    )
  }
  function connect() {
    discard()
    clearResult()
    const instance = new OperationController({
        transport: {
          submit: api.submitAgentOperation,
          get: operationsGet,
          cancel: api.cancelAgentOperation,
        },
      }),
      version = getApiSessionVersion()
    controller = instance
    unsubscribeController = instance.subscribe((value) => {
      if (!current(version) || instance !== controller) return
      state.value = value
      const operation = value.operation
      if (!operation) return
      const index = operations.value.findIndex((item) => item.id === operation.id)
      if (index < 0) operations.value.unshift(operation)
      else operations.value[index] = operation
      void loadLogs(operation.id)
      if (['completed', 'failed'].includes(operation.status)) void loadResult(operation.id)
    })
    return instance
  }
  function begin(value: typeof mode.value) {
    mode.value = value
    profileId.value = ''
    launchOpen.value = true
    errors.launch = null
  }
  async function selectOperation(id: string) {
    await router.replace({ query: { operation: id } })
  }
  async function selectRun(id: string) {
    await router.replace({ query: { run: id } })
  }
  async function launch() {
    if (!canLaunch.value || !selectedProfile.value?.worker_ready || busy.launch) return
    if (
      !message.value.trim() ||
      message.value.length > (auth.config?.limits.request_max_chars ?? 0)
    ) {
      errors.launch = new Error('Проверьте текст задачи и допустимую длину.')
      return
    }
    const version = getApiSessionVersion(),
      instance = connect()
    busy.launch = true
    try {
      const record = await instance.start({
        profile: profileId.value,
        message: message.value.trim(),
      })
      if (!current(version) || instance !== controller) return
      launchOpen.value = false
      if (record) await selectOperation(record.id)
    } catch (error) {
      if (current(version)) {
        errors.launch = error
        if (state.value.status === 'unknown') launchOpen.value = false
      }
    } finally {
      if (current(version)) busy.launch = false
    }
  }
  async function retry() {
    const version = getApiSessionVersion(),
      instance = controller
    try {
      const record = await instance?.retrySubmit()
      if (record && current(version) && controller === instance) await selectOperation(record.id)
    } catch {
      /* Неопределённый submit сохраняет прежний ключ в контроллере. */
    }
  }
  async function cancel() {
    try {
      await controller?.cancel()
    } catch {
      /* Ошибка отображается в state. */
    }
  }
  watch(
    operationId,
    (id) => {
      if (!id || !canOperate.value || state.value.operation?.id === id) return
      void connect()
        .watch(id)
        .catch(() => {
          /* Контроллер сохраняет ошибку чтения. */
        })
    },
    { immediate: true },
  )
  watch(
    runId,
    (id) => {
      if (!id) return
      discard()
      clearResult()
      state.value = { status: 'idle', operation: null, request: null, error: null }
      void read(
        'result',
        (signal) => api.getRun(id, signal),
        (value) => {
          if (runId.value === id) run.value = value
        },
      )
    },
    { immediate: true },
  )
  function reset() {
    channels.forEach((channel) => channel.abort())
    channels.clear()
    discard()
    clearResult()
    profiles.value = []
    operations.value = []
    history.value = []
    operationCursor.value = null
    historyCursor.value = null
    launchOpen.value = false
    profileId.value = ''
    message.value = ''
    mode.value = 'multi-agent'
    state.value = { status: 'idle', operation: null, request: null, error: null }
    for (const object of [busy, errors]) Object.keys(object).forEach((key) => delete object[key])
  }
  const unsubscribe = subscribeApiSessionReset(reset)
  onScopeDispose(() => {
    disposed = true
    reset()
    unsubscribe()
  })
  return {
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
  }
}
export function errorText(error: unknown) {
  return error instanceof Error ? error.message : 'Не удалось выполнить запрос.'
}
export function errorRequestId(error: unknown) {
  return error instanceof ApiError ? error.requestId : null
}
