import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { flushPromises, mount, type VueWrapper } from '@vue/test-utils'
import { nextTick, reactive } from 'vue'
import IncidentsPage from '../src/pages/IncidentsPage.vue'
import * as incidents from '../src/features/incidents/api'
import type { IncidentRecord } from '../src/features/incidents/api'
import { ApiError, resetApiSession } from '../src/shared/api/client'

const route = reactive({ query: {} as Record<string, string> })
const permissions = reactive<string[]>(['incident:read', 'incident:write'])
const replace = vi.fn(async ({ query }: { query: Record<string, string> }) => {
  route.query = query
  await nextTick()
})

vi.mock('vue-router', () => ({
  useRoute: () => route,
  useRouter: () => ({ replace }),
}))
vi.mock('../src/features/auth/store', () => ({
  useAuthStore: () => ({ principal: { permissions } }),
}))
vi.mock('../src/features/incidents/api', async (importOriginal) => ({
  ...(await importOriginal<typeof import('../src/features/incidents/api')>()),
  listIncidents: vi.fn(),
  getIncident: vi.fn(),
  createIncident: vi.fn(),
  updateIncident: vi.fn(),
  deleteIncident: vi.fn(),
}))

function record(id: string, title: string): IncidentRecord {
  return {
    id,
    user_id: 'alice',
    session_id: 'session-1',
    title,
    description: `Описание: ${title}`,
    status: 'open',
    priority: 'medium',
    component: 'api',
  }
}

function deferred<T>() {
  let resolve!: (value: T) => void
  return { promise: new Promise<T>((done) => (resolve = done)), resolve }
}

let wrapper: VueWrapper | null = null
async function open(id: string) {
  route.query = { id }
  wrapper = mount(IncidentsPage, { attachTo: document.body })
  await flushPromises()
  return wrapper
}

async function changeStatus(status: IncidentRecord['status']) {
  const select = wrapper!.find('aside select')
  expect(select.exists()).toBe(true)
  await select.setValue(status)
}

describe('страница инцидентов', () => {
  beforeEach(() => {
    route.query = {}
    permissions.splice(0, permissions.length, 'incident:read', 'incident:write')
    replace.mockClear()
    vi.mocked(incidents.listIncidents).mockResolvedValue({ items: [], next_cursor: null })
    vi.mocked(incidents.getIncident).mockImplementation(async (id) => record(id, id))
  })

  afterEach(() => {
    wrapper?.unmount()
    wrapper = null
    resetApiSession()
    vi.resetAllMocks()
  })

  it('поздний ответ карточки не заменяет выбранный id', async () => {
    const old = deferred<IncidentRecord>()
    const current = deferred<IncidentRecord>()
    vi.mocked(incidents.getIncident)
      .mockReturnValueOnce(old.promise)
      .mockReturnValueOnce(current.promise)
    route.query = { id: 'old' }
    wrapper = mount(IncidentsPage, { attachTo: document.body })
    await nextTick()
    route.query = { id: 'new' }
    await nextTick()
    current.resolve(record('new', 'Новый инцидент'))
    await flushPromises()
    old.resolve(record('old', 'Старый инцидент'))
    await flushPromises()
    expect(wrapper.find('aside').text()).toContain('Новый инцидент')
    expect(wrapper.find('aside').text()).not.toContain('Старый инцидент')
  })

  it('поздний PATCH после сброса сессии не показывает старые данные и не запускает GET', async () => {
    const pending = deferred<IncidentRecord>()
    vi.mocked(incidents.getIncident).mockResolvedValue(record('private', 'Личный инцидент'))
    vi.mocked(incidents.updateIncident).mockReturnValueOnce(pending.promise)
    await open('private')
    await changeStatus('resolved')
    expect(incidents.updateIncident).toHaveBeenCalledWith('private', { status: 'resolved' })
    resetApiSession()
    pending.resolve({ ...record('private', 'Секретный результат'), status: 'resolved' })
    await flushPromises()
    expect(wrapper!.find('aside').text()).not.toContain('Личный инцидент')
    expect(wrapper!.find('aside').text()).not.toContain('Секретный результат')
    expect(incidents.listIncidents).toHaveBeenCalledTimes(1)
    expect(incidents.getIncident).toHaveBeenCalledTimes(1)
  })

  it('PATCH прежнего id не заменяет новую карточку', async () => {
    const pending = deferred<IncidentRecord>()
    vi.mocked(incidents.getIncident).mockImplementation(async (id) =>
      record(id, id === 'old' ? 'Старый инцидент' : 'Новый инцидент'),
    )
    vi.mocked(incidents.updateIncident).mockReturnValueOnce(pending.promise)
    await open('old')
    await changeStatus('resolved')
    route.query = { id: 'new' }
    await flushPromises()
    pending.resolve({ ...record('old', 'Старый результат PATCH'), status: 'resolved' })
    await flushPromises()
    expect(incidents.updateIncident).toHaveBeenCalledWith('old', { status: 'resolved' })
    expect(wrapper!.find('aside').text()).toContain('Новый инцидент')
    expect(wrapper!.find('aside').text()).not.toContain('Старый результат PATCH')
  })

  it('показывает request_id ошибки изменения статуса', async () => {
    vi.mocked(incidents.updateIncident).mockRejectedValueOnce(new ApiError(409, 'request-status'))
    await open('incident-1')
    await changeStatus('resolved')
    await flushPromises()
    expect(wrapper!.find('.ui-alert').text()).toContain('request-status')
    expect(wrapper!.find('aside').text()).toContain('incident-1')
    expect(incidents.listIncidents).toHaveBeenCalledTimes(1)
  })

  it('в режиме только чтения не предлагает и не выполняет мутации', async () => {
    permissions.splice(0, permissions.length, 'incident:read')
    await open('incident-1')
    expect(wrapper!.find('aside').text()).toContain('incident-1')
    expect(wrapper!.find('aside select').exists()).toBe(false)
    expect(wrapper!.find('button[aria-label="Изменить"]').exists()).toBe(false)
    expect(wrapper!.find('button[aria-label="Удалить"]').exists()).toBe(false)
    expect(
      wrapper!.findAll('.page-heading button').some((button) => button.text() === 'Создать'),
    ).toBe(false)
    expect(incidents.createIncident).not.toHaveBeenCalled()
    expect(incidents.updateIncident).not.toHaveBeenCalled()
    expect(incidents.deleteIncident).not.toHaveBeenCalled()
  })
})
