let version = 0
const listeners = new Set<() => void>()

/** Версия отделяет запросы старого аккаунта даже тогда, когда fetch не поддержал отмену. */
export function getApiSessionVersion() {
  return version
}

/** Смена identity отменяет активные запросы и наблюдение за пользовательскими операциями. */
export function resetApiSession() {
  version += 1
  for (const listener of [...listeners]) {
    try {
      listener()
    } catch {
      // Ошибка одного наблюдателя не должна мешать отзыву остальных запросов.
    }
  }
}

export function subscribeApiSessionReset(listener: () => void) {
  listeners.add(listener)
  return () => listeners.delete(listener)
}
