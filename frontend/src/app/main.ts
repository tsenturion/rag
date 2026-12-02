import { createApp, watch } from 'vue'
import { createPinia } from 'pinia'
import { VueQueryPlugin } from '@tanstack/vue-query'
import App from './App.vue'
import { router } from './router'
import { useAuthStore } from '../features/auth/store'
import { setApiDiagnosticHandler, setUnauthorizedHandler } from '../shared/api/client'
import { queryClient } from '../shared/lib/queryClient'
import { reportApiError, reportBrowserError } from '../shared/lib/browserDiagnostics'
import { useNotifications } from '../shared/lib/notifications'
import './styles.css'

const app = createApp(App)
const pinia = createPinia()
app.use(pinia)
app.use(VueQueryPlugin, { queryClient })
app.use(router)

const auth = useAuthStore(pinia)
const notifications = useNotifications()
function report(category: 'vue_error' | 'unhandled_rejection') {
  notifications.notify('Ошибка интерфейса. Обновите страницу.', 'danger')
  if (auth.principal?.permissions?.includes('chat:write')) {
    void reportBrowserError(category, router.currentRoute.value.path)
  }
}
app.config.errorHandler = () => report('vue_error')
window.addEventListener('unhandledrejection', () => report('unhandled_rejection'))
setUnauthorizedHandler(() => {
  if (auth.authenticated) auth.expire()
  notifications.clear()
})
setApiDiagnosticHandler((event) => {
  if (auth.principal?.permissions?.includes('chat:write')) {
    void reportApiError(event, router.currentRoute.value.path)
  }
})
watch(
  () => auth.sessionNotice,
  (notice) => {
    if (notice && !auth.authenticated && router.currentRoute.value.name !== 'login') {
      void router.replace({ name: 'login', query: { next: router.currentRoute.value.path } })
    }
  },
)

app.mount('#app')
