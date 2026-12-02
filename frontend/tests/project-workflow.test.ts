import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { flushPromises, mount, type VueWrapper } from '@vue/test-utils'
import { nextTick, reactive } from 'vue'
import ProjectsPage from '../src/pages/ProjectsPage.vue'
import * as projects from '../src/features/projects/api'
import type { MemoryRecord, ProjectDetail } from '../src/features/projects/api'
import { ApiError, resetApiSession } from '../src/shared/api/client'

const route = reactive({ query: {} as Record<string, string> })
const replace = vi.fn(async ({ query }: { query: Record<string, string> }) => {
  route.query = query
  await nextTick()
})

vi.mock('vue-router', () => ({
  useRoute: () => route,
  useRouter: () => ({ replace }),
}))
vi.mock('../src/features/auth/store', () => ({
  useAuthStore: () => ({ principal: { permissions: ['memory:read', 'memory:write'] } }),
}))
vi.mock('../src/features/projects/api', async (importOriginal) => ({
  ...(await importOriginal<typeof import('../src/features/projects/api')>()),
  listProjects: vi.fn(),
  getProject: vi.fn(),
  createProject: vi.fn(),
  updateProject: vi.fn(),
  createTask: vi.fn(),
  updateTask: vi.fn(),
  deleteProject: vi.fn(),
  deleteTask: vi.fn(),
}))

function record(
  id: string,
  name: string,
  memoryType: MemoryRecord['memory_type'] = 'note',
): MemoryRecord {
  return {
    id,
    user_id: 'alice',
    memory_type: memoryType,
    key: id,
    value: name,
    source: 'user',
    importance: 3,
    access_count: 0,
    metadata: memoryType === 'task' ? { task_title: name, status: 'todo' } : { project_name: name },
  }
}
function detail(
  id: string,
  name: string,
  tasks: MemoryRecord[] = [],
  next: string | null = null,
): ProjectDetail {
  return {
    project: record(id, name),
    tasks: { items: tasks, next_cursor: next },
    status_counts: { todo: tasks.length, done: 0 },
  }
}
function deferred<T>() {
  let resolve!: (value: T) => void
  return { promise: new Promise<T>((done) => (resolve = done)), resolve }
}

let wrapper: VueWrapper | null = null
async function open(id: string) {
  route.query = { id }
  wrapper = mount(ProjectsPage, { attachTo: document.body })
  await flushPromises()
  return wrapper
}

describe('страница проектов', () => {
  beforeEach(() => {
    route.query = {}
    replace.mockClear()
    vi.mocked(projects.listProjects).mockResolvedValue({ items: [], next_cursor: null })
    vi.mocked(projects.getProject).mockImplementation(async (id) => detail(id, id))
  })
  afterEach(() => {
    wrapper?.unmount()
    wrapper = null
    resetApiSession()
    vi.resetAllMocks()
  })

  it('не показывает прежнюю карточку при смене id и очищает её после 404', async () => {
    const old = deferred<ProjectDetail>()
    const current = deferred<ProjectDetail>()
    vi.mocked(projects.getProject)
      .mockReturnValueOnce(old.promise)
      .mockReturnValueOnce(current.promise)
      .mockRejectedValueOnce(new ApiError(404, 'request-missing', null))
    route.query = { id: 'old' }
    wrapper = mount(ProjectsPage, { attachTo: document.body })
    await nextTick()
    route.query = { id: 'new' }
    await nextTick()
    expect(wrapper.find('aside').text()).not.toContain('Старый проект')
    current.resolve(detail('new', 'Новый проект'))
    await flushPromises()
    old.resolve(detail('old', 'Старый проект'))
    await flushPromises()
    expect(wrapper.find('aside').text()).toContain('Новый проект')
    expect(wrapper.find('aside').text()).not.toContain('Старый проект')
    route.query = { id: 'missing' }
    await flushPromises()
    expect(wrapper.find('aside').text()).not.toContain('Новый проект')
    expect(wrapper.find('aside').text()).toContain('request-missing')
  })

  it('сброс аккаунта удаляет черновик и блокирует поздний ответ', async () => {
    const pending = deferred<ProjectDetail>()
    vi.mocked(projects.getProject).mockReturnValueOnce(pending.promise)
    await open('private')
    const createButton = wrapper!
      .findAll('button')
      .find((button) => button.text().includes('Создать'))!
    await createButton.trigger('click')
    await wrapper!.find('#project-create input').setValue('Секретный черновик')
    resetApiSession()
    pending.resolve(detail('private', 'Личные данные'))
    await flushPromises()
    expect(wrapper!.find('#project-create input').element).toHaveProperty('value', '')
    expect(wrapper!.find('dialog[open]').exists()).toBe(false)
    expect(wrapper!.find('aside').text()).not.toContain('Личные данные')
  })

  it('догружает задачи по cursor без дублей и показывает серверные счётчики', async () => {
    const first = detail('p', 'Проект', [record('t1', 'Первая', 'task')], 'cursor-2')
    const second = detail('p', 'Проект', [
      record('t1', 'Первая', 'task'),
      record('t2', 'Вторая', 'task'),
    ])
    second.status_counts = { todo: 1, done: 1 }
    vi.mocked(projects.getProject).mockResolvedValueOnce(first).mockResolvedValueOnce(second)
    await open('p')
    await wrapper!
      .findAll('button')
      .find((button) => button.text().includes('Показать ещё задачи'))!
      .trigger('click')
    await flushPromises()
    expect(projects.getProject).toHaveBeenLastCalledWith('p', 'cursor-2', expect.any(AbortSignal))
    const rows = wrapper!.findAll('[aria-label="Задачи проекта"] tbody tr')
    expect(rows).toHaveLength(2)
    expect(rows[0]!.text()).toContain('Первая')
    expect(rows[1]!.text()).toContain('Вторая')
    expect(wrapper!.find('.project-tasks__counts').text()).toContain('Готово: 1')
    expect(wrapper!.text()).not.toContain('Показать ещё задачи')
  })

  it('сохраняет проект и задачу с исходными идентификаторами', async () => {
    const initial = detail('p', 'Проект', [record('t1', 'Задача', 'task')])
    vi.mocked(projects.getProject).mockResolvedValue(initial)
    vi.mocked(projects.updateProject).mockResolvedValue(record('p', 'Проект'))
    vi.mocked(projects.updateTask).mockResolvedValue(record('t1', 'Задача', 'task'))
    await open('p')
    await wrapper!.find('button[aria-label="Изменить проект"]').trigger('click')
    await wrapper!.find('#project-edit textarea').setValue('Новая цель')
    await wrapper!.find('#project-edit').trigger('submit')
    await flushPromises()
    expect(projects.updateProject).toHaveBeenCalledWith('p', {
      goal: 'Новая цель',
      deadline: null,
    })
    expect(projects.getProject).toHaveBeenCalledTimes(2)
    await wrapper!.find('button[aria-label="Изменить: Задача"]').trigger('click')
    expect(wrapper!.find('#task-create').element.closest('dialog')?.textContent).toContain(
      'Сохранить',
    )
    await wrapper!.find('#task-create').trigger('submit')
    await flushPromises()
    expect(projects.updateTask).toHaveBeenCalledWith('p', 't1', {
      status: 'todo',
      due_date: null,
      owner: null,
    })
    expect(projects.createTask).not.toHaveBeenCalled()
  })
})
