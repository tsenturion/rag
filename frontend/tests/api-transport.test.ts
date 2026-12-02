import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import {
  ApiError,
  createApiClient,
  parseRetryAfter,
  resetApiSession,
  setApiDiagnosticHandler,
  setUnauthorizedHandler,
  unwrap,
} from '../src/shared/api/client'

describe('общий транспорт API', () => {
  beforeEach(() => {
    vi.stubGlobal('fetch', vi.fn())
    setUnauthorizedHandler(null)
    setApiDiagnosticHandler(null)
  })
  afterEach(() => {
    resetApiSession()
    vi.useRealTimers()
    vi.unstubAllGlobals()
    vi.restoreAllMocks()
    setUnauthorizedHandler(null)
    setApiDiagnosticHandler(null)
  })

  it('повторяет временно неудачное чтение с одним корреляционным UUID', async () => {
    vi.mocked(fetch)
      .mockResolvedValueOnce(new Response(null, { status: 503 }))
      .mockRejectedValueOnce(new TypeError('private proxy details'))
      .mockResolvedValueOnce(Response.json({ api_version: 'v1' }))
    const client = createApiClient({ retryBaseMs: 0 })

    expect(unwrap(await client.GET('/v1/app/config'))).toEqual({ api_version: 'v1' })
    const requests = vi.mocked(fetch).mock.calls.map(([request]) => request as Request)
    expect(requests).toHaveLength(3)
    const ids = requests.map((request) => request.headers.get('X-Request-ID'))
    expect(new Set(ids).size).toBe(1)
    expect(ids[0]).toMatch(/^[a-f0-9-]{36}$/)
    expect(requests[0]?.credentials).toBe('include')
  })

  it.each(['POST', 'DELETE'] as const)('не повторяет %s после сетевой ошибки', async (method) => {
    vi.mocked(fetch).mockRejectedValue(new TypeError('private-key from proxy'))
    const client = createApiClient({ retryBaseMs: 0 })
    const request =
      method === 'POST'
        ? client.POST('/v1/auth/logout')
        : client.DELETE('/v1/operations/{operation_id}', {
            params: { path: { operation_id: 'job' } },
          })
    await expect(request).rejects.toMatchObject({ kind: 'network', status: 0 })
    expect(fetch).toHaveBeenCalledOnce()
  })

  it('не уменьшает длинный Retry-After и отдаёт UI ограничение 429', async () => {
    vi.mocked(fetch).mockResolvedValue(
      Response.json(
        { message: 'private' },
        {
          status: 429,
          headers: { 'Retry-After': '10', 'X-Request-ID': 'request-42' },
        },
      ),
    )
    const client = createApiClient({ retryBaseMs: 0, maxRetryDelayMs: 3000 })
    const result = await client.GET('/v1/auth/me')
    expect(() => unwrap(result)).toThrowError(
      expect.objectContaining({
        status: 429,
        requestId: 'request-42',
        retryAfterMs: 10_000,
      }),
    )
    expect(fetch).toHaveBeenCalledOnce()
  })

  it('не маскирует полученную 503 таймаутом, если Retry-After не помещается в deadline', async () => {
    vi.mocked(fetch).mockResolvedValue(
      new Response(null, { status: 503, headers: { 'Retry-After': '1' } }),
    )
    const result = await createApiClient({ timeoutMs: 50 }).GET('/v1/app/config')
    expect(() => unwrap(result)).toThrowError(
      expect.objectContaining({ status: 503, retryAfterMs: 1000 }),
    )
    expect(fetch).toHaveBeenCalledOnce()
  })

  it('учитывает короткий Retry-After перед безопасным повтором', async () => {
    vi.useFakeTimers()
    vi.mocked(fetch)
      .mockResolvedValueOnce(new Response(null, { status: 503, headers: { 'Retry-After': '1' } }))
      .mockResolvedValueOnce(Response.json({ ready: true }))
    const pending = createApiClient().GET('/v1/app/config')
    await vi.advanceTimersByTimeAsync(999)
    expect(fetch).toHaveBeenCalledOnce()
    await vi.advanceTimersByTimeAsync(1)
    await expect(pending).resolves.toMatchObject({ data: { ready: true } })
    expect(fetch).toHaveBeenCalledTimes(2)
  })

  it.each([401, 403, 422])('не повторяет постоянную HTTP-ошибку %s', async (status) => {
    vi.mocked(fetch).mockResolvedValue(new Response(null, { status }))
    const result = await createApiClient({ retryBaseMs: 0 }).GET('/v1/auth/me')
    expect(() => unwrap(result)).toThrowError(expect.objectContaining({ status }))
    expect(fetch).toHaveBeenCalledOnce()
  })

  it('не сбрасывает сессию после отказа в приёме браузерной телеметрии', async () => {
    vi.mocked(fetch).mockImplementation(async () => new Response(null, { status: 401 }))
    const unauthorized = vi.fn()
    setUnauthorizedHandler(unauthorized)
    const client = createApiClient()

    await client.POST('/v1/telemetry/browser', {
      body: { category: 'vue_error', route: 'knowledge' },
    })
    expect(unauthorized).not.toHaveBeenCalled()
    await client.GET('/v1/auth/me')
    expect(unauthorized).toHaveBeenCalledOnce()
  })

  it('ограничивает число чтений даже при непрерывных 503', async () => {
    vi.mocked(fetch).mockImplementation(async () => new Response(null, { status: 503 }))
    const result = await createApiClient({ retryBaseMs: 0 }).GET('/v1/app/config')
    expect(() => unwrap(result)).toThrowError(expect.objectContaining({ status: 503 }))
    expect(fetch).toHaveBeenCalledTimes(3)
  })

  it('deadline прекращает ожидание fetch, даже если реализация игнорирует abort', async () => {
    vi.useFakeTimers()
    vi.mocked(fetch).mockImplementation(() => new Promise(() => {}))
    const pending = createApiClient({ timeoutMs: 50 }).GET('/v1/app/config')
    const assertion = expect(pending).rejects.toMatchObject({ kind: 'timeout', status: 0 })
    await vi.advanceTimersByTimeAsync(50)
    await assertion
    expect((vi.mocked(fetch).mock.calls[0]?.[0] as Request).signal.aborted).toBe(true)
    expect(vi.getTimerCount()).toBe(0)
  })

  it('deadline действует при зависшем чтении JSON после получения headers', async () => {
    vi.useFakeTimers()
    const body = new ReadableStream<Uint8Array>({ start() {} })
    vi.mocked(fetch).mockResolvedValue(
      new Response(body, { headers: { 'Content-Type': 'application/json' } }),
    )
    const pending = createApiClient({ timeoutMs: 50 }).GET('/v1/app/config')
    const assertion = expect(pending).rejects.toMatchObject({ kind: 'timeout' })
    await vi.advanceTimersByTimeAsync(50)
    await assertion
  })

  it('отмена вызывающим кодом не повторяется и отличается от сетевого сбоя', async () => {
    vi.mocked(fetch).mockImplementation(() => new Promise(() => {}))
    const controller = new AbortController()
    const pending = createApiClient().GET('/v1/app/config', { signal: controller.signal })
    const assertion = expect(pending).rejects.toMatchObject({ kind: 'cancelled' })
    await Promise.resolve()
    controller.abort()
    await assertion
    expect(fetch).toHaveBeenCalledOnce()
  })

  it('старый ответ 401 не отзывает уже новую сессию', async () => {
    let resolve!: (value: Response) => void
    vi.mocked(fetch).mockImplementation(
      () =>
        new Promise((done) => {
          resolve = done
        }),
    )
    const expired = vi.fn()
    setUnauthorizedHandler(expired)
    const pending = createApiClient().GET('/v1/auth/me')
    const assertion = expect(pending).rejects.toMatchObject({ kind: 'session_changed' })
    await Promise.resolve()
    resetApiSession()
    resolve(new Response(null, { status: 401 }))
    await assertion
    expect(expired).not.toHaveBeenCalled()
  })

  it('не публикует message/значения 422, но сохраняет поля и request_id', async () => {
    vi.mocked(fetch).mockResolvedValue(
      Response.json(
        {
          error: 'validation_error',
          message: 'private-key',
          request_id: 'body-request',
          details: [{ field: 'body.password', type: 'string_too_short', message: 'private-key' }],
        },
        { status: 422 },
      ),
    )
    const result = await createApiClient().POST('/v1/auth/login', {
      body: { username: 'alice', password: 'bad' },
    })
    let error: ApiError | undefined
    try {
      unwrap(result)
    } catch (caught) {
      error = caught as ApiError
    }
    expect(error?.requestId).toBe('body-request')
    expect(error?.validationErrors).toEqual([
      { field: 'password', type: 'string_too_short', message: 'Проверьте длину значения.' },
    ])
    expect(JSON.stringify(error)).not.toContain('private-key')
  })

  it('HTML вместо JSON даёт безопасную invalid_response', async () => {
    vi.mocked(fetch).mockResolvedValue(
      new Response('<html>private path</html>', { headers: { 'Content-Type': 'text/html' } }),
    )
    await expect(createApiClient().GET('/v1/app/config')).rejects.toMatchObject({
      kind: 'invalid_response',
    })
    expect(fetch).toHaveBeenCalledOnce()
  })

  it('сохраняет отмену и deadline после передачи SSE-stream потребителю', async () => {
    vi.useFakeTimers()
    vi.mocked(fetch).mockResolvedValue(
      new Response(new ReadableStream<Uint8Array>({ start() {} }), {
        headers: { 'Content-Type': 'text/event-stream' },
      }),
    )
    const result = await createApiClient({ timeoutMs: 50 }).POST('/v1/chat/stream', {
      body: { message: 'test', user_id: 'alice', session_id: 'session' },
      parseAs: 'stream',
    })
    const reader = result.data!.getReader()
    const assertion = expect(reader.read()).rejects.toMatchObject({ kind: 'timeout' })
    await vi.advanceTimersByTimeAsync(50)
    await assertion
    expect(vi.getTimerCount()).toBe(0)
  })

  it('отмена пользователем останавливает уже полученный SSE-stream', async () => {
    vi.mocked(fetch).mockResolvedValue(
      new Response(new ReadableStream<Uint8Array>({ start() {} }), {
        headers: { 'Content-Type': 'text/event-stream' },
      }),
    )
    const controller = new AbortController()
    const result = await createApiClient().POST('/v1/chat/stream', {
      body: { message: 'test', user_id: 'alice', session_id: 'session' },
      parseAs: 'stream',
      signal: controller.signal,
    })
    const assertion = expect(result.data!.getReader().read()).rejects.toMatchObject({
      kind: 'cancelled',
    })
    controller.abort()
    await assertion
  })

  it('диагностика исключает тело ответа и собственные сбои телеметрии', async () => {
    const diagnostic = vi.fn()
    setApiDiagnosticHandler(diagnostic)
    vi.mocked(fetch).mockRejectedValue(new TypeError('private-key'))
    await expect(createApiClient().POST('/v1/auth/logout')).rejects.toBeInstanceOf(ApiError)
    expect(diagnostic).toHaveBeenCalledOnce()
    expect(JSON.stringify(diagnostic.mock.calls)).not.toContain('private-key')
    await expect(
      createApiClient().POST('/v1/telemetry/browser', {
        body: { category: 'api_network', route: 'account' },
      }),
    ).rejects.toBeInstanceOf(ApiError)
    expect(diagnostic).toHaveBeenCalledOnce()
  })

  it('разбирает Retry-After в HTTP-date без принятия отрицательных секунд', () => {
    expect(
      parseRetryAfter('Wed, 21 Oct 2026 07:28:00 GMT', Date.parse('2026-10-21T07:27:50Z')),
    ).toBe(10_000)
    expect(parseRetryAfter('-1')).toBeNull()
    expect(parseRetryAfter('invalid')).toBeNull()
  })
})
