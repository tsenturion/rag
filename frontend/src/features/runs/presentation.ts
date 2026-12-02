import type { UsageMetrics } from './api'

export const roles: Record<string, string> = {
  planner: 'Планировщик',
  knowledge_agent: 'База знаний',
  diagnostics_agent: 'Диагностика',
  incident_agent: 'Инциденты',
  tool_agent: 'Инструменты',
  critic_agent: 'Критик',
  coordinator: 'Координатор',
}
export const roleLabel = (role: string) => roles[role] || role
export const duration = (ms: number) =>
  new Intl.NumberFormat('ru-RU', { maximumFractionDigits: 2 }).format(ms / 1000) + ' с'
export const timestamp = (value: number | string) =>
  new Date(typeof value === 'number' ? value * 1000 : value).toLocaleString('ru-RU')
export function cost(usage: Partial<UsageMetrics>) {
  const format = (amount: number, currency: string) =>
    new Intl.NumberFormat('ru-RU', {
      style: 'currency',
      currency,
      maximumFractionDigits: 6,
    }).format(amount)
  const original = Object.entries(usage.costs_by_currency ?? {}).map(([currency, amount]) =>
    format(amount, currency),
  )
  if (
    !original.length &&
    usage.estimated_cost !== undefined &&
    usage.estimated_cost_currency !== 'MIXED'
  )
    original.push(format(usage.estimated_cost, usage.estimated_cost_currency || 'RUB'))
  if (!original.length) return 'Нет оценки'
  if (!Object.keys(usage.costs_by_currency ?? {}).includes('RUB') || original.length > 1)
    original.push(
      usage.estimated_cost_rub == null
        ? 'RUB: конвертация недоступна'
        : format(usage.estimated_cost_rub, 'RUB'),
    )
  return [...new Set(original)].join(' · ')
}
export function statusLabel(state: string) {
  return (
    (
      {
        pending: 'Ожидает',
        running: 'Выполняется',
        completed: 'Завершено',
        failed: 'Ошибка',
        timed_out: 'Таймаут',
      } as Record<string, string>
    )[state] || state
  )
}
