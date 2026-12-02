import { api, unwrap } from '../../shared/api/client'
import type { components } from '../../shared/api/schema'

export const INCIDENT_PAGE_SIZE = 50
export const INCIDENT_STATUSES = ['open', 'in_progress', 'resolved', 'closed'] as const
export const INCIDENT_PRIORITIES = ['low', 'medium', 'high', 'critical'] as const
export type IncidentStatus = components['schemas']['IncidentRecord']['status']
export type IncidentPriority = components['schemas']['IncidentRecord']['priority']
export type IncidentRecord = components['schemas']['IncidentRecord']
export type IncidentInput = components['schemas']['IncidentInput']
export type IncidentUpdate = components['schemas']['IncidentUpdate']
export type IncidentPage = components['schemas']['ResourcePage_IncidentRecord_']

export async function listIncidents(cursor = '', status = '', signal?: AbortSignal) {
  return unwrap(
    await api.GET('/v1/incidents', {
      ...(signal ? { signal } : {}),
      params: {
        query: {
          ...(cursor ? { cursor } : {}),
          limit: INCIDENT_PAGE_SIZE,
          ...(status ? { incident_status: status as IncidentStatus } : {}),
        },
      },
    }),
  )
}
export async function getIncident(id: string, signal?: AbortSignal) {
  return unwrap(
    await api.GET('/v1/incidents/{incident_id}', {
      ...(signal ? { signal } : {}),
      params: { path: { incident_id: id } },
    }),
  )
}
export async function createIncident(input: IncidentInput) {
  return unwrap(await api.POST('/v1/incidents', { body: input }))
}
export async function updateIncident(id: string, input: IncidentUpdate) {
  return unwrap(
    await api.PATCH('/v1/incidents/{incident_id}', {
      params: { path: { incident_id: id } },
      body: input,
    }),
  )
}
export async function deleteIncident(id: string) {
  unwrap(await api.DELETE('/v1/incidents/{incident_id}', { params: { path: { incident_id: id } } }))
}
