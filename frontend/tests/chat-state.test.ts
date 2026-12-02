import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { effectScope } from 'vue'
import { useChat } from '../src/features/chat/useChat'
import * as requests from '../src/features/chat/api'
import type { ConversationDetail, ChatResponse } from '../src/features/chat/types'
import { resetApiSession } from '../src/shared/api/client'

vi.mock('../src/features/chat/api')
vi.mock('../src/features/auth/store', () => ({
  useAuthStore: () => ({
    principal: { subject: 'alice', permissions: ['chat:write'] },
    config: { limits: { request_max_chars: 1000 } },
  }),
}))
const roomId = '11111111-1111-4111-8111-111111111111'
function room(id = roomId): ConversationDetail {
  return {
    conversation: {
      id,
      user_id: 'alice',
      title: 'Диалог',
      message_count: 0,
      preview: '',
      created_at: '2026-10-08T10:00:00Z',
      updated_at: '2026-10-08T10:00:00Z',
    },
    messages: [],
    active_turn: null,
    next_cursor: null,
  }
}
function setup() {
  const scope = effectScope()
  const chat = scope.run(() => useChat())!
  return { scope, chat }
}
const completed: ChatResponse = {
  guardrail_action: 'allow',
  answer: 'Готовый ответ',
  user_id: 'alice',
  session_id: roomId,
  request_id: 'request-chat',
  duration_ms: 10,
}

describe('история и ожидание ответа', () => {
  beforeEach(() => {
    vi.mocked(requests.getConversation).mockImplementation(async (id) => room(id))
    vi.mocked(requests.listConversations).mockResolvedValue({ items: [], next_cursor: null })
  })
  afterEach(() => {
    resetApiSession()
    vi.resetAllMocks()
  })

  it('восстанавливает серверную историю и оставляет готовый ответ при сбое последующего GET', async () => {
    const { chat, scope } = setup()
    await chat.openConversation(roomId)
    vi.mocked(requests.streamChat).mockImplementation(async (_, callbacks) => {
      callbacks.started('request-chat')
      callbacks.result(completed)
      return completed
    })
    vi.mocked(requests.getConversation).mockRejectedValueOnce(new TypeError('network'))
    await chat.sendMessage('Вопрос')
    expect(chat.phase.value).toBe('completed')
    expect(chat.detail.value?.messages.at(-1)?.response).toEqual(completed)
    expect(requests.streamChat).toHaveBeenCalledOnce()
    scope.stop()
  })

  it('прекращение ожидания до started не объявляет отмену и блокирует новую отправку до проверки истории', async () => {
    const { chat, scope } = setup()
    await chat.openConversation(roomId)
    vi.mocked(requests.streamChat).mockImplementation(
      (_, __, signal) =>
        new Promise((_, reject) => {
          signal.addEventListener(
            'abort',
            () => reject(new DOMException('Aborted', 'AbortError')),
            { once: true },
          )
        }),
    )
    const pending = chat.sendMessage('Вопрос')
    chat.stopWaiting()
    await pending
    expect(chat.phase.value).toBe('stopped')
    expect(chat.notice.value).toContain('не подтверждает отмену')
    expect(chat.detail.value?.active_turn).toBeTruthy()
    await chat.sendMessage('Повтор')
    expect(requests.streamChat).toHaveBeenCalledOnce()
    await chat.refreshConversation()
    expect(chat.detail.value?.active_turn).toBeNull()
    expect(chat.phase.value).toBe('idle')
    scope.stop()
  })

  it('поздний ответ старого аккаунта не восстанавливает очищенный чат', async () => {
    const { chat, scope } = setup()
    let resolve!: (value: ConversationDetail) => void
    vi.mocked(requests.getConversation).mockReturnValueOnce(
      new Promise((done) => {
        resolve = done
      }),
    )
    const pending = chat.openConversation(roomId)
    resetApiSession()
    resolve(room())
    await pending
    expect(chat.detail.value).toBeNull()
    expect(chat.conversations.value).toEqual([])
    scope.stop()
  })

  it('другой диалог не получает запоздалую ошибку загрузки старых сообщений', async () => {
    const { chat, scope } = setup()
    await chat.openConversation(roomId)
    chat.detail.value!.next_cursor = 'older-message'
    let reject!: (reason: unknown) => void
    vi.mocked(requests.getConversation).mockReturnValueOnce(
      new Promise((_, fail) => {
        reject = fail
      }),
    )
    const pending = chat.loadOlder()
    await chat.openConversation('22222222-2222-4222-8222-222222222222')
    reject(new TypeError('network'))
    await pending
    expect(chat.error.value).toBeNull()
    scope.stop()
  })
})
