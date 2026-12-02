<script setup lang="ts">
import { computed, onBeforeUnmount, ref, watch } from 'vue'
import { ExternalLink, FileText, RefreshCw } from 'lucide-vue-next'
import UiButton from '../../shared/ui/UiButton.vue'
import UiDialog from '../../shared/ui/UiDialog.vue'
import UiRecordDetails from '../../shared/ui/UiRecordDetails.vue'
import UiRichText from '../../shared/ui/UiRichText.vue'
import type { ChatMessage as Message, ChatResponse, ConversationReviewStatus } from './types'
import {
  externalSourceUrl,
  formatChatDate,
  formatDuration,
  reviewStatusLabel,
} from './presentation'

type Citation = NonNullable<ChatResponse['citations']>[number]

const props = defineProps<{
  message: Message
  canReadReviews: boolean
  loadReview: (reviewId: string) => Promise<ConversationReviewStatus>
}>()

const selectedCitation = ref<Citation | null>(null)
const review = ref<ConversationReviewStatus | null>(null)
const reviewLoading = ref(false)
const reviewError = ref('')
let reviewVersion = 0
onBeforeUnmount(() => reviewVersion++)

const response = computed(() => props.message.response)
const diagnostics = computed<Record<string, unknown>>(() => ({
  'Идентификатор запроса': response.value?.request_id,
  Длительность:
    response.value?.duration_ms === undefined
      ? undefined
      : formatDuration(response.value.duration_ms),
  'Решение проверки': response.value?.guardrail_action,
  Извлечение: response.value?.retrieval,
  Трассировка: response.value?.trace,
}))
const hasDiagnostics = computed(() =>
  Object.values(diagnostics.value).some((value) => value !== undefined && value !== null),
)

function citationRecord(citation: Citation): Record<string, unknown> {
  return {
    Ссылка: citation.reference,
    Источник: citation.source,
    Раздел: citation.section,
    'Идентификатор фрагмента': citation.chunk_id,
    'Идентификатор документа': citation.document_id,
    'Идентификатор точки': citation.point_id,
    Позиция: citation.position,
    Релевантность: citation.score,
  }
}

async function refreshReview() {
  const reviewId = response.value?.review_id
  if (!reviewId) return
  const version = ++reviewVersion
  reviewLoading.value = true
  reviewError.value = ''
  try {
    const result = await props.loadReview(reviewId)
    if (version === reviewVersion) review.value = result
  } catch {
    if (version === reviewVersion) reviewError.value = 'Не удалось обновить состояние проверки.'
  } finally {
    if (version === reviewVersion) reviewLoading.value = false
  }
}
watch(
  () => response.value?.review_id,
  () => {
    review.value = null
    if (response.value?.review_id) void refreshReview()
  },
  { immediate: true },
)
</script>

<template>
  <article :class="['chat-message', `chat-message--${message.role}`]">
    <header class="chat-message__header">
      <strong>{{ message.role === 'user' ? 'Вы' : 'Ассистент' }}</strong>
      <time :datetime="message.created_at">{{ formatChatDate(message.created_at) }}</time>
    </header>

    <UiRichText
      v-if="message.content"
      :text="message.content"
      :format="message.role === 'assistant' ? 'markdown' : 'plain'"
    />
    <p v-if="message.status === 'pending'" class="chat-message__pending" role="status">
      Результат пока не сохранён.
    </p>
    <p v-if="message.error" class="chat-message__error" role="alert">{{ message.error }}</p>

    <section
      v-if="response?.citations?.length"
      class="chat-message__sources"
      aria-label="Источники"
    >
      <h3>Источники</h3>
      <ol>
        <li v-for="citation in response.citations" :key="citation.chunk_id || citation.reference">
          <a
            v-if="externalSourceUrl(citation.source)"
            :href="externalSourceUrl(citation.source) || undefined"
            target="_blank"
            rel="noopener noreferrer"
          >
            {{ citation.reference }}
            <ExternalLink :size="14" aria-hidden="true" />
          </a>
          <template v-else>
            <span>{{ citation.reference }}</span>
            <UiButton variant="quiet" @click="selectedCitation = citation">
              <template #icon><FileText :size="16" /></template>
              Открыть фрагмент
            </UiButton>
          </template>
          <span v-if="citation.section">{{ citation.section }}</span>
        </li>
      </ol>
    </section>

    <details
      v-if="response?.tool_calls?.length || response?.trace?.tool_results?.length"
      class="chat-message__details"
    >
      <summary>Инструменты</summary>
      <div v-if="response.tool_calls?.length" class="chat-message__tool-list">
        <code v-for="(tool, index) in response.tool_calls" :key="`${tool}-${index}`">{{
          tool
        }}</code>
      </div>
      <pre v-if="response.trace?.tool_results?.length" tabindex="0">{{
        JSON.stringify(response.trace.tool_results, null, 2)
      }}</pre>
    </details>

    <details v-if="hasDiagnostics" class="chat-message__details">
      <summary>Диагностика</summary>
      <UiRecordDetails :record="diagnostics" />
    </details>

    <section v-if="response?.review_id" class="chat-message__review" aria-label="Проверка ответа">
      <div>
        <strong>Проверка ответа</strong>
        <span v-if="review">{{ reviewStatusLabel(String(review.status || '')) }}</span>
        <span v-else>{{ reviewLoading ? 'Проверяем состояние…' : 'Состояние недоступно' }}</span>
      </div>
      <p v-if="review?.comment">{{ review.comment }}</p>
      <p v-if="reviewError" role="alert">{{ reviewError }}</p>
      <div class="chat-message__review-actions">
        <UiButton :busy="reviewLoading" @click="refreshReview">
          <template #icon><RefreshCw :size="16" /></template>
          Обновить
        </UiButton>
        <RouterLink v-if="canReadReviews" class="chat-message__review-link" to="/reviews">
          Открыть проверки
        </RouterLink>
      </div>
    </section>

    <UiDialog
      :open="Boolean(selectedCitation)"
      title="Фрагмент источника"
      :description="selectedCitation?.reference || ''"
      @update:open="
        (value) => {
          if (!value) selectedCitation = null
        }
      "
    >
      <UiRichText v-if="selectedCitation" :text="selectedCitation.excerpt" format="plain" />
      <UiRecordDetails v-if="selectedCitation" :record="citationRecord(selectedCitation)" />
    </UiDialog>
  </article>
</template>
