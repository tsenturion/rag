import { api, unwrap } from '../../shared/api/client'
import type { components } from '../../shared/api/schema'

export type SourceRecord = components['schemas']['SourceRecord']
export type KnowledgeStatus = components['schemas']['KnowledgeStatus']
export type SearchResult = components['schemas']['KnowledgeSearchResult']
export type ArtifactRecord = components['schemas']['ArtifactRecord']
export type ArtifactPreview = components['schemas']['ArtifactPreview']
export type OperationLog = components['schemas']['OperationLog']

export async function knowledgeStatus(signal?: AbortSignal) {
  return unwrap(await api.GET('/v1/knowledge/status', signal ? { signal } : {}))
}
export async function listSources(after = '', signal?: AbortSignal) {
  return unwrap(
    await api.GET('/v1/knowledge/sources', {
      params: { query: { after, limit: 50 } },
      ...(signal ? { signal } : {}),
    }),
  )
}
export async function sourceMetadata(id: string, signal?: AbortSignal) {
  return unwrap(
    await api.GET('/v1/knowledge/sources/{source_id}/metadata', {
      params: { path: { source_id: id } },
      ...(signal ? { signal } : {}),
    }),
  )
}
export async function uploadSource(file: File, signal?: AbortSignal) {
  // Binary upload сохраняет общий CSRF/deadline; File не превращается в JSON или FormData.
  return unwrap(
    await api.POST('/v1/knowledge/sources', {
      params: { query: { filename: file.name } },
      body: file as unknown as string,
      bodySerializer: () => file,
      headers: { 'Content-Type': 'application/octet-stream' },
      ...(signal ? { signal } : {}),
    }),
  )
}
export async function deleteSource(id: string) {
  unwrap(
    await api.DELETE('/v1/knowledge/sources/{source_id}', { params: { path: { source_id: id } } }),
  )
}
export async function sourceFile(id: string, signal?: AbortSignal) {
  return unwrap(
    await api.GET('/v1/knowledge/sources/{source_id}', {
      params: { path: { source_id: id } },
      parseAs: 'blob',
      ...(signal ? { signal } : {}),
    }),
  )
}
export async function searchKnowledge(query: string, topK: number, signal?: AbortSignal) {
  return unwrap(
    await api.POST('/v1/knowledge/search', {
      body: { query, top_k: topK },
      ...(signal ? { signal } : {}),
    }),
  )
}
export async function listArtifacts(id: string, signal?: AbortSignal) {
  return unwrap(
    await api.GET('/v1/operations/{operation_id}/artifacts', {
      params: { path: { operation_id: id } },
      ...(signal ? { signal } : {}),
    }),
  )
}
export async function previewArtifact(
  id: string,
  artifact: string,
  offset = 0,
  signal?: AbortSignal,
) {
  return unwrap(
    await api.GET('/v1/operations/{operation_id}/preview/{artifact_id}', {
      params: { path: { operation_id: id, artifact_id: artifact }, query: { offset, limit: 30 } },
      ...(signal ? { signal } : {}),
    }),
  )
}
export async function downloadArtifact(id: string, artifact: string, signal?: AbortSignal) {
  return unwrap(
    await api.GET('/v1/operations/{operation_id}/artifacts/{artifact_id}', {
      params: { path: { operation_id: id, artifact_id: artifact } },
      parseAs: 'blob',
      ...(signal ? { signal } : {}),
    }),
  )
}
export async function operationLogs(id: string, offset = 0, signal?: AbortSignal) {
  return unwrap(
    await api.GET('/v1/operations/{operation_id}/logs', {
      params: { path: { operation_id: id }, query: { offset } },
      ...(signal ? { signal } : {}),
    }),
  )
}
