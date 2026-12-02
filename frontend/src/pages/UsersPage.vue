<script setup lang="ts">
import { computed, onMounted, reactive, ref, watch } from 'vue'
import { ChevronRight, Pencil, Plus, RefreshCw, RotateCcw } from 'lucide-vue-next'
import { useAuthStore } from '../features/auth/store'
import {
  USER_PAGE_SIZE,
  USER_ROLES,
  createUser,
  listUsers,
  updateUser,
  type UserAccount,
  type UserRole,
} from '../features/users/api'
import { canResetPassword, isCurrentUser, selfUpdateError } from '../features/users/rules'
import { ApiError } from '../shared/api/client'
import { useNotifications } from '../shared/lib/notifications'
import UiAlert from '../shared/ui/UiAlert.vue'
import UiBadge from '../shared/ui/UiBadge.vue'
import UiButton from '../shared/ui/UiButton.vue'
import UiCheckbox from '../shared/ui/UiCheckbox.vue'
import UiDialog from '../shared/ui/UiDialog.vue'
import UiTable from '../shared/ui/UiTable.vue'
import UiTextField from '../shared/ui/UiTextField.vue'
import type { TableColumn } from '../shared/ui/table'

const columns: TableColumn[] = [
  { key: 'username', label: 'Логин', sortable: true, width: '180px', mono: true },
  { key: 'display_name', label: 'Имя', sortable: true },
  { key: 'roles', label: 'Роли' },
  { key: 'auth_source', label: 'Источник', width: '110px' },
  { key: 'active', label: 'Состояние', width: '130px' },
  { key: '_actions', label: 'Действия', width: '100px' },
]

const auth = useAuthStore()
const notices = useNotifications()
const users = ref<UserAccount[]>([])
const after = ref('')
const loading = ref(false)
const loadError = ref<unknown>(null)
const createOpen = ref(false)
const editOpen = ref(false)
const mutationBusy = ref(false)
const mutationError = ref('')
const createForm = reactive({
  username: '',
  displayName: '',
  password: '',
  roles: ['viewer'] as UserRole[],
})
const selected = ref<UserAccount | null>(null)
const editDisplayName = ref('')
const editRoles = ref<UserRole[]>([])
const editActive = ref(true)
const resetPassword = ref('')

const principalUsername = computed(() => {
  const principal = auth.principal as (typeof auth.principal & { username?: string }) | null
  return principal?.username || principal?.subject || ''
})
const hasNextPage = computed(() => users.value.length === USER_PAGE_SIZE)
const selectedIsSelf = computed(() =>
  selected.value ? isCurrentUser(selected.value, principalUsername.value) : false,
)
const selfAdminRoleLocked = computed(
  () => selectedIsSelf.value && Boolean(selected.value?.roles.includes('admin')),
)
const selectedCanResetPassword = computed(() =>
  selected.value ? canResetPassword(selected.value) : false,
)

function errorText(error: unknown) {
  return error instanceof ApiError ? error.message : 'Сервер недоступен. Повторите попытку.'
}

async function loadPage(cursor = after.value) {
  loading.value = true
  loadError.value = null
  try {
    users.value = await listUsers(cursor)
    after.value = cursor
  } catch (error) {
    loadError.value = error
  } finally {
    loading.value = false
  }
}

function setRole(roles: UserRole[], role: UserRole, enabled: boolean) {
  if (enabled && !roles.includes(role)) roles.push(role)
  if (!enabled && roles.includes(role)) roles.splice(roles.indexOf(role), 1)
}

function resetCreateForm() {
  createForm.username = ''
  createForm.displayName = ''
  createForm.password = ''
  createForm.roles = ['viewer']
  mutationError.value = ''
}

function openCreate() {
  resetCreateForm()
  createOpen.value = true
}

