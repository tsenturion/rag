import { describe, expect, it } from 'vitest'
import { buildRunGraph } from '../src/features/runs/graph'
import type { MultiAgentResponse } from '../src/features/runs/api'

function response(fields: Partial<MultiAgentResponse>): MultiAgentResponse {
  return { execution_mode: 'parallel', ...fields } as MultiAgentResponse
}

function task(id: string, position: number) {
  return {
    id,
    title: `Задача ${position}`,
    instruction: '',
    capability: 'search',
    state: 'completed' as const,
    position,
  }
}

function result(taskId: string, startedAt: string, finishedAt: string) {
  return {
    task_id: taskId,
    agent_name: 'agent',
    capability: 'search',
    state: 'completed' as const,
    content: '',
    started_at: startedAt,
    finished_at: finishedAt,
  }
}

describe('граф запуска', () => {
  it('не придумывает завершение и проверку при частичном сбое', () => {
    const graph = buildRunGraph(
      response({
        lifecycle: [
          { state: 'received', created_at: '2026-10-15T10:00:00Z' },
          { state: 'running', created_at: '2026-10-15T10:01:00Z' },
          { state: 'failed', created_at: '2026-10-15T10:02:00Z' },
        ],
        tasks: [task('one', 0)],
      }),
    )
    expect(
      graph.nodes.filter((node) => node.data?.kind === 'phase').map((node) => node.data?.state),
    ).toEqual(['received', 'running', 'failed'])
    expect(graph.edges.some((edge) => edge.source === 'phase-1' && edge.target === 'phase-2')).toBe(
      true,
    )
    expect(graph.edges.some((edge) => edge.source === 'task-0' && edge.target === 'phase-2')).toBe(
      false,
    )
    expect(graph.events.map((event) => event.label)).toEqual(['Получено', 'Выполняется', 'Ошибка'])
  })

  it('сортирует реальные отметки времени и сохраняет порядок при совпадении', () => {
    const graph = buildRunGraph(
      response({
        lifecycle: [
          { state: 'reviewing', created_at: '2026-10-15T10:02:00Z' },
          { state: 'running', created_at: '2026-10-15T10:00:00Z' },
          { state: 'completed', created_at: 'not-a-date' },
        ],
        task_results: [
          result('one', '2026-10-15T10:00:00Z', '2026-10-15T10:02:00Z'),
          result('two', '2026-10-15T10:00:00Z', '2026-10-15T10:01:00Z'),
        ],
      }),
    )
    expect(graph.events.map((event) => event.id)).toEqual([
      'phase-1',
      'result-0-start',
      'result-1-start',
      'result-1-end',
      'result-0-end',
      'phase-0',
    ])
    expect(graph.events.find((event) => event.id === 'result-0-end')?.durationMs).toBe(120000)
  })

  it('ветвит параллельный запуск и строит цепочку только для последовательного', () => {
    const fields: Partial<MultiAgentResponse> = {
      lifecycle: [{ state: 'running' }, { state: 'reviewing' }],
      tasks: [task('one', 0), task('two', 1)],
    }
    const parallel = buildRunGraph(response(fields))
    const sequential = buildRunGraph(response({ ...fields, execution_mode: 'sequential' }))
    expect(
      parallel.edges.filter((edge) => edge.source === 'phase-0').map((edge) => edge.target),
    ).toEqual(['task-0', 'task-1'])
    expect(
      parallel.edges.some((edge) => edge.source === 'task-0' && edge.target === 'task-1'),
    ).toBe(false)
    expect(sequential.edges.map((edge) => [edge.source, edge.target])).toEqual([
      ['phase-0', 'task-0'],
      ['task-0', 'task-1'],
      ['task-1', 'phase-1'],
    ])
  })

  it('использует уникальные индексы узлов при повторяющихся task ID', () => {
    const graph = buildRunGraph(response({ tasks: [task('same', 0), task('same', 1)] }))
    expect(graph.nodes.map((node) => node.id)).toEqual(['task-0', 'task-1'])
    expect(graph.nodes.map((node) => node.data?.taskId)).toEqual(['same', 'same'])
  })

  it('переносит отсутствующие массивы без вымышленных событий', () => {
    expect(buildRunGraph(response({}))).toEqual({ nodes: [], edges: [], events: [] })
  })
})
