export function externalSourceUrl(source: string | null | undefined): string | null {
  if (!source) return null

  try {
    const url = new URL(source)
    if (!['http:', 'https:'].includes(url.protocol) || url.username || url.password) return null
    return url.href
  } catch {
    return null
  }
}

export function formatChatDate(value: string | null | undefined): string {
  if (!value) return 'Время не указано'
  const date = new Date(value)
  if (Number.isNaN(date.getTime())) return 'Время не указано'
  return new Intl.DateTimeFormat('ru-RU', {
    day: '2-digit',
    month: 'short',
    hour: '2-digit',
    minute: '2-digit',
  }).format(date)
}

export function formatDuration(value: number | null | undefined): string {
  if (value === null || value === undefined || !Number.isFinite(value) || value < 0) return '—'
  if (value < 1000) return `${Math.round(value)} мс`
  return `${(value / 1000).toLocaleString('ru-RU', { maximumFractionDigits: 1 })} с`
}

export function reviewStatusLabel(status: string): string {
  return (
    {
      pending: 'Ожидает проверки',
      approved: 'Одобрено',
      rejected: 'Отклонено',
      cancelled: 'Закрыто',
    }[status] ?? status
  )
}
