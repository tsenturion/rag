import type { OperationProfile, OperationRecord } from '../operations/api'

export const STAGES = ['prepare', 'chunk', 'embed', 'index'] as const
export type KnowledgeStage = (typeof STAGES)[number]
export const stageLabels: Record<KnowledgeStage, string> = {
  prepare: 'Подготовка',
  chunk: 'Чанкинг',
  embed: 'Embeddings',
  index: 'Индексация',
}
export const statusLabels: Record<string, string> = {
  queued: 'В очереди',
  running: 'Выполняется',
  cancel_requested: 'Запрошена отмена',
  cancelled: 'Отменено',
  completed: 'Завершено',
  failed: 'Ошибка',
  interrupted: 'Прервано',
  submitting: 'Отправляется',
  unknown: 'Результат отправки неизвестен',
  idle: 'Не запущено',
}
export const active = (status: string) => ['queued', 'running', 'cancel_requested'].includes(status)
export function isStage(value: string): value is KnowledgeStage {
  return STAGES.includes(value as KnowledgeStage)
}
export function size(bytes: number) {
  return new Intl.NumberFormat('ru-RU', { maximumFractionDigits: 1 }).format(bytes / 1024) + ' КБ'
}
export function date(value: number) {
  return new Date(value * 1000).toLocaleString('ru-RU')
}
export function safeExternalUrl(value?: string | null) {
  if (!value) return null
  try {
    const url = new URL(value)
    return ['http:', 'https:'].includes(url.protocol) ? url.href : null
  } catch {
    return null
  }
}
export function record(value: unknown): Record<string, unknown> {
  return value !== null && typeof value === 'object' && !Array.isArray(value)
    ? (value as Record<string, unknown>)
    : { Результат: value }
}
export function previewRows(items: Record<string, unknown>[]) {
  return items.map((item, index) => {
    const metadata = record(item.metadata ?? {})
    return {
      id: String(index),
      _id: metadata.id || item.id || index + 1,
      _text: String(item.text || item.value || '').slice(0, 180),
      _source: metadata.file_name || metadata.source || '',
      _tokens: metadata.chunk_token_count ?? metadata.embedding_token_count ?? '',
      _record: item,
    }
  })
}
export function inspectionData(value: unknown) {
  const data = { ...record(value) }
  // Векторы доступны в оригинальном артефакте; тысячи координат не перегружают карточку.
  if (Array.isArray(data.embedding)) {
    data['Размерность вектора'] = data.embedding.length
    delete data.embedding
  }
  return data
}
export function upstreamCandidates(
  profiles: readonly OperationProfile[],
  operations: readonly OperationRecord[],
  stage: KnowledgeStage,
) {
  const previous = STAGES[STAGES.indexOf(stage) - 1]
  return operations.filter(
    (operation) =>
      operation.status === 'completed' &&
      profiles.find((profile) => profile.id === operation.profile)?.kind === previous,
  )
}
export const parameterLabels: Record<string, string> = {
  'chunking.chunk_size': 'Размер чанка, токенов',
  'chunking.chunk_overlap': 'Перекрытие, токенов',
  'chunking.max_chunk_tokens': 'Предел чанка, токенов',
  'embedding.batch_size': 'Размер батча',
  'embedding.normalize': 'Нормализация векторов',
}
export function parametersFor(profile: OperationProfile, values: Record<string, string | boolean>) {
  const result: Record<string, number | boolean> = {}
  for (const key of profile.parameters) {
    const value = values[key]
    if (typeof value === 'boolean') result[key] = value
    else {
      const number = Number(value)
      if (!value?.trim() || !Number.isFinite(number))
        throw new Error('Проверьте числовые параметры.')
      result[key] = number
    }
  }
  return result
}
