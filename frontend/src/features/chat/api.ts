import { createParser } from 'eventsource-parser'
import { api, ApiError, createApiClient, unwrap } from '../../shared/api/client'
import { safeRequestId } from '../../shared/api/errors'
import type {
  ChatResponse,
  ConversationDetail,
  ConversationPage,
  ConversationReviewStatus,
} from './types'

// Сервер выполняет LLM/tool chain целиком; короткий REST deadline здесь не подходит.
const streamClient = createApiClient({ timeoutMs: 300_000, maxReadRetries: 0 })

export async function listConversations(
  cursor?: string | null,
  signal?: AbortSignal,
): Promise<ConversationPage> {
  return unwrap(
    await api.GET('/v1/conversations', {
      params: { query: { limit: 30, ...(cursor ? { cursor } : {}) } },
      ...(signal ? { signal } : {}),
    }),
  )
}

export async function createConversation(title = 'Новый диалог', signal?: AbortSignal) {
  return unwrap(
    await api.POST('/v1/conversations', { body: { title }, ...(signal ? { signal } : {}) }),
  )
}

export async function getConversation(
  id: string,
  cursor?: string | null,
  signal?: AbortSignal,
): Promise<ConversationDetail> {
  return unwrap(
    await api.GET('/v1/conversations/{conversation_id}', {
      params: {
        path: { conversation_id: id },
        query: { limit: 100, ...(cursor ? { cursor } : {}) },
      },
      ...(signal ? { signal } : {}),
    }),
  )
}

export async function deleteConversation(id: string, signal?: AbortSignal) {
  return unwrap(
    await api.DELETE('/v1/conversations/{conversation_id}', {
      params: { path: { conversation_id: id } },
      ...(signal ? { signal } : {}),
    }),
  )
}

export async function getConversationReview(
  conversationId: string,
  reviewId: string,
  signal?: AbortSignal,
): Promise<ConversationReviewStatus> {
  return unwrap(
    await api.GET('/v1/conversations/{conversation_id}/reviews/{review_id}', {
      params: { path: { conversation_id: conversationId, review_id: reviewId } },
      ...(signal ? { signal } : {}),
    }),
  )
}

export interface ChatSubmission {
  user_id: string
  session_id: string
  message_id: string
  message: string
}
export interface ChatStreamCallbacks {
  started(requestId: string): void
  result(response: ChatResponse): void
}

/** Разбирает протокол через eventsource-parser, не превращая started в токены ответа. */
export async function streamChat(
  input: ChatSubmission,
  callbacks: ChatStreamCallbacks,
  signal: AbortSignal,
): Promise<ChatResponse> {
  const result = await streamClient.POST('/v1/chat/stream', {
    body: input,
    parseAs: 'stream',
    signal,
  })
  const body = unwrap(result)
  const fallbackId = safeRequestId(result.response.headers.get('X-Request-ID'))
  if (!body || !result.response.headers.get('Content-Type')?.includes('text/event-stream'))
    throw new ApiError(0, fallbackId, null, { kind: 'invalid_response' })
  let completed: ChatResponse | null = null
  let streamError: ApiError | null = null
  let buffered = 0
  const parser = createParser({
    onEvent(event) {
      if (completed || !['started', 'result', 'error'].includes(event.event ?? '')) return
      let payload: unknown
      try {
        payload = JSON.parse(event.data)
      } catch {
        streamError = new ApiError(0, fallbackId, null, { kind: 'invalid_response' })
        return
      }
      if (!payload || typeof payload !== 'object') {
        streamError = new ApiError(0, fallbackId, null, { kind: 'invalid_response' })
        return
      }
      const value = payload as Record<string, unknown>
      if (event.event === 'started') {
        const id = safeRequestId(value.request_id)
        if (!id) streamError = new ApiError(0, fallbackId, null, { kind: 'invalid_response' })
        else callbacks.started(id)
      } else if (event.event === 'result') {
        if (
          typeof value.answer !== 'string' ||
          value.user_id !== input.user_id ||
          value.session_id !== input.session_id ||
          typeof value.duration_ms !== 'number' ||
          !safeRequestId(value.request_id)
        ) {
          streamError = new ApiError(0, fallbackId, null, { kind: 'invalid_response' })
          return
        }
        completed = value as ChatResponse
        callbacks.result(completed)
      } else if (event.event === 'error') {
        // Текст провайдера не исполняется и не копируется в уведомление браузера.
        streamError = new ApiError(500, safeRequestId(value.request_id) || fallbackId, null, {
          code: 'stream_execution_failed',
        })
      }
    },
    onError() {
      streamError = new ApiError(0, fallbackId, null, { kind: 'invalid_response' })
    },
  })
  const reader = body.getReader()
  const decoder = new TextDecoder('utf-8', { fatal: true })
  try {
    while (!completed && !streamError) {
      const chunk = await reader.read()
      if (chunk.done) break
      buffered += chunk.value.byteLength
      // Защита от бесконечного SSE event без разделителя и раздувания trace в браузере.
      if (buffered > 8 * 1024 * 1024)
        throw new ApiError(0, fallbackId, null, { kind: 'invalid_response' })
      parser.feed(decoder.decode(chunk.value, { stream: true }))
    }
    if (streamError) throw streamError
    if (!completed) throw new ApiError(0, fallbackId, null, { kind: 'invalid_response' })
    return completed
  } catch (error) {
    if (error instanceof ApiError) throw error
    throw new ApiError(0, fallbackId, null, { kind: signal.aborted ? 'cancelled' : 'network' })
  } finally {
    await reader.cancel().catch(() => undefined)
    reader.releaseLock()
    parser.reset()
  }
}
