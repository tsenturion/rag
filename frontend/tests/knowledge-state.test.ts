import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { effectScope, reactive } from 'vue'
import { useKnowledge } from '../src/features/knowledge/useKnowledge'
import * as api from '../src/features/knowledge/api'
import * as operations from '../src/features/operations/api'
import { resetApiSession } from '../src/shared/api/client'
import {
  inspectionData,
  parametersFor,
  safeExternalUrl,
} from '../src/features/knowledge/presentation'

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
    principal: {
      permissions: [
        'knowledge:read',
        'knowledge:write',
        'operation:read',
        'operation:write',
        'chat:write',
      ],
    },
    config: { features: { rag: true }, limits: { upload_max_bytes: 1024 } },
  }),
}))
vi.mock('../src/features/knowledge/api')
vi.mock('../src/features/operations/api')
const source = { id: 's1', name: 'guide.txt', sha256: 'unused', size_bytes: 30, created_at: 1 }
const profile: operations.OperationProfile = {
  id: 'embed-openai',
  title: 'Embeddings',
  kind: 'embed',
  parameters: ['embedding.batch_size'],
  worker_ready: true,
  parameter_schema: { 'embedding.batch_size': { default: 4 } },
  embedding_provider: 'openai',
  embedding_model: 'text-embedding-3-small',
  vector_size: 1536,
}
let scope: ReturnType<typeof effectScope>
beforeEach(() => {
  scope = effectScope()
  route.query = {}
  vi.mocked(api.knowledgeStatus).mockResolvedValue({
    enabled: true,
    ready: true,
    compatible: true,
    embedding: null,
    collection: null,
  })
  vi.mocked(api.listSources).mockResolvedValue([source])
  vi.mocked(operations.listOperationProfiles).mockResolvedValue([profile])
  vi.mocked(operations.listOperations).mockResolvedValue({ items: [] })
})
afterEach(() => {
  scope.stop()
  resetApiSession()
  vi.resetAllMocks()
})
describe('состояние базы знаний', () => {
  it('открытие и обновление читают данные, но не запускают обработку или query embedding', async () => {
    const state = scope.run(() => useKnowledge())!
    await state.refresh()
    await state.refresh()
    expect(state.sources.value).toEqual([source])
    expect(operations.submitOperation).not.toHaveBeenCalled()
    expect(api.searchKnowledge).not.toHaveBeenCalled()
    state.beginStage('embed')
    expect(state.profileId.value).toBe('')
    expect(operations.submitOperation).not.toHaveBeenCalled()
  })
  it('поздняя загрузка не добавляет источник и не продолжает очередь после смены аккаунта', async () => {
    const state = scope.run(() => useKnowledge())!
    let finish!: (value: api.SourceRecord) => void
    vi.mocked(api.uploadSource).mockReturnValueOnce(
      new Promise((resolve) => {
        finish = resolve
      }),
    )
    state.files.value = [new File(['one'], 'one.txt'), new File(['two'], 'two.txt')]
    const pending = state.upload()
    resetApiSession()
    finish(source)
    await pending
    expect(api.uploadSource).toHaveBeenCalledTimes(1)
    expect(state.sourceIds.value).toEqual([])
    expect(state.uploads.value).toEqual([])
    expect(api.listSources).not.toHaveBeenCalled()
  })
  it('поиск выполняется только явно и не вызывается с несовместимой коллекцией', async () => {
    const state = scope.run(() => useKnowledge())!
    state.query.value = 'Контроль доступа'
    state.status.value = {
      enabled: true,
      ready: false,
      compatible: false,
      embedding: null,
      collection: null,
    }
    await state.search()
    expect(api.searchKnowledge).not.toHaveBeenCalled()
    state.status.value.compatible = true
    vi.mocked(api.searchKnowledge).mockResolvedValue({
      query: 'Контроль доступа',
      citations: [],
      status: 'empty',
      context: '',
      retrieved_count: 0,
      used_count: 0,
      context_tokens: 0,
      guardrail_findings: 0,
    })
    await state.search()
    expect(api.searchKnowledge).toHaveBeenCalledWith('Контроль доступа', 5, expect.any(AbortSignal))
  })
  it('не включает тысячи координат в карточку и не создаёт небезопасные ссылки', () => {
    expect(inspectionData({ text: 'Текст', embedding: [1, 2, 3] })).toEqual({
      text: 'Текст',
      'Размерность вектора': 3,
    })
    expect(safeExternalUrl('javascript:alert(1)')).toBeNull()
    expect(safeExternalUrl('https://example.org/guide')).toBe('https://example.org/guide')
    expect(parametersFor(profile, { 'embedding.batch_size': '16' })).toEqual({
      'embedding.batch_size': 16,
    })
    expect(() => parametersFor(profile, { 'embedding.batch_size': '' })).toThrow()
  })
})
