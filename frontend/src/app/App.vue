<script setup lang="ts">
import { computed, nextTick, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { LogOut, PanelsTopLeft } from 'lucide-vue-next'
import { useAuthStore } from '../features/auth/store'
import { canAccess, screens } from './navigation'
import UiButton from '../shared/ui/UiButton.vue'
import UiSelect from '../shared/ui/UiSelect.vue'
import UiNotifications from '../shared/ui/UiNotifications.vue'
import { useAppearance } from '../shared/lib/appearance'
import { useNotifications } from '../shared/lib/notifications'

const auth = useAuthStore()
const route = useRoute()
const router = useRouter()
const { theme, appearanceOptions } = useAppearance()
const notices = useNotifications()
const navigation = computed(() =>
  screens.filter((screen) =>
    canAccess(screen, auth.principal?.permissions || [], auth.config?.features || {}),
  ),
)
async function logout() {
  notices.clear()
  await auth.logout()
  await router.replace('/login')
}
watch(
  () => route.fullPath,
  async () => {
    await nextTick()
    const heading = document.querySelector<HTMLElement>('#main-content h1')
    if (heading) {
      heading.tabIndex = -1
      heading.focus({ preventScroll: true })
      document.title = `${heading.textContent?.trim()} — Инженерная поддержка`
    }
  },
)
</script>

<template>
  <a href="#main-content" class="skip-link">К содержимому</a>
  <div v-if="auth.authenticated && route.path !== '/login'" class="workspace">
    <aside class="sidebar">
      <div class="brand"><PanelsTopLeft :size="22" /><span>Инженерная поддержка</span></div>
      <nav aria-label="Основные разделы">
        <RouterLink v-for="screen in navigation" :key="screen.path" :to="screen.path">
          {{ screen.title }}
        </RouterLink>
      </nav>
      <UiSelect
        v-model="theme"
        label="Оформление"
        :options="appearanceOptions"
        class="appearance-control"
      />
      <div class="identity">
        <span>{{ auth.displayName || auth.principal?.subject }}</span
        ><UiButton icon-only label="Выйти" @click="logout">
          <template #icon><LogOut :size="18" /></template>
        </UiButton>
      </div>
    </aside>
    <main id="main-content" class="content" tabindex="-1"><RouterView :key="route.path" /></main>
  </div>
  <div v-else id="main-content" tabindex="-1"><RouterView /></div>
  <UiNotifications />
</template>
