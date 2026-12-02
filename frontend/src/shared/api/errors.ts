export type ApiErrorKind =
  'http' | 'network' | 'timeout' | 'cancelled' | 'session_changed' | 'invalid_response'

export type ValidationIssue = import('./schema').components['schemas']['ApiValidationDetail']

const labels: Record<number, string> = {
  401: 'Сессия завершена. Войдите снова.',
  403: 'Недостаточно прав для этого действия.',
  404: 'Ресурс не найден или недоступен.',
  409: 'Состояние изменилось. Обновите данные.',
  413: 'Превышен допустимый размер.',
  422: 'Проверьте заполненные поля.',
  429: 'Превышен лимит запросов. Повторите позже.',
  503: 'Компонент временно недоступен.',
}
const transportLabels: Record<Exclude<ApiErrorKind, 'http'>, string> = {
  network: 'Нет связи с сервером. Проверьте подключение.',
  timeout: 'Сервер не ответил вовремя. Статус операции нужно проверить отдельно.',
  cancelled: 'Запрос отменён.',
  session_changed: 'Аккаунт изменился. Ответ предыдущей сессии не используется.',
  invalid_response: 'Сервер вернул некорректный ответ.',
}

/** Retry-After поддерживает секунды и HTTP-date; отрицательные и некорректные значения игнорируются. */
export function parseRetryAfter(value: string | null, now = Date.now()): number | null {
  if (!value) return null
  if (/^-\d/.test(value.trim())) return null
  const seconds = /^\d+(?:\.\d+)?$/.test(value.trim()) ? Number(value) : NaN
  if (Number.isFinite(seconds)) return seconds * 1000
  const date = Date.parse(value)
  return Number.isFinite(date) ? Math.max(0, date - now) : null
}

export function safeRequestId(value: unknown): string | null {
  return typeof value === 'string' && /^[A-Za-z0-9_-]{1,128}$/.test(value) ? value : null
}

/** Не доверяет message сервера: даже validation errors не могут показать значение пароля или путь. */
function validationIssues(value: unknown): ValidationIssue[] {
  if (!Array.isArray(value)) return []
  return value.slice(0, 50).flatMap((item: unknown) => {
    if (typeof item !== 'object' || item === null) return []
    const { field, type } = item as Record<string, unknown>
    if (typeof field !== 'string' || !/^[A-Za-z0-9_.[\]-]{1,200}$/.test(field)) return []
    const issueType = typeof type === 'string' && /^[a-z_]{1,80}$/.test(type) ? type : 'invalid'
    let message = 'Некорректное значение.'
    if (issueType === 'missing') message = 'Обязательное поле.'
    else if (issueType.includes('too_short') || issueType.includes('too_long'))
      message = 'Проверьте длину значения.'
    else if (issueType.startsWith('greater_than') || issueType.startsWith('less_than'))
      message = 'Значение вне допустимого диапазона.'
    else if (issueType.includes('pattern')) message = 'Некорректный формат.'
    return [{ field: field.replace(/^(body|query|path)\./, ''), type: issueType, message }]
  })
}

export class ApiError extends Error {
  readonly kind: ApiErrorKind
  readonly code: string
  readonly validationErrors: readonly ValidationIssue[]
  readonly retryAfterMs: number | null

  constructor(
    public readonly status: number,
    public readonly requestId: string | null,
    public readonly retryAfter: string | null = null,
    options: { kind?: ApiErrorKind; code?: string; details?: unknown } = {},
  ) {
    const kind = options.kind || 'http'
    super(
      kind === 'http' ? labels[status] || 'Не удалось выполнить запрос.' : transportLabels[kind],
    )
    this.name = 'ApiError'
    this.kind = kind
    this.code = options.code || kind
    this.validationErrors = status === 422 ? validationIssues(options.details) : []
    this.retryAfterMs = parseRetryAfter(retryAfter)
  }
}

export function responseError(response: Response, body: unknown, fallbackId?: string | null) {
  const value = typeof body === 'object' && body !== null ? (body as Record<string, unknown>) : {}
  const code = ['http_error', 'validation_error', 'internal_error'].includes(String(value.error))
    ? String(value.error)
    : 'http_error'
  return new ApiError(
    response.status,
    safeRequestId(response.headers.get('X-Request-ID')) ||
      safeRequestId(value.request_id) ||
      safeRequestId(fallbackId),
    response.headers.get('Retry-After'),
    { code, details: value.details },
  )
}
