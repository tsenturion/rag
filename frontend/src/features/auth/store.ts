import { computed, ref, onScopeDispose } from 'vue'
import { defineStore } from 'pinia'
import {
  api,
  ApiError,
  getApiSessionVersion,
  resetApiSession,
  setCsrfToken,
  unwrap,
} from '../../shared/api/client'
import type { components } from '../../shared/api/schema'
import { queryClient } from '../../shared/lib/queryClient'

export const useAuthStore = defineStore('auth', () => {
  const config = ref<components['schemas']['AppConfigResponse'] | null>(null)
  const principal = ref<components['schemas']['CurrentPrincipalResponse'] | null>(null)
  const displayName = ref('')
  const session = ref<components['schemas']['BrowserSession'] | null>(null)
  const sessionNotice = ref('')
  let expiryTimer: ReturnType<typeof setTimeout> | undefined
  const authChannel =
    typeof window !== 'undefined' && 'BroadcastChannel' in window
      ? new window.BroadcastChannel('rag-auth-session')
      : null
  const logoutWarning = ref('')
  const bootstrapped = ref(false)
  let initialization: Promise<void> | null = null
  let verifyingSession = false
  const authenticated = computed(() => principal.value !== null)

  function clearPrivateState() {
    clearTimeout(expiryTimer)
    session.value = null
    principal.value = null
    displayName.value = ''
    void queryClient.cancelQueries()
    queryClient.clear()
  }

  function clearLocalState() {
    resetApiSession()
    clearPrivateState()
    setCsrfToken(null)
  }

  function publishAuthTransition(type: 'login' | 'logout') {
    authChannel?.postMessage({ type })
  }

  function clear() {
    clearLocalState()
    publishAuthTransition('logout')
  }

  authChannel?.addEventListener('message', (event: MessageEvent<unknown>) => {
    const type = (event.data as { type?: unknown } | null)?.type
    if (type === 'login' || type === 'logout') {
      clearLocalState()
      sessionNotice.value = 'Сессия изменилась в другой вкладке. Войдите снова.'
    }
  })

  /** SSO redirect меняет общую cookie без BroadcastChannel: проверяем identity при возвращении вкладки. */
  async function verifyFocusedSession() {
    if (!authenticated.value || verifyingSession || document.visibilityState !== 'visible') return
    const version = getApiSessionVersion()
    verifyingSession = true
    try {
      const current = unwrap(await api.GET('/v1/auth/session'))
      if (version !== getApiSessionVersion() || !session.value) return
      if (
        current.user.username !== session.value.user.username ||
        current.csrf_token !== session.value.csrf_token ||
        JSON.stringify(current.user.roles) !== JSON.stringify(session.value.user.roles)
      ) {
        clearLocalState()
        sessionNotice.value = 'Сессия изменилась в другой вкладке. Войдите снова.'
      }
    } catch {
      // 401 обработан общим клиентом; временный сетевой сбой не разлогинивает пользователя.
    } finally {
      verifyingSession = false
    }
  }
  window.addEventListener('focus', verifyFocusedSession)
  document.addEventListener('visibilitychange', verifyFocusedSession)

  onScopeDispose(() => {
    clearTimeout(expiryTimer)
    authChannel?.close()
    window.removeEventListener('focus', verifyFocusedSession)
    document.removeEventListener('visibilitychange', verifyFocusedSession)
  })

  function expire() {
    clear()
    sessionNotice.value = 'Сессия завершена. Войдите снова.'
  }

  /** Абсолютный срок приходит с сервера; ограниченный таймер не переполняется при большом TTL. */
  function rememberSession(
    value: components['schemas']['BrowserSession'],
    apiSessionVersion: number,
  ) {
    clearTimeout(expiryTimer)
    session.value = value
    sessionNotice.value = ''
    function checkExpiry() {
      if (apiSessionVersion !== getApiSessionVersion()) return
      const remaining = value.expires_at * 1000 - Date.now()
      if (remaining <= 0) expire()
      else expiryTimer = setTimeout(checkExpiry, Math.min(remaining, 60_000))
    }
    checkExpiry()
  }

  async function restore() {
    const apiSessionVersion = getApiSessionVersion()
    try {
      const restored = unwrap(await api.GET('/v1/auth/session'))
      if (apiSessionVersion !== getApiSessionVersion()) return
      const restoredPrincipal = unwrap(await api.GET('/v1/auth/me'))
      if (apiSessionVersion !== getApiSessionVersion()) return
      rememberSession(restored, apiSessionVersion)
      setCsrfToken(restored.csrf_token)
      displayName.value = restored.user.display_name
      principal.value = restoredPrincipal
    } catch (error) {
      if (apiSessionVersion !== getApiSessionVersion()) return
      clearLocalState()
      if (!(error instanceof ApiError) || error.status !== 401) throw error
    }
  }

  /** Один bootstrap на навигацию исключает гонки повторного восстановления сессии. */
  async function initialize() {
    if (bootstrapped.value) return
    initialization ??= (async () => {
      config.value = unwrap(await api.GET('/v1/app/config'))
      if (config.value.authentication.browser_session_enabled) await restore()
      bootstrapped.value = true
    })().finally(() => {
      initialization = null
    })
    return initialization
  }

  async function login(username: string, password: string) {
    clearLocalState()
    const apiSessionVersion = getApiSessionVersion()
    try {
      const restored = unwrap(await api.POST('/v1/auth/login', { body: { username, password } }))
      if (apiSessionVersion !== getApiSessionVersion()) return
      const restoredPrincipal = unwrap(await api.GET('/v1/auth/me'))
      if (apiSessionVersion !== getApiSessionVersion()) return
      rememberSession(restored, apiSessionVersion)
      setCsrfToken(restored.csrf_token)
      displayName.value = restored.user.display_name
      principal.value = restoredPrincipal
      publishAuthTransition('login')
    } catch (error) {
      if (apiSessionVersion === getApiSessionVersion()) clearLocalState()
      throw error
    }
  }

  async function logout() {
    logoutWarning.value = ''
    const csrf = session.value?.csrf_token
    // CSRF сохраняется только для этого POST; остальные старые запросы отменяются сразу.
    clearLocalState()
    const apiSessionVersion = getApiSessionVersion()
    sessionNotice.value = 'Сессия завершена. Войдите снова.'
    try {
      const result = await api.POST('/v1/auth/logout', {
        ...(csrf ? { headers: { 'X-CSRF-Token': csrf } } : {}),
      })
      if (!result.response.ok && result.response.status !== 401) unwrap(result)
    } catch {
      if (apiSessionVersion === getApiSessionVersion()) {
        logoutWarning.value = 'Не удалось подтвердить выход на сервере. Локальные данные удалены.'
      }
    } finally {
      if (apiSessionVersion === getApiSessionVersion()) {
        clearLocalState()
        publishAuthTransition('logout')
      }
    }
  }

  return {
    config,
    principal,
    displayName,
    session,
    sessionNotice,
    expire,
    logoutWarning,
    bootstrapped,
    authenticated,
    initialize,
    login,
    logout,
    clear,
  }
})
