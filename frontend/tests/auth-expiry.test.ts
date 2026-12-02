import { afterEach, describe, expect, it, vi } from 'vitest'
import { createPinia, setActivePinia } from 'pinia'
import { useAuthStore } from '../src/features/auth/store'
import { api } from '../src/shared/api/client'
import { queryClient } from '../src/shared/lib/queryClient'

afterEach(() => {
  vi.restoreAllMocks()
  vi.useRealTimers()
  queryClient.clear()
})

describe('срок browser session', () => {
  it('очищает данные и показывает повторный вход при достижении серверного expires_at', async () => {
    vi.useFakeTimers()
    vi.setSystemTime(new Date('2026-10-06T12:00:00Z'))
    setActivePinia(createPinia())
    const auth = useAuthStore()
    vi.spyOn(api, 'POST').mockResolvedValue({
      response: new Response(),
      data: {
        user: {
          username: 'alice',
          display_name: 'Алиса',
          roles: ['engineer'],
          active: true,
          auth_source: 'local',
        },
        csrf_token: 'csrf',
        expires_at: Date.now() / 1000 + 10,
      },
    })
    vi.spyOn(api, 'GET').mockResolvedValue({
      response: new Response(),
      data: {
        subject: 'alice',
        roles: ['engineer'],
        permissions: ['session:read'],
        auth_method: 'cookie',
      },
    })
    await auth.login('alice', 'password-for-test')
    queryClient.setQueryData(['private', 'alice'], ['данные'])
    expect(auth.authenticated).toBe(true)
    vi.advanceTimersByTime(10_000)
    expect(auth.authenticated).toBe(false)
    expect(auth.session).toBeNull()
    expect(auth.sessionNotice).toContain('Сессия завершена')
    expect(queryClient.getQueryCache().getAll()).toHaveLength(0)
    auth.$dispose()
  })
})
