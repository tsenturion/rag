import { onScopeDispose, ref } from 'vue'
import { ApiError, getApiSessionVersion, subscribeApiSessionReset } from '../../shared/api/client'
import * as requests from './api'
import type { MemoryContext, MemoryFilters, MemoryRecord } from './api'

/** Независимые запросы списка, карточки и контекста не возвращают данные прежней identity. */
export function useMemory() {
  const records = ref<MemoryRecord[]>([])
  const selected = ref<MemoryRecord | null>(null)
  const nextCursor = ref<string | null>(null)
  const context = ref<MemoryContext | null>(null)
  const loading = ref(false)
  const loadingDetail = ref(false)
  const loadingContext = ref(false)
  const error = ref<ApiError | null>(null)
  const contextError = ref<ApiError | null>(null)
  let listController: AbortController | null = null
  let detailController: AbortController | null = null
  let contextController: AbortController | null = null
  let disposed = false
  let applied: MemoryFilters = { scope: 'all', sessionId: '', type: '' }

  const current = (version: number, controller: AbortController) =>
    !disposed && !controller.signal.aborted && version === getApiSessionVersion()
  const failure = (caught: unknown) =>
    caught instanceof ApiError ? caught : new ApiError(0, null, null, { kind: 'network' })

  async function load(filters = applied, more = false) {
    listController?.abort()
    const controller = new AbortController()
    listController = controller
    const version = getApiSessionVersion()
    applied = { ...filters }
    loading.value = true
    error.value = null
    if (!more) {
      records.value = []
      nextCursor.value = null
    }
    try {
      const page = await requests.listMemories(
        applied,
        more ? nextCursor.value : null,
        controller.signal,
      )
      if (!current(version, controller)) return
      const known = new Set(records.value.map((item) => item.id))
      records.value = more
        ? [...records.value, ...page.items.filter((item) => !known.has(item.id))]
        : page.items
      nextCursor.value = page.next_cursor ?? null
    } catch (caught) {
      if (current(version, controller)) error.value = failure(caught)
    } finally {
      if (listController === controller) loading.value = false
    }
  }
  async function open(id: string) {
    detailController?.abort()
    const controller = new AbortController()
    detailController = controller
    const version = getApiSessionVersion()
    loadingDetail.value = true
    selected.value = null
    error.value = null
    try {
      const record = await requests.getMemory(id, controller.signal)
      if (current(version, controller)) selected.value = record
    } catch (caught) {
      if (current(version, controller)) error.value = failure(caught)
    } finally {
      if (detailController === controller) loadingDetail.value = false
    }
  }
  async function loadContext(sessionId: string) {
    contextController?.abort()
    const controller = new AbortController()
    contextController = controller
    const version = getApiSessionVersion()
    context.value = null
    contextError.value = null
    loadingContext.value = true
    try {
      const restored = await requests.getContext(sessionId, controller.signal)
      if (current(version, controller)) context.value = restored
    } catch (caught) {
      if (current(version, controller)) contextError.value = failure(caught)
    } finally {
      if (contextController === controller) loadingContext.value = false
    }
  }
  function close() {
    detailController?.abort()
    selected.value = null
    loadingDetail.value = false
  }
  function clear() {
    listController?.abort()
    detailController?.abort()
    contextController?.abort()
    applied = { scope: 'all', sessionId: '', type: '' }
    records.value = []
    selected.value = null
    context.value = null
    nextCursor.value = null
    error.value = null
    contextError.value = null
    loading.value = false
    loadingDetail.value = false
    loadingContext.value = false
  }
  const unsubscribe = subscribeApiSessionReset(clear)
  onScopeDispose(() => {
    disposed = true
    clear()
    unsubscribe()
  })
  return {
    records,
    selected,
    context,
    nextCursor,
    loading,
    loadingDetail,
    loadingContext,
    error,
    contextError,
    load,
    open,
    close,
    loadContext,
  }
}
