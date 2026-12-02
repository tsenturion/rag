import { api, unwrap } from '../../shared/api/client'
import type { components } from '../../shared/api/schema'

export type MemoryRecord = components['schemas']['MemoryRecord']
export type MemoryInput = components['schemas']['MemoryInput']
export type MemoryUpdate = components['schemas']['MemoryUpdate']
export type MemoryContext = components['schemas']['MemoryContext']
export type MemoryScope = 'all' | 'global' | 'session'
export type MemoryType = MemoryRecord['memory_type']

export interface MemoryFilters {
  scope: MemoryScope
  sessionId: string
  type: MemoryType | ''
}

/** Область выбирается явно; пользователь не может передать произвольного владельца. */
export async function listMemories(
  filters: MemoryFilters,
  cursor: string | null,
  signal: AbortSignal,
) {
  return unwrap(
    await api.GET('/v1/memories', {
      params: {
        query: {
          scope: filters.scope,
          limit: 30,
          ...(filters.scope === 'session' ? { session_id: filters.sessionId } : {}),
          ...(filters.type ? { memory_type: filters.type } : {}),
          ...(cursor ? { cursor } : {}),
        },
      },
      signal,
    }),
  )
}

export async function getMemory(id: string, signal?: AbortSignal) {
  return unwrap(
    await api.GET('/v1/memories/{memory_id}', {
      params: { path: { memory_id: id } },
      ...(signal ? { signal } : {}),
    }),
  )
}

export async function createMemory(body: MemoryInput) {
  return unwrap(await api.POST('/v1/memories', { body }))
}

export async function updateMemory(id: string, body: MemoryUpdate) {
  return unwrap(
    await api.PATCH('/v1/memories/{memory_id}', { body, params: { path: { memory_id: id } } }),
  )
}

export async function deleteMemory(id: string) {
  unwrap(await api.DELETE('/v1/memories/{memory_id}', { params: { path: { memory_id: id } } }))
}

export async function getContext(sessionId: string, signal: AbortSignal): Promise<MemoryContext> {
  return unwrap(
    await api.GET('/v1/memory/context', { params: { query: { session_id: sessionId } }, signal }),
  )
}

export async function listSessions(userId: string, cursor: string | null, signal: AbortSignal) {
  return unwrap(
    await api.GET('/v1/sessions', {
      params: { query: { user_id: userId, limit: 50, ...(cursor ? { cursor } : {}) } },
      signal,
    }),
  )
}
