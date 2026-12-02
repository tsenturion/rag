<script setup lang="ts">
import { computed, nextTick, onMounted, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { ArrowDown, MessageSquarePlus, RefreshCw, Send, Square, Trash2 } from 'lucide-vue-next'
import ChatMessage from '../features/chat/ChatMessage.vue'
import { useChat } from '../features/chat/useChat'
import { useAuthStore } from '../features/auth/store'
import UiAlert from '../shared/ui/UiAlert.vue'
import UiButton from '../shared/ui/UiButton.vue'
import UiDialog from '../shared/ui/UiDialog.vue'
import UiTextField from '../shared/ui/UiTextField.vue'
import '../features/chat/chat.css'

const auth = useAuthStore()
const chat = useChat()
const route = useRoute()
const router = useRouter()

const draft = ref('')
const messageList = ref<HTMLElement | null>(null)
const followMessages = ref(true)
const deleteId = ref<string | null>(null)
const creating = ref(false)
const deleting = ref(false)
const actionError = ref('')

const permissions = computed(() => auth.principal?.permissions || [])
const canSend = computed(() => permissions.value.includes('chat:write'))
const canDelete = computed(() => permissions.value.includes('session:delete'))
const canReadReviews = computed(() => permissions.value.includes('review:read'))
const requestMaxChars = computed(() => auth.config?.limits.request_max_chars || 10_000)
const routeConversationId = computed(() => {
  const value = route.params.conversationId
  return typeof value === 'string' ? value : null
})
const currentConversationId = computed(
  () => chat.detail.value?.conversation.id || routeConversationId.value,
)
const hasActiveTurn = computed(() => Boolean(chat.detail.value?.active_turn))
const waiting = computed(
  () => chat.sending.value || ['sending', 'started', 'unknown'].includes(chat.phase.value),
)
const sendDisabled = computed(
  () =>
    !canSend.value ||
    !currentConversationId.value ||
    hasActiveTurn.value ||
    waiting.value ||
    !draft.value.trim() ||
    draft.value.length > requestMaxChars.value,
)
const draftError = computed(() =>
  draft.value.length > requestMaxChars.value
    ? `Сообщение длиннее допустимого на ${draft.value.length - requestMaxChars.value} символов.`
    : '',
)
const phaseText = computed(() => {
  if (chat.phase.value === 'sending') return 'Запрос отправляется'
  if (chat.phase.value === 'started') return 'Запрос выполняется'
  if (chat.phase.value === 'unknown') return 'Ожидаем подтверждение результата'
  return ''
})
const deleteConversation = computed<{ title?: string } | undefined>(() =>
  chat.conversations.value.find((item: { id: string }) => item.id === deleteId.value),
)

function conversationPath(id: string) {
  return `/conversations/${encodeURIComponent(id)}`
}

async function selectConversation(id: string) {
  if (id !== routeConversationId.value) {
    await router.push(conversationPath(id))
    return
  }
  await chat.openConversation(id)
  followMessages.value = true
  await scrollToBottom('auto')
}

async function createConversation() {
  creating.value = true
  actionError.value = ''
  try {
    const created = await chat.createConversation()
    const createdId = created?.id
    if (createdId) await selectConversation(createdId)
  } catch {
    actionError.value = 'Не удалось создать диалог.'
  } finally {
    creating.value = false
  }
}

async function confirmDelete() {
  const id = deleteId.value
  if (!id) return
  deleting.value = true
  actionError.value = ''
  try {
    await chat.deleteConversation(id)
    deleteId.value = null
    if (id !== currentConversationId.value) return

    const next = chat.conversations.value[0]
    if (next) await selectConversation(next.id)
    else await router.push('/conversations')
  } catch {
    actionError.value = 'Не удалось удалить диалог.'
  } finally {
    deleting.value = false
  }
}

function updateFollowState() {
  const element = messageList.value
  if (!element) return
  followMessages.value = element.scrollHeight - element.scrollTop - element.clientHeight < 120
}

async function scrollToBottom(behavior: 'auto' | 'smooth' = 'smooth') {
  await nextTick()
  messageList.value?.scrollTo({ top: messageList.value.scrollHeight, behavior })
  followMessages.value = true
}

async function loadOlder() {
  const element = messageList.value
  const previousHeight = element?.scrollHeight || 0
  const previousTop = element?.scrollTop || 0
  followMessages.value = false
  await chat.loadOlder()
  await nextTick()
  if (element) element.scrollTop = previousTop + element.scrollHeight - previousHeight
}

async function send() {
  const text = draft.value.trim()
  if (!text || sendDisabled.value) return
  actionError.value = ''
  try {
    followMessages.value = true
    await scrollToBottom()
    await chat.sendMessage(text)
    if (chat.phase.value === 'completed' && draft.value.trim() === text) draft.value = ''
    if (followMessages.value) await scrollToBottom()
  } catch {
    actionError.value = 'Не удалось отправить сообщение.'
  }
}

async function refreshConversation() {
  actionError.value = ''
  try {
    await chat.refreshConversation()
  } catch {
    actionError.value = 'Не удалось обновить диалог.'
  }
}

function handleComposerKeydown(event: KeyboardEvent) {
  if (event.key !== 'Enter' || event.shiftKey || event.isComposing) return
  event.preventDefault()
  void send()
}

watch(
  () => {
    const messages = chat.detail.value?.messages || []
    const last = messages.at(-1)
    return [messages.length, last?.id, last?.status, last?.content.length, chat.phase.value]
  },
  async () => {
    if (followMessages.value) await scrollToBottom()
  },
)

watch(routeConversationId, async (id, previous) => {
  if (id && id !== previous && id !== chat.detail.value?.conversation.id) {
    await chat.openConversation(id)
    followMessages.value = true
    await scrollToBottom('auto')
  }
})

onMounted(async () => {
  await chat.loadList()
  if (routeConversationId.value) await chat.openConversation(routeConversationId.value)
  else if (chat.conversations.value[0]) await selectConversation(chat.conversations.value[0].id)
})
</script>

<template>
  <div class="chat-page">
    <header class="chat-page__heading">
      <div>
        <h1>Диалоги</h1>
        <p>{{ auth.principal?.subject }}</p>
      </div>
      <UiButton :busy="creating" :disabled="!canSend" variant="primary" @click="createConversation">
        <template #icon><MessageSquarePlus :size="18" /></template>
        Новый диалог
      </UiButton>
    </header>

    <UiAlert
      v-if="actionError || chat.error.value"
      tone="danger"
      title="Не удалось выполнить запрос"
    >
      {{ actionError || chat.error.value?.message }}
    </UiAlert>

    <div class="chat-workspace">
      <aside class="chat-sidebar" aria-label="Список диалогов">
        <div class="chat-sidebar__header">
          <h2>Недавние</h2>
          <UiButton
            icon-only
            variant="quiet"
            label="Обновить список"
            :busy="chat.loadingList.value"
            @click="chat.loadList()"
          >
            <template #icon><RefreshCw :size="17" /></template>
          </UiButton>
        </div>

        <p
          v-if="!chat.loadingList.value && !chat.conversations.value.length"
          class="chat-sidebar__empty"
        >
          Диалогов пока нет
        </p>
        <ul class="chat-conversations">
          <li v-for="conversation in chat.conversations.value" :key="conversation.id">
            <button
              type="button"
              :class="[
                'chat-conversation',
                { 'chat-conversation--active': conversation.id === currentConversationId },
              ]"
              :aria-current="conversation.id === currentConversationId ? 'page' : undefined"
              @click="selectConversation(conversation.id)"
            >
              <strong>{{ conversation.title || 'Без названия' }}</strong>
              <span>{{ conversation.preview || 'Пустой диалог' }}</span>
              <small>{{ conversation.message_count }} сообщ.</small>
            </button>
            <UiButton
              v-if="canDelete"
              icon-only
              variant="quiet"
              label="Удалить диалог"
              :disabled="conversation.id === currentConversationId && hasActiveTurn"
              @click="deleteId = conversation.id"
            >
              <template #icon><Trash2 :size="16" /></template>
            </UiButton>
          </li>
        </ul>
        <UiButton
          v-if="chat.nextCursor.value"
          class="chat-sidebar__more"
          :busy="chat.loadingList.value"
          @click="chat.loadList(true)"
        >
          <span>Показать ещё</span>
        </UiButton>
      </aside>

      <main class="chat-main">
        <div v-if="chat.loadingDetail.value" class="chat-state" role="status">
          Загрузка диалога…
        </div>
        <div v-else-if="!chat.detail.value" class="chat-state">
          <p>Выберите диалог или создайте новый.</p>
        </div>
        <template v-else>
          <header class="chat-main__header">
            <div>
              <h2>{{ chat.detail.value.conversation.title || 'Без названия' }}</h2>
              <span>{{ chat.detail.value.conversation.message_count }} сообщ.</span>
            </div>
            <UiButton
              icon-only
              variant="quiet"
              label="Обновить диалог"
              :busy="chat.loadingDetail.value"
              @click="refreshConversation"
            >
              <template #icon><RefreshCw :size="17" /></template>
            </UiButton>
          </header>

          <div ref="messageList" class="chat-messages" tabindex="0" @scroll="updateFollowState">
            <UiButton
              v-if="chat.detail.value.next_cursor"
              class="chat-messages__older"
              :busy="chat.loadingOlder.value"
              @click="loadOlder"
            >
              <span>Загрузить предыдущие сообщения</span>
            </UiButton>
            <p v-if="!chat.detail.value.messages.length" class="chat-messages__empty">
              Начните диалог с сообщения.
            </p>
            <ChatMessage
              v-for="message in chat.detail.value.messages"
              :key="message.id"
              :message="message"
              :can-read-reviews="canReadReviews"
              :load-review="chat.loadReview"
            />
          </div>

          <UiButton
            v-if="!followMessages"
            class="chat-scroll-down"
            icon-only
            label="К новым сообщениям"
            @click="scrollToBottom()"
          >
            <template #icon><ArrowDown :size="18" /></template>
          </UiButton>

          <div v-if="chat.notice.value" class="chat-notice" role="status">
            {{ chat.notice.value }}
          </div>
          <div v-if="phaseText" class="chat-progress" role="status">
            <span>{{ phaseText }}</span>
            <span v-if="chat.requestId.value">Запрос {{ chat.requestId.value }}</span>
          </div>
          <div v-if="hasActiveTurn && !waiting" class="chat-progress" role="status">
            Результат запроса пока не сохранён. Обновите диалог перед новой отправкой.
          </div>

          <form class="chat-composer" @submit.prevent="send">
            <UiTextField
              v-model="draft"
              multiline
              :rows="3"
              label="Сообщение"
              :error="draftError"
              :maxlength="requestMaxChars + 1"
              :disabled="!canSend || hasActiveTurn"
              title="Enter — отправить, Shift+Enter — новая строка"
              @keydown="handleComposerKeydown"
            />
            <div class="chat-composer__actions">
              <span>{{ draft.length }} / {{ requestMaxChars }}</span>
              <UiButton v-if="waiting" variant="secondary" @click="chat.stopWaiting()">
                <template #icon><Square :size="16" /></template>
                Прекратить ожидание
              </UiButton>
              <UiButton v-else type="submit" variant="primary" :disabled="sendDisabled">
                <template #icon><Send :size="17" /></template>
                Отправить
              </UiButton>
            </div>
          </form>
        </template>
      </main>
    </div>

    <UiDialog
      :open="Boolean(deleteId)"
      title="Удалить диалог?"
      :description="deleteConversation?.title || 'Без названия'"
      :busy="deleting"
      @update:open="
        (value) => {
          if (!value) deleteId = null
        }
      "
    >
      <p>Сообщения этого диалога будут удалены без возможности восстановления.</p>
      <template #footer>
        <UiButton :disabled="deleting" @click="deleteId = null">Отмена</UiButton>
        <UiButton variant="danger" :busy="deleting" @click="confirmDelete">Удалить</UiButton>
      </template>
    </UiDialog>
  </div>
</template>