async function submitCreate() {
  if (!createForm.roles.length) {
    mutationError.value = 'Выберите хотя бы одну роль.'
    return
  }
  mutationBusy.value = true
  mutationError.value = ''
  try {
    await createUser({
      username: createForm.username,
      display_name: createForm.displayName,
      password: createForm.password,
      roles: createForm.roles,
    })
    createOpen.value = false
    resetCreateForm()
    notices.notify('Учётная запись создана.', 'success')
    await loadPage(after.value)
  } catch (error) {
    mutationError.value = errorText(error)
  } finally {
    mutationBusy.value = false
  }
}

function openEdit(user: UserAccount) {
  selected.value = user
  editDisplayName.value = user.display_name
  editRoles.value = [...user.roles].filter((role): role is UserRole =>
    USER_ROLES.includes(role as UserRole),
  )
  editActive.value = user.active
  resetPassword.value = ''
  mutationError.value = ''
  editOpen.value = true
}

function setEditRole(role: UserRole, enabled: boolean) {
  if (selfAdminRoleLocked.value && role === 'admin' && !enabled) return
  setRole(editRoles.value, role, enabled)
}

function rolesText(row: Record<string, unknown>) {
  return Array.isArray(row.roles) ? row.roles.join(', ') || '—' : '—'
}

function openEditRow(row: Record<string, unknown>) {
  openEdit(row as UserAccount)
}

async function submitEdit() {
  if (!selected.value) return
  if (!editRoles.value.length) {
    mutationError.value = 'Выберите хотя бы одну роль.'
    return
  }
  const restriction = selfUpdateError(
    selected.value,
    principalUsername.value,
    editRoles.value,
    editActive.value,
  )
  if (restriction) {
    mutationError.value = restriction
    return
  }
  mutationBusy.value = true
  mutationError.value = ''
  try {
    await updateUser(selected.value.username, {
      display_name: editDisplayName.value,
      roles: editRoles.value,
      active: editActive.value,
      ...(resetPassword.value ? { password: resetPassword.value } : {}),
    })
    resetPassword.value = ''
    editOpen.value = false
    notices.notify('Изменения сохранены.', 'success')
    await loadPage(after.value)
  } catch (error) {
    mutationError.value = errorText(error)
  } finally {
    mutationBusy.value = false
  }
}

watch(createOpen, (open) => {
  if (!open) resetCreateForm()
})
watch(editOpen, (open) => {
  if (!open) {
    resetPassword.value = ''
    mutationError.value = ''
  }
})

onMounted(() => void loadPage(''))
</script>

