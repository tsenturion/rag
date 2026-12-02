import { mount } from '@vue/test-utils'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import ChatMessage from '../src/features/chat/ChatMessage.vue'
import type { ChatMessage as Message, ConversationReviewStatus } from '../src/features/chat/types'

const reviewId = '11111111-1111-4111-8111-111111111111'

function review(status: ConversationReviewStatus['status']): ConversationReviewStatus {
  return {
    id: reviewId,
    status,
    created_at: '2026-10-08T12:00:00Z',
    decided_at: status === 'pending' ? null : '2026-10-08T12:01:00Z',
    comment: null,
  }
}

function message(overrides: Partial<Message> = {}): Message {
  return {
    id: '22222222-2222-4222-8222-222222222222',
    turn_id: '33333333-3333-4333-8333-333333333333',
    role: 'assistant',
    content: 'Ответ ассистента',
    created_at: '2026-10-08T12:00:00Z',
    status: 'completed',
    error: null,
    response: {
      answer: 'Ответ ассистента',
      user_id: 'engineer',
      session_id: '44444444-4444-4444-8444-444444444444',
      request_id: 'request-1',
      duration_ms: 1250,
      guardrail_action: 'allow',
      review_id: reviewId,
      citations: [],
      tool_calls: [],
      trace: null,
      retrieval: null,
    },
    ...overrides,
  }
}

function mountMessage(
  fixture = message(),
  loadReview = vi.fn<(id: string) => Promise<ConversationReviewStatus>>(),
) {
  return mount(ChatMessage, {
    attachTo: document.body,
    props: {
      message: fixture,
      canReadReviews: true,
      loadReview,
    },
    global: {
      stubs: {
        RouterLink: { template: '<a><slot /></a>' },
      },
    },
  })
}

beforeEach(() => {
  Object.defineProperty(HTMLDialogElement.prototype, 'showModal', {
    configurable: true,
    value: vi.fn(function (this: HTMLDialogElement) {
      this.setAttribute('open', '')
    }),
  })
  Object.defineProperty(HTMLDialogElement.prototype, 'close', {
    configurable: true,
    value: vi.fn(function (this: HTMLDialogElement) {
      this.removeAttribute('open')
      this.dispatchEvent(new Event('close'))
    }),
  })
})

afterEach(() => {
  document.body.innerHTML = ''
  document.body.style.overflow = ''
  delete (HTMLDialogElement.prototype as Partial<HTMLDialogElement>).showModal
  delete (HTMLDialogElement.prototype as Partial<HTMLDialogElement>).close
  vi.restoreAllMocks()
})

describe('ChatMessage', () => {
  it('автоматически получает состояние собственной проверки и обновляет его', async () => {
    const loadReview = vi
      .fn<(id: string) => Promise<ConversationReviewStatus>>()
      .mockResolvedValueOnce(review('approved'))
      .mockResolvedValueOnce(review('rejected'))
    const wrapper = mountMessage(message(), loadReview)

    await vi.waitFor(() => expect(loadReview).toHaveBeenCalledWith(reviewId))
    expect(wrapper.get('[aria-label="Проверка ответа"]').text()).toContain('Одобрено')

    await wrapper.get('button').trigger('click')

    await vi.waitFor(() => expect(loadReview).toHaveBeenCalledTimes(2))
    expect(wrapper.get('[aria-label="Проверка ответа"]').text()).toContain('Отклонено')
  })

  it('не отображает сырой HTML и не создаёт опасную ссылку', () => {
    const wrapper = mountMessage(
      message({
        content: 'Безопасный текст\n\n<script>alert(1)</script>\n\n[опасная](javascript:alert)',
        response: {
          ...message().response!,
          review_id: null,
          citations: [
            {
              reference: 'Небезопасный источник',
              point_id: 'point-1',
              chunk_id: 'chunk-1',
              document_id: 'document-1',
              source: 'javascript:alert(3)',
              section: null,
              position: 1,
              score: 0.9,
              excerpt: '<img src=x onerror=alert(4)>',
            },
          ],
        },
      }),
    )

    expect(wrapper.find('script').exists()).toBe(false)
    expect(wrapper.find('img').exists()).toBe(false)
    expect(wrapper.find('a[href^="javascript:"]').exists()).toBe(false)
    expect(wrapper.get('.rich-text__content').text()).toContain('Безопасный текст')
  })

  it('открывает локальный источник только в диалоге с фрагментом', async () => {
    const wrapper = mountMessage(
      message({
        response: {
          ...message().response!,
          review_id: null,
          citations: [
            {
              reference: 'Локальный регламент',
              point_id: 'point-2',
              chunk_id: 'chunk-2',
              document_id: 'document-2',
              source: 'C:\\regulations\\service.md',
              section: 'Диагностика',
              position: 2,
              score: 0.92,
              excerpt: '<b>Локальный фрагмент</b>',
            },
          ],
        },
      }),
    )

    expect(wrapper.find('.chat-message__sources a').exists()).toBe(false)
    await wrapper.get('.chat-message__sources button').trigger('click')

    const dialog = wrapper.get('dialog')
    expect(dialog.attributes('open')).toBeDefined()
    expect(dialog.text()).toContain('<b>Локальный фрагмент</b>')
    expect(dialog.find('b').exists()).toBe(false)
  })

  it('показывает вызовы и результаты инструментов, а также диагностику', () => {
    const wrapper = mountMessage(
      message({
        response: {
          ...message().response!,
          review_id: null,
          tool_calls: ['knowledge_search'],
          trace: {
            user_request: 'Проверь сервис',
            start_state: { name: 'start', data: {} },
            final_state: { name: 'done', data: {} },
            loop_guard_triggered: false,
            recursion_limit: 5,
            tool_results: [
              { name: 'knowledge_search', content: 'Найдено 2 фрагмента', is_error: false },
            ],
          },
          retrieval: {
            status: 'completed',
            retrieved_count: 2,
            used_count: 2,
            context_tokens: 120,
          },
        },
      }),
    )

    const details = wrapper.findAll('details')
    expect(details[0]!.text()).toContain('knowledge_search')
    expect(details[0]!.text()).toContain('Найдено 2 фрагмента')
    expect(details[1]!.text()).toContain('Идентификатор запроса')
    expect(details[1]!.text()).toContain('request-1')
    expect(details[1]!.text()).toContain('Длительность')
    expect(details[1]!.text()).toContain('1,3 с')
    expect(details[1]!.text()).toContain('Извлечение')
  })
})
