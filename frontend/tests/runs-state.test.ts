import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import { effectScope, nextTick, reactive } from 'vue'
import { useRuns } from '../src/features/runs/useRuns'
import * as api from '../src/features/runs/api'
import * as operations from '../src/features/operations/api'
import { ApiError, resetApiSession } from '../src/shared/api/client'
import { cost } from '../src/features/runs/presentation'

const route = reactive({ query: {} as Record<string, string> })
vi.mock('vue-router', () => ({
  useRoute: () => route,
  useRouter: () => ({
    replace: vi.fn(async ({ query }) => {
      route.query = query
    }),
  }),
}))
vi.mock('../src/features/auth/store', () => ({
  useAuthStore: () => ({
    principal: { permissions: ['run:read', 'operation:read', 'operation:write', 'chat:write'] },
    config: { features: { operations: true }, limits: { request_max_chars: 1000 } },
  }),
}))
vi.mock('../src/features/runs/api')
vi.mock('../src/features/operations/api')
vi.mock('../src/features/knowledge/api', () => ({
  operationLogs: vi.fn(async () => ({ text: '', next_offset: 0 })),
}))
const profile: operations.OperationProfile = {
  id: 'multi-agent-openai',
  title: 'OpenAI',
  kind: 'multi-agent',
  parameters: [],
  worker_ready: true,
}
const response: api.MultiAgentResponse = {
  run_id: 'run1',
  user_id: 'alice',
  session_id: 'session1',
  answer: 'Ответ',
  review: '',
  execution_mode: 'sequential',
  degraded: false,
  history_messages_used: 0,
  summary_used: false,
}
let scope: ReturnType<typeof effectScope>
beforeEach(() => {
  scope = effectScope()
  route.query = {}
  vi.mocked(api.listRuns).mockResolvedValue({ items: [] })
  vi.mocked(operations.listOperations).mockResolvedValue({ items: [] })
  vi.mocked(operations.listOperationProfiles).mockResolvedValue([
    { ...profile, worker_ready: true },
  ])
})
afterEach(() => {
  scope.stop()
  resetApiSession()
  vi.resetAllMocks()
})
it('чтение списка и открытие формы не запускают платную работу', async () => {
  const state = scope.run(() => useRuns())!
  await state.refresh()
  state.begin('multi-agent')
  expect(state.profileId.value).toBe('')
  expect(api.submitAgentOperation).not.toHaveBeenCalled()
  state.message.value = 'Задача'
  state.profileId.value = profile.id
  state.profiles.value[0]!.worker_ready = false
  await state.launch()
  expect(api.submitAgentOperation).not.toHaveBeenCalled()
})
it('неопределённую отправку повторяет с прежним snapshot и ключом', async () => {
  const state = scope.run(() => useRuns())!
  await state.refresh()
  state.begin('multi-agent')
  state.profileId.value = profile.id
  state.message.value = 'Первая задача'
  const timeout = Object.assign(Object.create(ApiError.prototype) as ApiError, { kind: 'timeout' })
  vi.mocked(api.submitAgentOperation)
    .mockRejectedValueOnce(timeout)
    .mockImplementationOnce(async (request) => ({
      id: 'job1',
      user_id: 'alice',
      profile: profile.id,
      status: 'queued',
      created_at: 1,
      updated_at: 1,
      request,
    }))
  await state.launch()
  expect(state.state.value.status).toBe('unknown')
  state.message.value = 'Другая задача'
  await state.retry()
  expect(vi.mocked(api.submitAgentOperation).mock.calls[0]?.[0]).toEqual(
    vi.mocked(api.submitAgentOperation).mock.calls[1]?.[0],
  )
  expect(vi.mocked(api.submitAgentOperation).mock.calls[1]?.[0].message).toBe('Первая задача')
})
it('reload выбранного задания читает сохранённый результат, не повторяет запуск', async () => {
  const state = scope.run(() => useRuns())!
  vi.mocked(operations.getOperation).mockResolvedValue({
    id: 'job1',
    user_id: 'alice',
    profile: profile.id,
    status: 'completed',
    created_at: 1,
    updated_at: 2,
    request: { profile: profile.id, idempotency_key: '12345678' },
  })
  vi.mocked(api.getAgentResult).mockResolvedValue({
    kind: 'multi-agent',
    result: response,
    comparison: null,
  })
  route.query = { operation: 'job1' }
  await nextTick()
  await vi.waitFor(() => expect(state.run.value?.answer).toBe('Ответ'))
  expect(api.submitAgentOperation).not.toHaveBeenCalled()
})
it('смена аккаунта отвергает поздний результат и очищает задачу', async () => {
  const state = scope.run(() => useRuns())!
  let resolve!: (value: api.MultiAgentResponse) => void
  vi.mocked(api.getRun).mockReturnValueOnce(
    new Promise((done) => {
      resolve = done
    }),
  )
  route.query = { run: 'run1' }
  await nextTick()
  state.message.value = 'Приватный запрос'
  resetApiSession()
  resolve(response)
  await nextTick()
  expect(state.run.value).toBeNull()
  expect(state.message.value).toBe('')
})
it('не скрывает недоступную конвертацию и показывает исходную валюту', () => {
  expect(cost({ costs_by_currency: { USD: 0.01 }, estimated_cost_rub: null })).toContain(
    'конвертация недоступна',
  )
  expect(cost({ costs_by_currency: { USD: 0.01 }, estimated_cost_rub: 0.9 })).toContain('₽')
})
