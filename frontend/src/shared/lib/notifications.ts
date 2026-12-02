import { readonly, ref } from 'vue'

export type NotificationTone = 'success' | 'info' | 'warning' | 'danger'
export type Notification = { id: number; message: string; tone: NotificationTone }
const items = ref<Notification[]>([])
const timers = new Map<
  number,
  {
    handle?: ReturnType<typeof setTimeout>
    remaining: number
    started: number
    paused: boolean
    reasons: Set<string>
  }
>()
let nextId = 0

function resume(id: number, reason = 'manual') {
  const timer = timers.get(id)
  if (!timer) return
  timer.reasons.delete(reason)
  if (timer.reasons.size || !timer.paused || timer.remaining <= 0) return
  timer.paused = false
  timer.started = Date.now()
  timer.handle = setTimeout(() => dismiss(id), timer.remaining)
}

function pause(id: number, reason = 'manual') {
  const timer = timers.get(id)
  if (!timer) return
  timer.reasons.add(reason)
  if (timer.paused || timer.remaining <= 0) return
  clearTimeout(timer.handle)
  delete timer.handle
  timer.remaining = Math.max(1, timer.remaining - (Date.now() - timer.started))
  timer.paused = true
}

function dismiss(id: number) {
  const timer = timers.get(id)
  if (timer) clearTimeout(timer.handle)
  timers.delete(id)
  items.value = items.value.filter((item) => item.id !== id)
}

/** Ошибки остаются до закрытия; остальные сообщения не исчезают во время чтения или фокуса. */
function notify(
  message: string,
  tone: NotificationTone = 'info',
  duration = tone === 'danger' ? 0 : 6000,
) {
  const id = ++nextId
  if (items.value.length >= 4) dismiss(items.value[0]!.id)
  items.value.push({ id, message, tone })
  timers.set(id, {
    remaining: duration,
    started: Date.now(),
    paused: true,
    reasons: new Set(typeof document !== 'undefined' && document.hidden ? ['visibility'] : []),
  })
  resume(id)
  return id
}

function clear() {
  for (const item of items.value) dismiss(item.id)
}

export function useNotifications() {
  return { items: readonly(items), notify, dismiss, pause, resume, clear }
}
