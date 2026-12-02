<script setup lang="ts">
import { onBeforeUnmount, onMounted } from 'vue'
import { X, CircleCheck, Info, TriangleAlert, CircleAlert } from 'lucide-vue-next'
import { useNotifications, type NotificationTone } from '../lib/notifications'
import UiButton from './UiButton.vue'

const notices = useNotifications()
const icons = { success: CircleCheck, info: Info, warning: TriangleAlert, danger: CircleAlert }
function icon(tone: NotificationTone) {
  return icons[tone]
}
function visibility() {
  for (const item of notices.items.value) {
    if (document.hidden) notices.pause(item.id, 'visibility')
    else notices.resume(item.id, 'visibility')
  }
}
function dismiss(id: number, event: MouseEvent) {
  const item = (event.currentTarget as HTMLElement).closest('li')
  const next = item?.nextElementSibling || item?.previousElementSibling
  notices.dismiss(id)
  if (next) next.querySelector<HTMLButtonElement>('button')?.focus()
  else document.querySelector<HTMLElement>('#main-content h1')?.focus()
}
onMounted(() => document.addEventListener('visibilitychange', visibility))
onBeforeUnmount(() => document.removeEventListener('visibilitychange', visibility))
</script>

<template>
  <aside class="ui-notifications" aria-label="Уведомления">
    <ul>
      <li
        v-for="item in notices.items.value"
        :key="item.id"
        :class="['ui-toast', `ui-toast--${item.tone}`]"
        @mouseenter="notices.pause(item.id, 'hover')"
        @mouseleave="notices.resume(item.id, 'hover')"
        @focusin="notices.pause(item.id, 'focus')"
        @focusout="notices.resume(item.id, 'focus')"
      >
        <component :is="icon(item.tone)" :size="20" aria-hidden="true" />
        <p :role="item.tone === 'danger' ? 'alert' : 'status'">{{ item.message }}</p>
        <UiButton
          icon-only
          variant="quiet"
          label="Закрыть уведомление"
          @click="dismiss(item.id, $event)"
        >
          <template #icon><X :size="18" /></template>
        </UiButton>
      </li>
    </ul>
  </aside>
</template>
