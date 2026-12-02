<script setup lang="ts">
import { onMounted, ref } from 'vue'
import { useRouter } from 'vue-router'
import { KeyRound, LogOut, RefreshCw, X } from 'lucide-vue-next'
import { useAuthStore } from '../features/auth/store'
import { api, ApiError, unwrap } from '../shared/api/client'
import type { components } from '../shared/api/schema'
import UiPanel from '../shared/ui/UiPanel.vue'
import UiAlert from '../shared/ui/UiAlert.vue'
import UiButton from '../shared/ui/UiButton.vue'
import UiBadge from '../shared/ui/UiBadge.vue'
import UiTextField from '../shared/ui/UiTextField.vue'
import UiTable from '../shared/ui/UiTable.vue'
import UiDialog from '../shared/ui/UiDialog.vue'
import { useNotifications } from '../shared/lib/notifications'

const auth = useAuthStore()
const router = useRouter()
const notices = useNotifications()
const sessions = ref<components['schemas']['SessionInfo'][]>([])
const loading = ref(false)
const busy = ref(false)
const error = ref('')
const passwordError = ref('')
const oldPassword = ref('')
const newPassword = ref('')
const confirmation = ref('')
const confirmAll = ref(false)
const columns = [
  { key: 'auth_method', label: 'Способ входа', width: '160px' },
  { key: 'created_at', label: 'Создана' },
  { key: 'expires_at', label: 'Действует до' },
  { key: '_actions', label: 'Действие', width: '120px' },
]
const date = (value: unknown) => new Date(Number(value) * 1000).toLocaleString('ru-RU')
async function load() {
  loading.value = true
  error.value = ''
  try {
    sessions.value = unwrap(await api.GET('/v1/auth/sessions'))
  } catch (caught) {
    error.value = caught instanceof ApiError ? caught.message : 'Не удалось загрузить сессии.'
  } finally {
    loading.value = false
  }
}
async function revoke(id: string, current: boolean) {
  busy.value = true
  try {
    unwrap(
      await api.DELETE('/v1/auth/sessions/{session_id}', { params: { path: { session_id: id } } }),
    )
    if (current) {
      auth.clear()
      await router.replace('/login')
    } else {
      notices.notify('Сессия отозвана.', 'success')
      await load()
    }
  } catch (caught) {
    error.value = caught instanceof ApiError ? caught.message : 'Не удалось отозвать сессию.'
  } finally {
    busy.value = false
  }
}
async function logoutAll() {
  busy.value = true
  try {
    unwrap(await api.POST('/v1/auth/logout-all'))
    confirmAll.value = false
    auth.clear()
    await router.replace('/login')
  } catch (caught) {
    error.value = caught instanceof ApiError ? caught.message : 'Не удалось завершить сессии.'
  } finally {
    busy.value = false
  }
}
async function changePassword() {
  passwordError.value = ''
  if (newPassword.value !== confirmation.value) {
    passwordError.value = 'Пароли не совпадают.'
    return
  }
  busy.value = true
  try {
    unwrap(
      await api.POST('/v1/auth/password', {
        body: { current_password: oldPassword.value, new_password: newPassword.value },
      }),
    )
    auth.clear()
    auth.sessionNotice = 'Пароль изменён. Выполните повторный вход.'
    await router.replace('/login')
  } catch (caught) {
    passwordError.value =
      caught instanceof ApiError && caught.status === 400
        ? 'Текущий пароль неверен.'
        : caught instanceof ApiError
          ? caught.message
          : 'Не удалось изменить пароль.'
  } finally {
    oldPassword.value = ''
    newPassword.value = ''
    confirmation.value = ''
    busy.value = false
  }
}
onMounted(load)
</script>

<template>
  <section>
    <h1>Учётная запись</h1>
    <UiPanel title="Профиль">
      <dl class="ui-record">
        <div>
          <dt>Имя</dt>
          <dd>{{ auth.displayName }}</dd>
        </div>
        <div>
          <dt>Идентификатор</dt>
          <dd>{{ auth.principal?.subject }}</dd>
        </div>
        <div>
          <dt>Роли</dt>
          <dd>{{ auth.principal?.roles?.join(', ') }}</dd>
        </div>
      </dl>
    </UiPanel>
    <UiPanel title="Активные сессии">
      <template #actions>
        <UiButton icon-only label="Обновить сессии" :busy="loading" @click="load">
          <template #icon><RefreshCw :size="18" /></template>
        </UiButton>
      </template>
      <UiAlert v-if="error" tone="danger">{{ error }}</UiAlert>
      <UiTable :columns="columns" :rows="sessions" caption="Активные сессии" :busy="loading">
        <template #cell-auth_method="{ row }">
          {{ row.auth_method === 'oidc' ? 'Корпоративный' : 'Пароль' }}
          <UiBadge v-if="row.current">Текущая</UiBadge>
        </template>
        <template #cell-created_at="{ value }">{{ date(value) }}</template>
        <template #cell-expires_at="{ value }">{{ date(value) }}</template>
        <template #cell-_actions="{ row }">
          <UiButton
            icon-only
            :label="row.current ? 'Выйти из текущей сессии' : 'Отозвать сессию'"
            :disabled="busy"
            @click="revoke(String(row.id), Boolean(row.current))"
          >
            <template #icon><X :size="18" /></template>
          </UiButton>
        </template>
      </UiTable>
      <template #footer>
        <UiButton :disabled="busy" @click="confirmAll = true">
          <template #icon><LogOut :size="18" /></template>Выйти со всех устройств
        </UiButton>
      </template>
    </UiPanel>
    <UiPanel v-if="auth.session?.user.auth_source !== 'oidc'" title="Смена пароля">
      <form class="account-password-form" @submit.prevent="changePassword">
        <UiTextField
          v-model="oldPassword"
          type="password"
          label="Текущий пароль"
          autocomplete="current-password"
          required
          maxlength="1024"
          :disabled="busy"
        />
        <UiTextField
          v-model="newPassword"
          type="password"
          label="Новый пароль"
          autocomplete="new-password"
          required
          minlength="12"
          maxlength="1024"
          hint="Не менее 12 символов."
          :disabled="busy"
        />
        <UiTextField
          v-model="confirmation"
          type="password"
          label="Повторите новый пароль"
          autocomplete="new-password"
          required
          maxlength="1024"
          :disabled="busy"
        />
        <UiAlert v-if="passwordError" tone="danger">{{ passwordError }}</UiAlert>
        <UiButton type="submit" variant="primary" :busy="busy">
          <template #icon><KeyRound :size="18" /></template>Изменить пароль
        </UiButton>
      </form>
    </UiPanel>
    <UiAlert v-else tone="info">Паролем управляет ваш провайдер корпоративного входа.</UiAlert>
    <UiDialog v-model:open="confirmAll" title="Завершить все сессии?" :busy="busy">
      <p>Включая текущую. Для продолжения потребуется повторный вход.</p>
      <UiAlert v-if="error" tone="danger">{{ error }}</UiAlert>
      <template #footer>
        <UiButton :disabled="busy" @click="confirmAll = false">Отмена</UiButton>
        <UiButton variant="danger" :busy="busy" @click="logoutAll">
          <template #icon><LogOut :size="18" /></template>Выйти со всех устройств
        </UiButton>
      </template>
    </UiDialog>
  </section>
</template>