<template>
  <section aria-label="Пользователи">
    <header class="page-heading">
      <h1>Пользователи</h1>
      <div class="ui-panel__actions">
        <UiButton icon-only label="Обновить" :busy="loading" @click="loadPage()">
          <template #icon><RefreshCw :size="18" /></template>
        </UiButton>
        <UiButton variant="primary" @click="openCreate">
          <template #icon><Plus :size="18" /></template>
          Создать
        </UiButton>
      </div>
    </header>

    <UiAlert v-if="loadError" tone="danger" title="Не удалось загрузить пользователей">
      <p>{{ errorText(loadError) }}</p>
      <p v-if="loadError instanceof ApiError && loadError.requestId">
        Запрос: {{ loadError.requestId }}
      </p>
    </UiAlert>

    <UiTable
      v-else
      :columns="columns"
      :rows="users"
      caption="Пользователи"
      row-key="username"
      :busy="loading"
      empty-text="Пользователей на этой странице нет."
    >
      <template #cell-username="{ row }">
        {{ row.username }}<span v-if="row.username === principalUsername"> (вы)</span>
      </template>
      <template #cell-roles="{ row }">{{ rolesText(row) }}</template>
      <template #cell-auth_source="{ row }">
        {{ row.auth_source === 'local' ? 'Локальный' : 'OIDC' }}
      </template>
      <template #cell-active="{ row }">
        <UiBadge :tone="row.active ? 'success' : 'danger'">
          {{ row.active ? 'Активен' : 'Заблокирован' }}
        </UiBadge>
      </template>
      <template #cell-_actions="{ row }">
        <UiButton icon-only :label="`Изменить: ${row.username}`" @click="openEditRow(row)">
          <template #icon><Pencil :size="18" /></template>
        </UiButton>
      </template>
    </UiTable>

    <div v-if="!loadError" class="ui-panel__footer" aria-label="Пагинация">
      <UiButton :disabled="loading || !after" @click="loadPage('')">
        <template #icon><RotateCcw :size="18" /></template>
        Сначала
      </UiButton>
      <UiButton :disabled="loading || !hasNextPage" @click="loadPage(users.at(-1)?.username || '')">
        Дальше
        <template #icon><ChevronRight :size="18" /></template>
      </UiButton>
    </div>

    <UiDialog v-model:open="createOpen" title="Новая учётная запись" :busy="mutationBusy">
      <form id="create-user-form" class="login-form" @submit.prevent="submitCreate">
        <UiAlert v-if="mutationError" tone="danger">{{ mutationError }}</UiAlert>
        <UiTextField
          v-model="createForm.username"
          label="Логин"
          autocomplete="off"
          required
          maxlength="128"
          pattern="[\p{L}\p{N}_.@+\-]+"
          :disabled="mutationBusy"
        />
        <UiTextField
          v-model="createForm.displayName"
          label="Отображаемое имя"
          required
          maxlength="200"
          :disabled="mutationBusy"
        />
        <UiTextField
          v-model="createForm.password"
          label="Пароль"
          hint="От 12 до 1024 символов."
          type="password"
          autocomplete="new-password"
          required
          minlength="12"
          maxlength="1024"
          :disabled="mutationBusy"
        />
        <fieldset>
          <legend>Роли</legend>
          <UiCheckbox
            v-for="role in USER_ROLES"
            :key="role"
            :model-value="createForm.roles.includes(role)"
            :label="role"
            :disabled="mutationBusy"
            @update:model-value="setRole(createForm.roles, role, $event)"
          />
        </fieldset>
      </form>
      <template #footer>
        <UiButton :disabled="mutationBusy" @click="createOpen = false">Отмена</UiButton>
        <UiButton variant="primary" type="submit" form="create-user-form" :busy="mutationBusy">
          Создать
        </UiButton>
      </template>
    </UiDialog>

    <UiDialog
      v-model:open="editOpen"
      :title="`Изменение: ${selected?.username || ''}`"
      :description="selectedIsSelf ? 'Собственная учётная запись' : ''"
      :busy="mutationBusy"
    >
      <form id="edit-user-form" class="login-form" @submit.prevent="submitEdit">
        <UiAlert v-if="mutationError" tone="danger">{{ mutationError }}</UiAlert>
        <UiAlert v-if="selectedIsSelf" tone="info">
          Собственную учётную запись нельзя заблокировать или лишить роли admin.
        </UiAlert>
        <UiTextField
          v-model="editDisplayName"
          label="Отображаемое имя"
          required
          maxlength="200"
          :disabled="mutationBusy"
        />
        <fieldset>
          <legend>Роли</legend>
          <UiCheckbox
            v-for="role in USER_ROLES"
            :key="role"
            :model-value="editRoles.includes(role)"
            :label="role"
            :disabled="mutationBusy || (selfAdminRoleLocked && role === 'admin')"
            @update:model-value="setEditRole(role, $event)"
          />
        </fieldset>
        <UiCheckbox
          v-model="editActive"
          label="Учётная запись активна"
          :disabled="mutationBusy || selectedIsSelf"
        />
        <UiTextField
          v-if="selectedCanResetPassword"
          v-model="resetPassword"
          label="Новый пароль"
          hint="Оставьте пустым, если пароль менять не нужно. Минимум 12 символов."
          type="password"
          autocomplete="new-password"
          minlength="12"
          maxlength="1024"
          :disabled="mutationBusy"
        />
        <UiAlert v-else tone="info">Пароль OIDC-пользователя изменяется у провайдера.</UiAlert>
      </form>
      <template #footer>
        <UiButton :disabled="mutationBusy" @click="editOpen = false">Отмена</UiButton>
        <UiButton variant="primary" type="submit" form="edit-user-form" :busy="mutationBusy">
          Сохранить
        </UiButton>
      </template>
    </UiDialog>
  </section>
</template>
