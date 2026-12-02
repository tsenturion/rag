import { ApiError, parseRetryAfter, safeRequestId, type ApiErrorKind } from './errors'
import { getApiSessionVersion, subscribeApiSessionReset } from './session'

export interface TransportOptions {
  timeoutMs?: number
  maxReadRetries?: number
  retryBaseMs?: number
  maxRetryDelayMs?: number
  fetch?: typeof globalThis.fetch
}
export interface ApiDiagnostic {
  kind: ApiErrorKind
  status: number
  requestId: string | null
}

const responseMetadata = new WeakMap<Response, { sessionVersion: number; requestId: string }>()
let diagnosticHandler: ((event: ApiDiagnostic) => void) | null = null

export function setApiDiagnosticHandler(handler: ((event: ApiDiagnostic) => void) | null) {
  diagnosticHandler = handler
}

export function getResponseMetadata(response: Response) {
  return responseMetadata.get(response)
}

function diagnose(request: Request, error: ApiError) {
  if (
    ['cancelled', 'session_changed'].includes(error.kind) ||
    new URL(request.url).pathname.endsWith('/v1/telemetry/browser')
  )
    return
  // Телеметрия не должна ломать сам запрос или повторно сообщать о собственной ошибке.
  try {
    diagnosticHandler?.({ kind: error.kind, status: error.status, requestId: error.requestId })
  } catch {
    // Ошибки диагностического обработчика не являются ошибками API.
  }
}

export function diagnoseResponse(request: Request, response: Response) {
  if (response.status < 500 && response.status !== 429) return
  diagnose(request, new ApiError(response.status, getResponseMetadata(response)?.requestId || null))
}

function sleep(ms: number, signal: AbortSignal): Promise<void> {
  if (signal.aborted) return Promise.reject(signal.reason)
  if (ms <= 0) return Promise.resolve()
  return new Promise((resolve, reject) => {
    const timer = setTimeout(() => {
      signal.removeEventListener('abort', abort)
      resolve()
    }, ms)
    function abort() {
      clearTimeout(timer)
      signal.removeEventListener('abort', abort)
      reject(signal.reason)
    }
    signal.addEventListener('abort', abort, { once: true })
  })
}

/** Ограничивает ожидание даже у stream/mock, который сам не реагирует на AbortSignal. */
function abortable<T>(pending: Promise<T>, signal: AbortSignal): Promise<T> {
  return new Promise((resolve, reject) => {
    const abort = () => {
      signal.removeEventListener('abort', abort)
      reject(signal.reason)
    }
    signal.addEventListener('abort', abort, { once: true })
    if (signal.aborted) abort()
    pending.then(
      (value) => {
        signal.removeEventListener('abort', abort)
        if (signal.aborted && value instanceof Response)
          void value.body?.cancel().catch(() => undefined)
        resolve(value)
      },
      (error) => {
        signal.removeEventListener('abort', abort)
        reject(error)
      },
    )
  })
}

