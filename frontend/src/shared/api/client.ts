import createClient from 'openapi-fetch'
import type { paths } from './schema'
import { ApiError, responseError } from './errors'
import { getApiSessionVersion } from './session'
import {
  createApiTransport,
  diagnoseResponse,
  getResponseMetadata,
  type TransportOptions,
} from './transport'

export { ApiError, parseRetryAfter } from './errors'
export type { ApiErrorKind, ValidationIssue } from './errors'
export { getApiSessionVersion, resetApiSession, subscribeApiSessionReset } from './session'
export { setApiDiagnosticHandler } from './transport'
export type { ApiDiagnostic, TransportOptions } from './transport'

let csrfToken: string | null = null
let unauthorizedHandler: (() => void) | null = null

/** CSRF хранится только в памяти вкладки; HttpOnly cookie читает сам браузер. */
export function setCsrfToken(value: string | null) {
  csrfToken = value
}

export function setUnauthorizedHandler(handler: (() => void) | null) {
  unauthorizedHandler = handler
}

export function createApiClient(options: TransportOptions = {}) {
  const client = createClient<paths>({
    baseUrl: (import.meta.env.VITE_API_BASE_URL || '').replace(/\/$/, ''),
    credentials: 'include',
    fetch: createApiTransport(options),
  })
  client.use({
    onRequest({ request }) {
      if (csrfToken && !['GET', 'HEAD', 'OPTIONS'].includes(request.method))
        request.headers.set('X-CSRF-Token', csrfToken)
      return request
    },
    onResponse({ request, response, schemaPath }) {
      const metadata = getResponseMetadata(response)
      if (metadata && metadata.sessionVersion !== getApiSessionVersion())
        throw new ApiError(0, metadata.requestId, null, { kind: 'session_changed' })
      diagnoseResponse(request, response)
      // Диагностика не меняет сессию: её отказ не подтверждает выход пользователя.
      if (response.status === 401 && schemaPath !== '/v1/telemetry/browser') unauthorizedHandler?.()
      return response
    },
  })
  return client
}

const configuredTimeout = Number(import.meta.env.VITE_API_TIMEOUT_MS || '30000')
export const api = createApiClient({ timeoutMs: configuredTimeout })

/** Ошибка тела не отображается напрямую; request_id связывает клиент с серверным журналом. */
export function unwrap<T>(result: { data?: T; error?: unknown; response: Response }): T {
  if (!result.response.ok)
    throw responseError(
      result.response,
      result.error,
      getResponseMetadata(result.response)?.requestId,
    )
  return result.data as T
}
