import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { createPinia, setActivePinia } from 'pinia'
import { useAuthStore } from '../src/features/auth/store'
import { api, ApiError, getApiSessionVersion } from '../src/shared/api/client'
import { queryClient } from '../src/shared/lib/queryClient'

const broadcastChannels: TestBroadcastChannel[] = []

class TestBroadcastChannel {
  readonly postMessage = vi.fn()
  readonly close = vi.fn()
  private listener: ((event: MessageEvent<unknown>) => void) | null = null

  constructor(readonly name: string) {
    broadcastChannels.push(this)
  }

  addEventListener(_type: string, listener: (event: MessageEvent<unknown>) => void) {
    this.listener = listener
  }

  emit(data: unknown) {
    this.listener?.({ data } as MessageEvent<unknown>)
  }
}

function deferred<T>() {
  let resolve!: (value: T) => void
  let reject!: (reason?: unknown) => void
  const promise = new Promise<T>((done, fail) => {
    resolve = done
    reject = fail
  })
  return { promise, resolve, reject }
}

describe('auth-store', () => {
  beforeEach(() => {
    broadcastChannels.length = 0
    vi.stubGlobal('BroadcastChannel', TestBroadcastChannel)
    setActivePinia(createPinia())
    queryClient.clear()
  })

  afterEach(() => {
    vi.restoreAllMocks()
    vi.unstubAllGlobals()
  })

  it('удаляет данные пользователя при локальной очистке', () => {
    const auth = useAuthStore()
    auth.principal = { subject: 'first', auth_method: 'session', permissions: ['session:read'] }
    queryClient.setQueryData(['resources', 'first'], [{ id: 'private' }])

    auth.clear()

    expect(auth.authenticated).toBe(false)
    expect(queryClient.getQueryData(['resources', 'first'])).toBeUndefined()
  })

  it('отменяет активные запросы и очищает кэш при выходе', () => {
    const auth = useAuthStore()
    const cancelQueries = vi.spyOn(queryClient, 'cancelQueries')
    const apiSessionVersion = getApiSessionVersion()
    queryClient.setQueryData(['private', 'first'], [{ id: 'private' }])

    auth.clear()

    expect(getApiSessionVersion()).toBe(apiSessionVersion + 1)
    expect(cancelQueries).toHaveBeenCalledOnce()
    expect(queryClient.getQueryCache().getAll()).toHaveLength(0)
  })

  it.each(['login', 'logout'] as const)(
    'при входящем %s очищает приватные данные, показывает notice и не публикует ответ',
    (type) => {
      const auth = useAuthStore()
      const channel = broadcastChannels[0]!
      auth.principal = { subject: 'first', auth_method: 'session', permissions: [] }
      queryClient.setQueryData(['private', 'first'], ['данные'])

      channel.emit({ type })

      expect(auth.authenticated).toBe(false)
      expect(auth.sessionNotice).toContain('другой вкладке')
      expect(queryClient.getQueryCache().getAll()).toHaveLength(0)
      expect(channel.postMessage).not.toHaveBeenCalled()
      auth.$dispose()
      expect(channel.close).toHaveBeenCalledOnce()
    },
  )

  it('анонимный restore с 401 очищает только текущую вкладку', async () => {
    const get = vi.spyOn(api, 'GET').mockImplementation((path) => {
      if (path === '/v1/app/config') {
        return Promise.resolve({
          response: new Response(),
          data: { authentication: { browser_session_enabled: true } },
        }) as never
      }
      return Promise.resolve({ response: new Response(null, { status: 401 }) }) as never
    })
    const auth = useAuthStore()
    const channel = broadcastChannels[0]!

    await expect(auth.initialize()).resolves.toBeUndefined()

    expect(get).toHaveBeenCalledWith('/v1/auth/session')
    expect(auth.authenticated).toBe(false)
    expect(channel.postMessage).not.toHaveBeenCalled()
    auth.$dispose()
  })

  it.each([
    ['401', new ApiError(401, 'old-request')],
    ['session_changed', new ApiError(0, 'old-request', null, { kind: 'session_changed' as const })],
    ['cancelled', new ApiError(0, 'old-request', null, { kind: 'cancelled' as const })],
  ])(
    'не позволяет запоздалому restore (%s) удалить результат нового login',
    async (_kind, error) => {
      const oldSession = deferred<{
        response: Response
        data?: never
      }>()
      const get = vi.spyOn(api, 'GET').mockImplementation((path) => {
        if (path === '/v1/app/config') {
          return Promise.resolve({
            response: new Response(),
            data: {
              authentication: { browser_session_enabled: true },
            },
          }) as never
        }
        if (path === '/v1/auth/session') return oldSession.promise as never
        return Promise.resolve({
          response: new Response(),
          data: {
            subject: 'new-user',
            auth_method: 'cookie',
            permissions: ['session:read'],
          },
        }) as never
      })
      vi.spyOn(api, 'POST').mockResolvedValue({
        response: new Response(),
        data: {
          user: { username: 'new-user', display_name: 'Новый пользователь' },
          csrf_token: 'new-csrf',
          expires_at: Date.now() / 1000 + 60,
        },
      } as never)
      const auth = useAuthStore()
      const initialization = auth.initialize()
      await vi.waitFor(() => expect(get).toHaveBeenCalledWith('/v1/auth/session'))

      await auth.login('new-user', 'password-for-test')
      oldSession.reject(error)
      await expect(initialization).resolves.toBeUndefined()

      expect(auth.principal?.subject).toBe('new-user')
      expect(auth.displayName).toBe('Новый пользователь')
      expect(auth.authenticated).toBe(true)
      auth.$dispose()
    },
  )

  it('устаревшая ошибка login не очищает более новую identity', async () => {
    const oldLogin = deferred<never>()
    vi.spyOn(api, 'POST')
      .mockImplementationOnce(() => oldLogin.promise)
      .mockResolvedValueOnce({
        response: new Response(),
        data: {
          user: { username: 'new-user', display_name: 'Новый пользователь' },
          csrf_token: 'new-csrf',
          expires_at: Date.now() / 1000 + 60,
        },
      } as never)
    vi.spyOn(api, 'GET').mockResolvedValue({
      response: new Response(),
      data: {
        subject: 'new-user',
        auth_method: 'cookie',
        permissions: ['session:read'],
      },
    } as never)
    const auth = useAuthStore()
    const staleLogin = auth.login('old-user', 'old-password')

    await auth.login('new-user', 'new-password')
    oldLogin.reject(new ApiError(401, 'old-request'))
    await expect(staleLogin).rejects.toMatchObject({ status: 401 })

    expect(auth.principal?.subject).toBe('new-user')
    expect(auth.authenticated).toBe(true)
    auth.$dispose()
  })

  it('запоздалый logout не очищает результат нового login', async () => {
    const oldLogout = deferred<{ response: Response }>()
    vi.spyOn(api, 'POST')
      .mockImplementationOnce(() => oldLogout.promise as never)
      .mockResolvedValueOnce({
        response: new Response(),
        data: {
          user: { username: 'new-user', display_name: 'Новый пользователь' },
          csrf_token: 'new-csrf',
          expires_at: Date.now() / 1000 + 60,
        },
      } as never)
    vi.spyOn(api, 'GET').mockResolvedValue({
      response: new Response(),
      data: {
        subject: 'new-user',
        auth_method: 'cookie',
        permissions: ['session:read'],
      },
    } as never)
    const auth = useAuthStore()
    auth.principal = { subject: 'old-user', auth_method: 'cookie', permissions: [] }
    queryClient.setQueryData(['private', 'old-user'], ['данные'])
    const apiSessionVersion = getApiSessionVersion()

    const staleLogout = auth.logout()
    expect(auth.authenticated).toBe(false)
    expect(queryClient.getQueryCache().getAll()).toHaveLength(0)
    expect(getApiSessionVersion()).toBe(apiSessionVersion + 1)

    await auth.login('new-user', 'new-password')
    oldLogout.resolve({ response: new Response() })
    await expect(staleLogout).resolves.toBeUndefined()

    expect(auth.principal?.subject).toBe('new-user')
    expect(auth.displayName).toBe('Новый пользователь')
    expect(auth.logoutWarning).toBe('')
    auth.$dispose()
  })

  it('очищает состояние и сохраняет предупреждение при ошибке logout на сервере', async () => {
    const auth = useAuthStore()
    auth.principal = { subject: 'first', auth_method: 'session', permissions: [] }
    queryClient.setQueryData(['resources', 'first'], [{ id: 'private' }])
    vi.spyOn(api, 'POST').mockResolvedValue({
      response: new Response(null, { status: 503 }),
      error: undefined,
    })

    await expect(auth.logout()).resolves.toBeUndefined()
    expect(auth.authenticated).toBe(false)
    expect(queryClient.getQueryCache().getAll()).toHaveLength(0)
    expect(auth.logoutWarning).toBe(
      'Не удалось подтвердить выход на сервере. Локальные данные удалены.',
    )
  })

  it('при возвращении вкладки очищает данные, если SSO изменил общую cookie', async () => {
    vi.spyOn(document, 'visibilityState', 'get').mockReturnValue('visible')
    const account = {
      user: { username: 'alice', display_name: 'Алиса', roles: ['engineer'], active: true },
      csrf_token: 'alice-csrf',
      expires_at: Date.now() / 1000 + 60,
    }
    vi.spyOn(api, 'POST').mockResolvedValue({ response: new Response(), data: account } as never)
    const get = vi.spyOn(api, 'GET').mockResolvedValue({
      response: new Response(),
      data: { subject: 'alice', auth_method: 'session', permissions: ['session:read'] },
    } as never)
    const auth = useAuthStore()
    await auth.login('alice', 'password-for-test')
    queryClient.setQueryData(['private', 'alice'], ['private'])
    get.mockResolvedValue({
      response: new Response(),
      data: {
        ...account,
        user: { ...account.user, username: 'bob' },
        csrf_token: 'bob-csrf',
      },
    } as never)

    window.dispatchEvent(new Event('focus'))
    await vi.waitFor(() => expect(auth.authenticated).toBe(false))
    expect(queryClient.getQueryCache().getAll()).toHaveLength(0)
    expect(auth.sessionNotice).toContain('другой вкладке')
    auth.$dispose()
  })

  it('очищает состояние при сетевой ошибке logout', async () => {
    const auth = useAuthStore()
    auth.principal = { subject: 'first', auth_method: 'session', permissions: [] }
    vi.spyOn(api, 'POST').mockRejectedValue(new TypeError('network error'))

    await expect(auth.logout()).resolves.toBeUndefined()

    expect(auth.authenticated).toBe(false)
    expect(auth.logoutWarning).toBe(
      'Не удалось подтвердить выход на сервере. Локальные данные удалены.',
    )
  })
})
