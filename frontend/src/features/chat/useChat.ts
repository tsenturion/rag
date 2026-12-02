import { onScopeDispose, ref } from 'vue'
import { useAuthStore } from '../auth/store'
import { ApiError, getApiSessionVersion, subscribeApiSessionReset } from '../../shared/api/client'
import * as requests from './api'
import type { ChatPhase, ChatResponse, ConversationDetail, ConversationSummary } from './types'

/** Архив хранится на сервере; локальные draft/pending данные не переживают смену identity. */
export function useChat() {
  const auth = useAuthStore()
  const conversations = ref<ConversationSummary[]>([])
  const nextCursor = ref<string | null>(null)
  const detail = ref<ConversationDetail | null>(null)
  const loadingList = ref(false)
  const loadingDetail = ref(false)
  const loadingOlder = ref(false)
  const sending = ref(false)
  const error = ref<ApiError | null>(null)
  const notice = ref('')
  const phase = ref<ChatPhase>('idle')
  const requestId = ref<string | null>(null)
  let detailController: AbortController | null = null
  let streamController: AbortController | null = null
  let listController: AbortController | null = null
  let disposed = false

  function current(version: number, controller: AbortController) {
    return !disposed && !controller.signal.aborted && version === getApiSessionVersion()
  }
  function failure(value: unknown): ApiError {
    return value instanceof ApiError
      ? value
      : new ApiError(0, requestId.value, null, { kind: 'network' })
  }
  async function loadList(more = false) {
    listController?.abort()
    const controller = new AbortController()
    listController = controller
    const version = getApiSessionVersion()
    loadingList.value = true
    try {
      const page = await requests.listConversations(
        more ? nextCursor.value : null,
        controller.signal,
      )
      if (!current(version, controller)) return
      conversations.value = more ? [...conversations.value, ...page.items] : page.items
      nextCursor.value = page.next_cursor ?? null
    } catch (caught) {
      if (current(version, controller)) error.value = failure(caught)
    } finally {
      if (listController === controller) loadingList.value = false
    }
  }
  async function createConversation(title?: string) {
    const version = getApiSessionVersion()
    const created = await requests.createConversation(title)
    if (disposed || version !== getApiSessionVersion()) return null
    await loadList()
    return created
  }
  async function openConversation(id: string) {
    streamController?.abort()
    sending.value = false
    detailController?.abort()
    const controller = new AbortController()
    detailController = controller
    const version = getApiSessionVersion()
    detail.value = null
    error.value = null
    notice.value = ''
    phase.value = 'idle'
    requestId.value = null
    loadingDetail.value = true
    try {
      const restored = await requests.getConversation(id, null, controller.signal)
      if (current(version, controller)) detail.value = restored
    } catch (caught) {
      if (current(version, controller)) error.value = failure(caught)
    } finally {
      if (detailController === controller) loadingDetail.value = false
    }
  }
  async function refreshConversation() {
    const selected = detail.value?.conversation.id
    if (!selected) return
    const version = getApiSessionVersion()
    const restored = await requests.getConversation(selected)
    if (
      disposed ||
      version !== getApiSessionVersion() ||
      detail.value?.conversation.id !== selected
    )
      return
    detail.value = restored
    if (!restored.active_turn && !sending.value && ['stopped', 'unknown'].includes(phase.value)) {
      phase.value = 'idle'
      notice.value = 'История обновлена. Сохранённые сообщения показаны ниже.'
    }
    await loadList()
  }
  async function loadOlder() {
    const selected = detail.value
    if (!selected?.next_cursor || loadingOlder.value) return
    const version = getApiSessionVersion()
    loadingOlder.value = true
    try {
      const older = await requests.getConversation(selected.conversation.id, selected.next_cursor)
      if (
        disposed ||
        version !== getApiSessionVersion() ||
        detail.value?.conversation.id !== selected.conversation.id
      )
        return
      const known = new Set(detail.value.messages.map((message) => message.id))
      detail.value.messages = [
        ...older.messages.filter((message) => !known.has(message.id)),
        ...detail.value.messages,
      ]
      detail.value.next_cursor = older.next_cursor ?? null
    } catch (caught) {
      if (
        !disposed &&
        version === getApiSessionVersion() &&
        detail.value?.conversation.id === selected.conversation.id
      )
        error.value = failure(caught)
    } finally {
      if (version === getApiSessionVersion()) loadingOlder.value = false
    }
  }
  async function deleteConversation(id: string) {
    const version = getApiSessionVersion()
    await requests.deleteConversation(id)
    if (disposed || version !== getApiSessionVersion()) return
    if (detail.value?.conversation.id === id) detail.value = null
    await loadList()
  }
  async function sendMessage(text: string) {
    const selected = detail.value
    const message = text.trim()
    if (!selected || !message || sending.value || selected.active_turn) return
    if (!auth.principal?.permissions?.includes('chat:write')) throw new ApiError(403, null)
    const max = auth.config?.limits.request_max_chars ?? 12000
    if (message.length > max) throw new ApiError(413, null)
    const controller = new AbortController()
    streamController = controller
    const version = getApiSessionVersion()
    const id = crypto.randomUUID()
    selected.messages.push({
      id,
      turn_id: id,
      role: 'user',
      content: message,
      created_at: new Date().toISOString(),
      status: 'pending',
      response: null,
      error: null,
    })
    // До started неизвестно, принял ли сервер запрос. Не разрешаем второй POST наугад.
    selected.active_turn = id
    sending.value = true
    phase.value = 'sending'
    requestId.value = null
    error.value = null
    notice.value = ''
    let complete: ChatResponse | null = null
    try {
      complete = await requests.streamChat(
        {
          user_id: auth.principal.subject,
          session_id: selected.conversation.id,
          message_id: id,
          message,
        },
        {
          started(value) {
            if (current(version, controller)) {
              requestId.value = value
              phase.value = 'started'
              selected.active_turn = id
            }
          },
          result(value) {
            if (current(version, controller)) {
              requestId.value = value.request_id
              phase.value = 'completed'
              selected.active_turn = null
              const question = selected.messages.find((item) => item.id === id)
              if (question) question.status = 'completed'
              selected.messages.push({
                id: crypto.randomUUID(),
                turn_id: id,
                role: 'assistant',
                content: value.answer,
                created_at: new Date().toISOString(),
                status: 'completed',
                response: value,
                error: null,
              })
            }
          },
        },
        controller.signal,
      )
      if (
        !current(version, controller) ||
        detail.value?.conversation.id !== selected.conversation.id
      )
        return
      selected.active_turn = null
      const canonical = await requests.getConversation(selected.conversation.id)
      if (current(version, controller)) detail.value = canonical
      await loadList()
    } catch (caught) {
      if (
        disposed ||
        version !== getApiSessionVersion() ||
        detail.value?.conversation.id !== selected.conversation.id
      )
        return
      if (controller.signal.aborted) return
      error.value = failure(caught)
      phase.value = complete ? 'completed' : error.value.kind === 'http' ? 'failed' : 'unknown'
      if (error.value.kind === 'http' && error.value.status < 500 && !requestId.value) {
        selected.active_turn = null
        const rejected = selected.messages.find((item) => item.id === id)
        if (rejected) {
          rejected.status = 'failed'
          rejected.error = error.value.message
        }
      }
      notice.value =
        'Не отправляйте сообщение повторно автоматически. Обновите историю и проверьте сохранённый результат.'
    } finally {
      if (streamController === controller) sending.value = false
    }
  }
  function stopWaiting() {
    if (!sending.value) return
    streamController?.abort()
    sending.value = false
    phase.value = 'stopped'
    notice.value =
      'Ожидание прекращено. Это не подтверждает отмену серверного запроса: он мог продолжить работу. Проверьте историю перед новой отправкой.'
  }
  function clear() {
    listController?.abort()
    detailController?.abort()
    streamController?.abort()
    conversations.value = []
    detail.value = null
    nextCursor.value = null
    error.value = null
    notice.value = ''
    phase.value = 'idle'
    requestId.value = null
    sending.value = false
    loadingList.value = false
    loadingDetail.value = false
    loadingOlder.value = false
  }
  const unsubscribe = subscribeApiSessionReset(clear)
  onScopeDispose(() => {
    disposed = true
    clear()
    unsubscribe()
  })
  return {
    conversations,
    nextCursor,
    detail,
    loadingList,
    loadingDetail,
    loadingOlder,
    sending,
    error,
    phase,
    requestId,
    notice,
    loadList,
    createConversation,
    openConversation,
    loadOlder,
    deleteConversation,
    sendMessage,
    stopWaiting,
    refreshConversation,
    loadReview: (id: string) => {
      if (!detail.value) throw new ApiError(404, null)
      return requests.getConversationReview(detail.value.conversation.id, id)
    },
  }
}
