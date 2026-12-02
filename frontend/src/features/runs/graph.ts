import { Position, type Edge, type Node } from '@vue-flow/core'
import type { MultiAgentResponse } from './api'

type Task = NonNullable<MultiAgentResponse['tasks']>[number]
type TaskResult = NonNullable<MultiAgentResponse['task_results']>[number]
type Lifecycle = NonNullable<MultiAgentResponse['lifecycle']>[number]

export const phaseLabels: Record<Lifecycle['state'], string> = {
  received: 'Получено',
  decomposed: 'Декомпозировано',
  delegated: 'Делегировано',
  running: 'Выполняется',
  reviewing: 'Проверяется',
  completed: 'Завершено',
  failed: 'Ошибка',
}

export const taskStateLabels: Record<Task['state'], string> = {
  pending: 'Ожидает',
  running: 'Выполняется',
  completed: 'Завершено',
  failed: 'Ошибка',
  timed_out: 'Превышено время',
}

export interface RunNodeData {
  kind: 'phase' | 'task'
  label: string
  state: string
  subtitle?: string
  taskId?: string
}

export interface RunTimelineEvent {
  id: string
  timestamp: string
  time: number
  label: string
  detail?: string
  durationMs?: number
}

export interface RunGraphData {
  nodes: Node<RunNodeData>[]
  edges: Edge[]
  events: RunTimelineEvent[]
}

function validTime(value: string | undefined): number | null {
  if (!value) return null
  const time = Date.parse(value)
  return Number.isFinite(time) ? time : null
}

function addEvent(
  events: Array<RunTimelineEvent & { priority: number; order: number }>,
  event: Omit<RunTimelineEvent, 'time'>,
  priority: number,
): void {
  const time = validTime(event.timestamp)
  if (time === null) return
  events.push({ ...event, time, priority, order: events.length })
}

export function buildRunGraph(response: MultiAgentResponse): RunGraphData {
  const phases: Lifecycle[] = response.lifecycle ?? []
  const tasks = [...(response.tasks ?? [])]
    .map((task, index) => ({ task, index }))
    .sort((a, b) => a.task.position - b.task.position || a.index - b.index)
  const results: TaskResult[] = response.task_results ?? []
  const nodes: Node<RunNodeData>[] = []
  const edges: Edge[] = []
  const events: Array<RunTimelineEvent & { priority: number; order: number }> = []
  const runningIndex = phases.findIndex((phase) => phase.state === 'running')
  const reviewingAfterRunning = runningIndex >= 0 && phases[runningIndex + 1]?.state === 'reviewing'
  const taskColumn = runningIndex >= 0 ? runningIndex + 1 : phases.length
  const phaseNodeIds: string[] = []
  const taskNodeIds: string[] = []
  const matchedResults = new Set<number>()

  phases.forEach((phase, index) => {
    const id = `phase-${index}`
    phaseNodeIds.push(id)
    const column =
      index > runningIndex && runningIndex >= 0 && tasks.length
        ? index + (response.execution_mode === 'sequential' ? tasks.length : 1)
        : index
    nodes.push({
      id,
      type: 'run',
      position: { x: 0, y: column * 135 },
      data: { kind: 'phase', label: phaseLabels[phase.state], state: phase.state },
      sourcePosition: Position.Bottom,
      targetPosition: Position.Top,
    })
    addEvent(
      events,
      { id, timestamp: phase.created_at ?? '', label: phaseLabels[phase.state] },
      ['received', 'decomposed', 'delegated', 'running'].includes(phase.state) ? 0 : 3,
    )
  })

  tasks.forEach(({ task, index }, visualIndex) => {
    const id = `task-${index}`
    taskNodeIds.push(id)
    const resultIndex = results.findIndex(
      (result, candidate) => !matchedResults.has(candidate) && result.task_id === task.id,
    )
    const result = resultIndex >= 0 ? results[resultIndex] : undefined
    if (resultIndex >= 0) matchedResults.add(resultIndex)
    nodes.push({
      id,
      type: 'run',
      position: {
        x:
          response.execution_mode === 'parallel' ? (visualIndex - (tasks.length - 1) / 2) * 250 : 0,
        y:
          (taskColumn + (response.execution_mode === 'sequential' ? visualIndex : 0)) * 135 +
          (reviewingAfterRunning ? 0 : 65),
      },
      data: {
        kind: 'task',
        label: task.title,
        state: result?.state ?? task.state,
        subtitle: result?.agent_name ?? task.assigned_to ?? task.capability,
        ...(task.id ? { taskId: task.id } : {}),
      },
      sourcePosition: Position.Bottom,
      targetPosition: Position.Top,
    })
  })

  for (let index = 0; index < phaseNodeIds.length - 1; index += 1) {
    if (index === runningIndex && taskNodeIds.length && reviewingAfterRunning) continue
    edges.push({
      id: `phase-edge-${index}`,
      source: phaseNodeIds[index]!,
      target: phaseNodeIds[index + 1]!,
      type: 'smoothstep',
    })
  }
  if (runningIndex >= 0 && taskNodeIds.length) {
    const source = phaseNodeIds[runningIndex]!
    const target = reviewingAfterRunning ? phaseNodeIds[runningIndex + 1] : undefined
    if (response.execution_mode === 'sequential') {
      edges.push({ id: 'task-entry', source, target: taskNodeIds[0]!, type: 'smoothstep' })
      taskNodeIds.slice(1).forEach((id, index) => {
        edges.push({
          id: `task-chain-${index}`,
          source: taskNodeIds[index]!,
          target: id,
          type: 'smoothstep',
        })
      })
      if (target)
        edges.push({ id: 'task-exit', source: taskNodeIds.at(-1)!, target, type: 'smoothstep' })
    } else {
      taskNodeIds.forEach((id, index) => {
        edges.push({ id: `task-entry-${index}`, source, target: id, type: 'smoothstep' })
        if (target) edges.push({ id: `task-exit-${index}`, source: id, target, type: 'smoothstep' })
      })
    }
  }

  results.forEach((result: TaskResult, index) => {
    const started = validTime(result.started_at)
    const finished = validTime(result.finished_at)
    const detail = result.agent_name || result.task_id
    addEvent(
      events,
      {
        id: `result-${index}-start`,
        timestamp: result.started_at ?? '',
        label: 'Задача начата',
        detail,
      },
      1,
    )
    addEvent(
      events,
      {
        id: `result-${index}-end`,
        timestamp: result.finished_at ?? '',
        label: `Задача: ${taskStateLabels[result.state]}`,
        detail,
        ...(started !== null && finished !== null && finished >= started
          ? { durationMs: finished - started }
          : {}),
      },
      2,
    )
  })

  events.sort((a, b) => a.time - b.time || a.priority - b.priority || a.order - b.order)
  return {
    nodes,
    edges,
    events: events.map((event) => ({
      id: event.id,
      timestamp: event.timestamp,
      time: event.time,
      label: event.label,
      ...(event.detail ? { detail: event.detail } : {}),
      ...(event.durationMs !== undefined ? { durationMs: event.durationMs } : {}),
    })),
  }
}
