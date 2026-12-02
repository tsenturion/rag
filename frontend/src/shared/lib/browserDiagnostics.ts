import { api } from '../api/client'
import type { ApiDiagnostic } from '../api/client'

const recent = new Map<string, number>()
/** Диагностика передаёт только код и маршрут: prompts, credentials и stack traces остаются вне журнала. */
export async function reportBrowserError(
  category:
    | 'vue_error'
    | 'unhandled_rejection'
    | 'api_http'
    | 'api_network'
    | 'api_timeout'
    | 'api_invalid_response',
  route: string,
  requestId?: string | null,
) {
  const routeName =
    route
      .split('/')
      .filter(Boolean)[0]
      ?.replace(/[^a-z_-]/g, '')
      .slice(0, 60) || 'root'
  const key = `${category}:${routeName}`
  const now = Date.now()
  for (const [item, time] of recent) if (now - time > 60_000) recent.delete(item)
  if (recent.has(key)) return
  recent.set(key, now)
  try {
    await api.POST('/v1/telemetry/browser', {
      body: {
        category,
        route: routeName,
        ...(requestId && /^[a-f0-9-]{36}$/.test(requestId) ? { request_id: requestId } : {}),
      },
    })
  } catch {
    // Недоступность телеметрии не должна создавать рекурсивную ошибку интерфейса.
  }
}

/** API-телеметрия сохраняет только категорию, экран и request_id, без URL/query и тела ответа. */
export function reportApiError(event: ApiDiagnostic, route: string) {
  if (['cancelled', 'session_changed'].includes(event.kind)) return
  return reportBrowserError(
    `api_${event.kind}` as Parameters<typeof reportBrowserError>[0],
    route,
    event.requestId,
  )
}