/** Один deadline включает fetch, чтение JSON и backoff; мутации не повторяются автоматически. */
export function createApiTransport(options: TransportOptions = {}) {
  const timeoutMs = options.timeoutMs ?? 30_000
  const maxRetries = options.maxReadRetries ?? 2
  const baseDelay = options.retryBaseMs ?? 300
  const maxDelay = options.maxRetryDelayMs ?? 3000
  if (!Number.isFinite(timeoutMs) || timeoutMs < 1 || timeoutMs > 300_000)
    throw new Error('Таймаут API должен быть от 1 до 300000 миллисекунд.')
  if (!Number.isInteger(maxRetries) || maxRetries < 0 || maxRetries > 3)
    throw new Error('Число повторов чтения должно быть от 0 до 3.')
  if (!Number.isFinite(baseDelay) || baseDelay < 0 || !Number.isFinite(maxDelay) || maxDelay < 0)
    throw new Error('Задержки повторов API должны быть неотрицательными.')

  return async (request: Request): Promise<Response> => {
    const version = getApiSessionVersion()
    const id = safeRequestId(request.headers.get('X-Request-ID')) || crypto.randomUUID()
    const controller = new AbortController()
    let timedOut = false
    let serverId = id
    const startedAt = Date.now()
    const timer = setTimeout(() => {
      timedOut = true
      controller.abort()
    }, timeoutMs)
    const abort = () => controller.abort()
    request.signal.addEventListener('abort', abort, { once: true })
    const unsubscribe = subscribeApiSessionReset(abort)
    const safeRead = ['GET', 'HEAD'].includes(request.method)
    let handedStream = false

    function cleanup() {
      clearTimeout(timer)
      request.signal.removeEventListener('abort', abort)
      unsubscribe()
    }

    function cancelled(): ApiError | null {
      if (version !== getApiSessionVersion())
        return new ApiError(0, serverId, null, { kind: 'session_changed' })
      if (request.signal.aborted) return new ApiError(0, serverId, null, { kind: 'cancelled' })
      if (timedOut) return new ApiError(0, serverId, null, { kind: 'timeout' })
      return null
    }

    function streamingResponse(response: Response): Response {
      if (!response.body) return response
      const reader = response.body.getReader()
      let finished = false
      let streamController: ReadableStreamDefaultController<Uint8Array>
      function finish(error?: ApiError) {
        if (finished) return
        finished = true
        controller.signal.removeEventListener('abort', stop)
        cleanup()
        if (error) {
          streamController.error(error)
          void reader.cancel().catch(() => undefined)
          diagnose(request, error)
        }
      }
      function stop() {
        finish(cancelled() || new ApiError(0, serverId, null, { kind: 'cancelled' }))
      }
      // Deadline и смена аккаунта остаются активными после получения headers,
      // пока потребитель не прочитал или не отменил SSE/скачивание.
      const body = new ReadableStream<Uint8Array>({
        start(target) {
          streamController = target
          controller.signal.addEventListener('abort', stop, { once: true })
        },
        async pull(target) {
          try {
            const chunk = await abortable(reader.read(), controller.signal)
            if (finished) return
            if (chunk.done) {
              target.close()
              finish()
            } else target.enqueue(chunk.value)
          } catch {
            finish(cancelled() || new ApiError(0, serverId, null, { kind: 'network' }))
          }
        },
        cancel() {
          finish()
          controller.abort()
          return reader.cancel().catch(() => undefined)
        },
      })
      handedStream = true
      return new Response(body, {
        status: response.status,
        statusText: response.statusText,
        headers: response.headers,
      })
    }

    try {
      for (let attempt = 0; ; attempt += 1) {
        const stopped = cancelled()
        if (stopped) throw stopped
        try {
          const next = new Request(request.clone(), { signal: controller.signal })
          next.headers.set('X-Request-ID', id)
          const response = await abortable(
            (options.fetch || globalThis.fetch)(next),
            controller.signal,
          )
          serverId = safeRequestId(response.headers.get('X-Request-ID')) || id
          const interrupted = cancelled()
          if (interrupted) {
            void response.body?.cancel().catch(() => undefined)
            throw interrupted
          }
          const retryable = [408, 429, 500, 502, 503, 504].includes(response.status)
          const backoff = baseDelay * 2 ** attempt * (0.8 + Math.random() * 0.4)
          const advertisedDelay = parseRetryAfter(response.headers.get('Retry-After'))
          const delay = advertisedDelay ?? Math.min(backoff, maxDelay)
          // Длинный Retry-After не урезается: UI получает 429/503 вместо раннего повтора.
          if (
            safeRead &&
            retryable &&
            attempt < maxRetries &&
            delay <= maxDelay &&
            delay < timeoutMs - (Date.now() - startedAt)
          ) {
            await response.body?.cancel()
            await sleep(delay, controller.signal)
            continue
          }
          let finalResponse = response
          const contentType = response.headers.get('Content-Type') || ''
          const streaming =
            contentType.includes('text/event-stream') ||
            contentType.includes('application/octet-stream')
          if (!streaming || !response.ok) {
            const body = await abortable(response.text(), controller.signal)
            const stoppedAfterRead = cancelled()
            if (stoppedAfterRead) throw stoppedAfterRead
            if (
              response.ok &&
              body &&
              (contentType.includes('json') || contentType.includes('html') || !contentType)
            ) {
              try {
                JSON.parse(body)
              } catch {
                throw new ApiError(0, serverId, null, { kind: 'invalid_response' })
              }
            }
            // Чтение под deadline закончено; последующий JSON.parse SDK уже не сетевой.
            finalResponse = new Response(body || null, {
              status: response.status,
              statusText: response.statusText,
              headers: response.headers,
            })
          } else finalResponse = streamingResponse(response)
          responseMetadata.set(finalResponse, { sessionVersion: version, requestId: serverId })
          return finalResponse
        } catch (error) {
          const stopped = cancelled()
          if (stopped) throw stopped
          if (error instanceof ApiError) throw error
          if (!safeRead || attempt >= maxRetries)
            throw new ApiError(0, serverId, null, { kind: 'network' })
          await sleep(Math.min(baseDelay * 2 ** attempt, maxDelay), controller.signal)
        }
      }
    } catch (error) {
      const normalized =
        cancelled() ||
        (error instanceof ApiError ? error : new ApiError(0, serverId, null, { kind: 'network' }))
      diagnose(request, normalized)
      throw normalized
    } finally {
      if (!handedStream) cleanup()
    }
  }
}
