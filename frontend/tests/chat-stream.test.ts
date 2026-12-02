import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { streamChat } from '../src/features/chat/api'
import { resetApiSession } from '../src/shared/api/client'

const input = {
  user_id: 'alice',
  session_id: '11111111-1111-4111-8111-111111111111',
  message_id: '22222222-2222-4222-8222-222222222222',
  message: 'Проверь заявку',
}
const response = {
  user_id: input.user_id,
  session_id: input.session_id,
  request_id: 'request-chat',
  answer: 'Готово: заявка проверена.',
  duration_ms: 23,
}
const event = (name: string, data: unknown) =>
  `event: ${name}\r\ndata: ${JSON.stringify(data)}\r\n\r\n`

function sse(text: string, byteChunks = 1) {
  const bytes = new TextEncoder().encode(text)
  return new Response(
    new ReadableStream<Uint8Array>({
      start(controller) {
        for (let index = 0; index < bytes.length; index += byteChunks)
          controller.enqueue(bytes.slice(index, index + byteChunks))
        controller.close()
      },
    }),
    { headers: { 'Content-Type': 'text/event-stream', 'X-Request-ID': 'request-chat' } },
  )
}

describe('контракт SSE чата', () => {
  beforeEach(() => vi.stubGlobal('fetch', vi.fn()))
  afterEach(() => {
    resetApiSession()
    vi.unstubAllGlobals()
    vi.restoreAllMocks()
  })

  it('собирает кириллицу и CRLF из отдельных байтов без фиктивных токенов', async () => {
    vi.mocked(fetch).mockResolvedValue(
      sse(event('started', { request_id: 'request-chat' }) + event('result', response)),
    )
    const started = vi.fn()
    const result = vi.fn()
    await expect(
      streamChat(input, { started, result }, new AbortController().signal),
    ).resolves.toEqual(response)
    expect(started).toHaveBeenCalledExactlyOnceWith('request-chat')
    expect(result).toHaveBeenCalledExactlyOnceWith(response)
    expect(started.mock.invocationCallOrder[0]).toBeLessThan(result.mock.invocationCallOrder[0]!)
    expect(fetch).toHaveBeenCalledOnce()
    expect(await (vi.mocked(fetch).mock.calls[0]![0] as Request).json()).toEqual(input)
  })

  it('started без result не выдаёт успешно полученный ответ', async () => {
    vi.mocked(fetch).mockResolvedValue(sse(event('started', { request_id: 'request-chat' })))
    const result = vi.fn()
    await expect(
      streamChat(input, { started: vi.fn(), result }, new AbortController().signal),
    ).rejects.toMatchObject({ kind: 'invalid_response' })
    expect(result).not.toHaveBeenCalled()
  })

  it('ошибка выполнения сохраняет request_id, но не раскрывает текст провайдера', async () => {
    vi.mocked(fetch).mockResolvedValue(
      sse(
        event('error', { request_id: 'request-failed', message: 'C:\\private\\token-cache.json' }),
      ),
    )
    await expect(
      streamChat(input, { started: vi.fn(), result: vi.fn() }, new AbortController().signal),
    ).rejects.toMatchObject({
      status: 500,
      requestId: 'request-failed',
      code: 'stream_execution_failed',
    })
    expect(fetch).toHaveBeenCalledOnce()
  })

  it.each([401, 409, 429, 503])('не повторяет платный POST при HTTP %s', async (status) => {
    vi.mocked(fetch).mockResolvedValue(Response.json({ message: 'private' }, { status }))
    await expect(
      streamChat(input, { started: vi.fn(), result: vi.fn() }, new AbortController().signal),
    ).rejects.toMatchObject({ status })
    expect(fetch).toHaveBeenCalledOnce()
  })

  it('не принимает результат другого диалога', async () => {
    vi.mocked(fetch).mockResolvedValue(sse(event('result', { ...response, session_id: 'foreign' })))
    const result = vi.fn()
    await expect(
      streamChat(input, { started: vi.fn(), result }, new AbortController().signal),
    ).rejects.toMatchObject({ kind: 'invalid_response' })
    expect(result).not.toHaveBeenCalled()
  })
})
