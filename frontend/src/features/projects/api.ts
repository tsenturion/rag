import { api, unwrap } from '../../shared/api/client'
import type { components } from '../../shared/api/schema'

export const PROJECT_PAGE_SIZE = 50
export const TASK_STATUSES = ['todo', 'in_progress', 'blocked', 'done'] as const
export type TaskStatus = NonNullable<components['schemas']['TaskInput']['status']>
export type MemoryRecord = components['schemas']['MemoryRecord']
export type ProjectDetail = components['schemas']['ProjectDetail']
export type ProjectInput = components['schemas']['CreateProjectInput']
export type ProjectUpdate = components['schemas']['UpdateProjectInput']
export type TaskInput = components['schemas']['TaskInput']
export type TaskUpdate = components['schemas']['UpdateTaskInput']

export function metadata(record: MemoryRecord) {
  return record.metadata || {}
}
export function projectName(record: MemoryRecord) {
  return String(metadata(record).project_name || record.value || '')
}
export async function listProjects(cursor = '', signal?: AbortSignal) {
  return unwrap(
    await api.GET('/v1/projects', {
      ...(signal ? { signal } : {}),
      params: { query: { ...(cursor ? { cursor } : {}), limit: PROJECT_PAGE_SIZE } },
    }),
  )
}
export async function getProject(id: string, cursor = '', signal?: AbortSignal) {
  return unwrap(
    await api.GET('/v1/projects/{project_id}', {
      ...(signal ? { signal } : {}),
      params: {
        path: { project_id: id },
        query: { ...(cursor ? { cursor } : {}), limit: PROJECT_PAGE_SIZE },
      },
    }),
  )
}
export async function createProject(input: ProjectInput) {
  return unwrap(await api.POST('/v1/projects', { body: input }))
}
export async function updateProject(id: string, input: ProjectUpdate) {
  return unwrap(
    await api.PATCH('/v1/projects/{project_id}', {
      params: { path: { project_id: id } },
      body: input,
    }),
  )
}
export async function deleteProject(id: string) {
  unwrap(await api.DELETE('/v1/projects/{project_id}', { params: { path: { project_id: id } } }))
}
export async function createTask(projectId: string, input: TaskInput) {
  return unwrap(
    await api.POST('/v1/projects/{project_id}/tasks', {
      params: { path: { project_id: projectId } },
      body: input,
    }),
  )
}
export async function updateTask(projectId: string, taskId: string, input: TaskUpdate) {
  return unwrap(
    await api.PATCH('/v1/projects/{project_id}/tasks/{task_id}', {
      params: { path: { project_id: projectId, task_id: taskId } },
      body: input,
    }),
  )
}
export async function deleteTask(projectId: string, taskId: string) {
  unwrap(
    await api.DELETE('/v1/projects/{project_id}/tasks/{task_id}', {
      params: { path: { project_id: projectId, task_id: taskId } },
    }),
  )
}
