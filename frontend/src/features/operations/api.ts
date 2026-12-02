import { api, unwrap } from '../../shared/api/client'
import type { components, paths } from '../../shared/api/schema'

export type OperationProfile = components['schemas']['PublicProfile']
export type OperationRequest = components['schemas']['OperationRequest']
export type OperationRecord = components['schemas']['OperationRecord']
export type OperationPage = components['schemas']['OperationPage']
export type OperationStatus = OperationRecord['status']

export type OperationListQuery = NonNullable<paths['/v1/operations']['get']['parameters']['query']>

export async function listOperationProfiles(signal?: AbortSignal): Promise<OperationProfile[]> {
  return unwrap(await api.GET('/v1/operations/profiles', signal ? { signal } : {}))
}

export async function listOperations(
  query: OperationListQuery = {},
  signal?: AbortSignal,
): Promise<OperationPage> {
  return unwrap(
    await api.GET('/v1/operations', {
      params: { query },
      ...(signal ? { signal } : {}),
    }),
  )
}

export async function getOperation(
  operationId: string,
  signal?: AbortSignal,
): Promise<OperationRecord> {
  return unwrap(
    await api.GET('/v1/operations/{operation_id}', {
      params: { path: { operation_id: operationId } },
      ...(signal ? { signal } : {}),
    }),
  )
}

export async function submitOperation(
  request: OperationRequest,
  signal?: AbortSignal,
): Promise<OperationRecord> {
  return unwrap(
    await api.POST('/v1/operations', {
      body: request,
      ...(signal ? { signal } : {}),
    }),
  )
}

export async function cancelOperation(
  operationId: string,
  signal?: AbortSignal,
): Promise<OperationRecord> {
  return unwrap(
    await api.DELETE('/v1/operations/{operation_id}', {
      params: { path: { operation_id: operationId } },
      ...(signal ? { signal } : {}),
    }),
  )
}
