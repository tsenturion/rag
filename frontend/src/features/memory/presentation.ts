import type { MemoryRecord, MemoryType } from './api'

export const typeOptions: { value: MemoryType; label: string }[] = [
  { value: 'fact', label: 'Факт' },
  { value: 'preference', label: 'Предпочтение' },
  { value: 'note', label: 'Заметка' },
  { value: 'task', label: 'Задача' },
  { value: 'summary', label: 'Резюме' },
]
export const scopeOptions = [
  { value: 'all', label: 'Все области' },
  { value: 'global', label: 'Глобальная' },
  { value: 'session', label: 'Сессия' },
]
export const sourceLabels: Record<MemoryRecord['source'], string> = {
  user: 'Пользователь',
  assistant: 'Ассистент',
  tool: 'Инструмент',
  system: 'Система',
}
export const date = (value?: string | null) =>
  value ? new Date(value).toLocaleString('ru-RU', { dateStyle: 'medium', timeStyle: 'short' }) : '—'
export const typeLabel = (value: MemoryType) =>
  typeOptions.find((item) => item.value === value)?.label || value

/** TTL отсчитывается от последнего изменения; чтение не продлевает срок жизни. */
export function expiresAt(record: MemoryRecord): number | null {
  if (record.ttl_seconds == null || !record.updated_at) return null
  const updated = Date.parse(record.updated_at)
  return Number.isFinite(updated) ? updated + record.ttl_seconds * 1000 : null
}
export function expired(record: MemoryRecord, now = Date.now()) {
  const expiry = expiresAt(record)
  return expiry !== null && expiry < now
}
export function ttlLabel(record: MemoryRecord, now = Date.now()) {
  const expiry = expiresAt(record)
  if (record.ttl_seconds == null) return 'Без срока'
  if (expiry === null) return `${record.ttl_seconds} с`
  if (expiry < now) return 'Срок истёк'
  const seconds = Math.ceil((expiry - now) / 1000)
  if (seconds < 60) return `${seconds} с`
  if (seconds < 3600) return `${Math.ceil(seconds / 60)} мин`
  if (seconds < 86400) return `${Math.ceil(seconds / 3600)} ч`
  return `${Math.ceil(seconds / 86400)} дн`
}
/** Структурированные сущности изменяются своим сервисом, а не свободным текстом памяти. */
export function managedEntity(record: MemoryRecord) {
  return ['project', 'task'].includes(String(record.metadata?.entity))
}
export function parseTags(text: string) {
  return [
    ...new Set(
      text
        .split(',')
        .map((tag) => tag.trim())
        .filter(Boolean),
    ),
  ]
}
