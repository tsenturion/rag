import { api, unwrap } from '../../shared/api/client'
import type { components } from '../../shared/api/schema'
import type { OperationRequest } from '../operations/api'

export type MultiAgentResponse = components['schemas']['MultiAgentResponse']
export type ComparisonReport = components['schemas']['MultiAgentComparisonReport']
export type AgentModeResult = components['schemas']['AgentModeResult']
export type AgentOperationResult = components['schemas']['AgentOperationResult']
export type UsageMetrics = components['schemas']['UsageMetrics']
export type Citation = components['schemas']['RagCitation']

export async function submitAgentOperation(body: OperationRequest, signal?: AbortSignal) {
  return unwrap(await api.POST('/v1/agent-operations', { body, ...(signal ? { signal } : {}) }))
}
export async function cancelAgentOperation(operationId: string, signal?: AbortSignal) {
  return unwrap(
    await api.DELETE('/v1/agent-operations/{operation_id}', {
      params: { path: { operation_id: operationId } },
      ...(signal ? { signal } : {}),
    }),
  )
}

export async function listRuns(cursor = '', signal?: AbortSignal) {
  return unwrap(
    await api.GET('/v1/multi-agent/history', {
      params: { query: { cursor, limit: 30 } },
      ...(signal ? { signal } : {}),
    }),
  )
}
export async function getRun(runId: string, signal?: AbortSignal) {
  return unwrap(
    await api.GET('/v1/multi-agent/history/{run_id}', {
      params: { path: { run_id: runId } },
      ...(signal ? { signal } : {}),
    }),
  )
}
export async function getAgentResult(operationId: string, signal?: AbortSignal) {
  return unwrap(
    await api.GET('/v1/operations/{operation_id}/agent-result', {
      params: { path: { operation_id: operationId } },
      ...(signal ? { signal } : {}),
    }),
  )
}
