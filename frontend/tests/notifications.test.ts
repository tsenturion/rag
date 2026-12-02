import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { useNotifications } from '../src/shared/lib/notifications'

const notices = useNotifications()
beforeEach(() => {
  vi.useFakeTimers()
  Object.defineProperty(document, 'hidden', { configurable: true, value: false })
})
afterEach(() => {
  notices.clear()
  vi.useRealTimers()
})

describe('уведомления', () => {
  it('пауза при фокусе не снимается уходом указателя; затем используется оставшееся время', () => {
    const id = notices.notify('Готово', 'success', 6000)
    vi.advanceTimersByTime(1000)
    notices.pause(id, 'hover')
    notices.pause(id, 'focus')
    notices.resume(id, 'hover')
    vi.advanceTimersByTime(10_000)
    expect(notices.items.value).toHaveLength(1)
    notices.resume(id, 'focus')
    vi.advanceTimersByTime(4999)
    expect(notices.items.value).toHaveLength(1)
    vi.advanceTimersByTime(1)
    expect(notices.items.value).toHaveLength(0)
  })

  it('ошибки остаются до закрытия; очередь ограничена и очищает таймеры', () => {
    const error = notices.notify('Ошибка', 'danger')
    vi.advanceTimersByTime(100_000)
    expect(notices.items.value[0]?.id).toBe(error)
    for (let n = 0; n < 5; n++) notices.notify(`Запись ${n}`)
    expect(notices.items.value).toHaveLength(4)
    notices.clear()
    expect(vi.getTimerCount()).toBe(0)
  })
})
