import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { effectScope } from 'vue'
import * as api from '../src/features/memory/api'
import { useMemory } from '../src/features/memory/useMemory'
import {
  expired,
  expiresAt,
  managedEntity,
  parseTags,
  ttlLabel,
} from '../src/features/memory/presentation'
import type { MemoryRecord } from '../src/features/memory/api'
import { resetApiSession } from '../src/shared/api/client'

vi.mock('../src/features/memory/api')
const record: MemoryRecord = {
  id: 'memory-1',
  user_id: 'alice',
  key: 'environment',
  value: 'Тестовая среда',
  memory_type: 'fact',
  source: 'user',
  importance: 3,
  access_count: 0,
  updated_at: '2026-10-08T12:00:00Z',
  ttl_seconds: 60,
}

describe('представление памяти', () => {
  it('считает срок от updated_at и не связывает TTL со временем чтения', () => {
    const expiry = Date.parse('2026-10-08T12:01:00Z')
    expect(expiresAt({ ...record, last_accessed_at: '2026-10-08T12:00:59Z' })).toBe(expiry)
    expect(ttlLabel(record, expiry - 10_000)).toBe('10 с')
    expect(expired(record, expiry + 1)).toBe(true)
    expect(ttlLabel({ ...record, ttl_seconds: null })).toBe('Без срока')
  })
  it('различает свободную запись и структурированную сущность проекта', () => {
    expect(managedEntity(record)).toBe(false)
    expect(managedEntity({ ...record, metadata: { entity: 'task' } })).toBe(true)
    expect(parseTags(' сеть, инфраструктура, сеть, ')).toEqual(['сеть', 'инфраструктура'])
  })
})

describe('состояние списка и контекста', () => {
  beforeEach(() => {
    vi.mocked(api.listMemories).mockResolvedValue({ items: [record], next_cursor: null })
  })
  afterEach(() => {
    resetApiSession()
    vi.resetAllMocks()
  })

  it('передаёт session scope и cursor на сервер и объединяет страницы без дублей', async () => {
    const scope = effectScope(),
      state = scope.run(() => useMemory())!
    vi.mocked(api.listMemories).mockResolvedValueOnce({ items: [record], next_cursor: 'next' })
    await state.load({ scope: 'session', sessionId: 's1', type: 'fact' })
    await state.load(undefined, true)
    expect(api.listMemories).toHaveBeenLastCalledWith(
      { scope: 'session', sessionId: 's1', type: 'fact' },
      'next',
      expect.any(AbortSignal),
    )
    expect(state.records.value).toHaveLength(1)
    scope.stop()
  })
  it('не заменяет новую карточку ответом старого запроса', async () => {
    const scope = effectScope(),
      state = scope.run(() => useMemory())!
    let resolve!: (record: MemoryRecord) => void
    vi.mocked(api.getMemory).mockReturnValueOnce(
      new Promise((done) => {
        resolve = done
      }),
    )
    const first = state.open('memory-1')
    vi.mocked(api.getMemory).mockResolvedValueOnce({ ...record, id: 'memory-2' })
    await state.open('memory-2')
    resolve(record)
    await first
    expect(state.selected.value?.id).toBe('memory-2')
    expect(state.loadingDetail.value).toBe(false)
    scope.stop()
  })
  it('сброс identity очищает память и не позволяет позднему GET вернуть private текст', async () => {
    const scope = effectScope(),
      state = scope.run(() => useMemory())!
    let resolve!: (record: MemoryRecord) => void
    vi.mocked(api.getMemory).mockReturnValueOnce(
      new Promise((done) => {
        resolve = done
      }),
    )
    const first = state.open('memory-1')
    resetApiSession()
    resolve(record)
    await first
    expect(state.selected.value).toBeNull()
    expect(state.records.value).toEqual([])
    scope.stop()
  })
})
