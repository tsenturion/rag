<script setup lang="ts">
import { computed, ref } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { LogIn } from 'lucide-vue-next'
import { useAuthStore } from '../features/auth/store'
import { ApiError } from '../shared/api/client'
import { safeReturnPath } from '../app/navigation'
import UiTextField from '../shared/ui/UiTextField.vue'
import UiButton from '../shared/ui/UiButton.vue'
import UiAlert from '../shared/ui/UiAlert.vue'

const auth = useAuthStore()
const route = useRoute()
const router = useRouter()
const username = ref('')
const password = ref('')
const busy = ref(false)
const error = ref('')
const oidcHref = computed(() => {
  const base = (import.meta.env.VITE_API_BASE_URL || '').replace(/\/$/, '')
  return `${base}/v1/auth/oidc/start?${new URLSearchParams({ next: safeReturnPath(route.query.next) })}`
})
const providerError = computed(
  () =>
    ({
      failed: 'Не удалось подтвердить вход. Повторите попытку.',
      unavailable: 'Сервис корпоративного входа временно недоступен.',
    })[String(route.query.auth_error) as 'failed' | 'unavailable'] || '',
)

async function submit() {
  if (busy.value) return
  busy.value = true
  error.value = ''
  try {
    await auth.login(username.value, password.value)
    await router.replace(safeReturnPath(route.query.next))
  } catch (caught) {
    error.value =
      caught instanceof ApiError && caught.status === 401
        ? 'Неверное имя пользователя или пароль.'
        : caught instanceof ApiError
          ? caught.message
          : 'Не удалось подключиться к серверу.'
  } finally {
    password.value = ''
    busy.value = false
  }
}
</script>

<template>
  <main class="login-layout">
    <h1>Инженерная поддержка</h1>
    <UiAlert v-if="auth.logoutWarning" tone="danger">{{ auth.logoutWarning }}</UiAlert>
    <UiAlert v-if="auth.sessionNotice" tone="info">{{ auth.sessionNotice }}</UiAlert>
    <UiAlert v-if="providerError" tone="danger">{{ providerError }}</UiAlert>
    <div v-if="auth.config?.authentication.oidc_login_enabled" class="identity-login">
      <a :href="oidcHref" class="ui-button ui-button--primary"
        ><LogIn :size="18" aria-hidden="true" />{{ auth.config.authentication.oidc_label }}</a
      >
    </div>
    <form
      v-if="
        auth.config?.authentication.browser_session_enabled &&
        auth.config.authentication.local_login_enabled !== false
      "
      class="login-form"
      @submit.prevent="submit"
    >
      <h2>Вход</h2>
      <UiTextField
        id="username"
        v-model="username"
        label="Имя пользователя"
        name="username"
        autocomplete="username"
        required
        maxlength="128"
        :disabled="busy"
      />
      <UiTextField
        id="password"
        v-model="password"
        label="Пароль"
        name="password"
        type="password"
        autocomplete="current-password"
        required
        maxlength="1024"
        :disabled="busy"
      />
      <UiAlert v-if="error" tone="danger">{{ error }}</UiAlert>
      <UiButton type="submit" variant="primary" :busy="busy">
        <template #icon><LogIn :size="18" /></template>{{ busy ? 'Вход…' : 'Войти' }}
      </UiButton>
    </form>
    <p v-else-if="!auth.config?.authentication.oidc_login_enabled" role="alert">
      Браузерный вход отключён администратором.
    </p>
  </main>
</template>
