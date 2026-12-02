import { ApiError, getApiSessionVersion, subscribeApiSessionReset } from '../../shared/api/client'
import {
  cancelOperation,
  getOperation,
  submitOperation,
  type OperationRecord,
  type OperationRequest,
  type OperationStatus,
} from './api'

export type OperationLaunchInput = Omit<OperationRequest, 'idempotency_key'>
export type OperationClientStatus = 'idle' | 'submitting' | 'unknown' | OperationStatus

export interface OperationClientState {
  status: OperationClientStatus
  operation: OperationRecord | null
  request: Readonly<OperationRequest> | null
  error: unknown
}

export interface OperationTransport {
  submit(request: OperationRequest, signal?: AbortSignal): Promise<OperationRecord>
  get(operationId: string, signal?: AbortSignal): Promise<OperationRecord>
  cancel(operationId: string, signal?: AbortSignal): Promise<OperationRecord>
}

export interface OperationControllerOptions {
  pollIntervalMs?: number
  transport?: OperationTransport
}

const ACTIVE_STATUSES: ReadonlySet<OperationStatus> = new Set([
  'queued',
  'running',
  'cancel_requested',
])

const defaultTransport: OperationTransport = {
  submit: submitOperation,
  get: getOperation,
  cancel: cancelOperation,
}

/** Один подтверждённый запуск или наблюдение за существующим: ключ и статус не смешиваются с новой работой. */
export class OperationController {
  private currentState: OperationClientState = {
    status: 'idle',
    operation: null,
    request: null,
    error: null,
  }
  private readonly listeners = new Set<(state: OperationClientState) => void>()
  private readonly pollIntervalMs: number
  private readonly transport: OperationTransport
  private readonly unsubscribeSessionReset: () => void
  private pollTimer: ReturnType<typeof setTimeout> | null = null
  private requestController: AbortController | null = null
  private submitPromise: Promise<OperationRecord | null> | null = null
  private cancelPromise: Promise<OperationRecord | null> | null = null
  private watchPromise: Promise<OperationRecord | null> | null = null
  private sessionVersion = getApiSessionVersion()
  private disposed = false

  constructor(options: OperationControllerOptions = {}) {
    this.pollIntervalMs = options.pollIntervalMs ?? 2_000
    if (
      !Number.isFinite(this.pollIntervalMs) ||
      this.pollIntervalMs < 100 ||
      this.pollIntervalMs > 60_000
    ) {
      throw new RangeError('Интервал опроса должен быть от 100 до 60000 миллисекунд.')
    }
    this.transport = options.transport ?? defaultTransport
    this.unsubscribeSessionReset = subscribeApiSessionReset(() => this.handleSessionReset())
  }

  get state(): OperationClientState {
    return this.currentState
  }

  subscribe(listener: (state: OperationClientState) => void): () => void {
    this.assertUsable()
    this.listeners.add(listener)
    listener(this.currentState)
    return () => this.listeners.delete(listener)
  }

  start(input: OperationLaunchInput): Promise<OperationRecord | null> {
    this.assertUsable()
    if (this.currentState.request || this.currentState.operation || this.watchPromise) {
      throw new Error('Для контроллера уже создан подтверждённый запуск.')
    }

    const request = snapshotRequest(input)
    this.setState({ status: 'submitting', operation: null, request, error: null })
    return this.submit(request)
  }

  retrySubmit(): Promise<OperationRecord | null> {
    // Даже после gateway timeout повторяется тот же snapshot, а не новое оплачиваемое задание.
    this.assertUsable()
    const request = this.currentState.request
    if (!request) throw new Error('Нет сохранённого запроса для повторной отправки.')
    if (this.submitPromise) return this.submitPromise
    if (!['idle', 'unknown'].includes(this.currentState.status)) {
      throw new Error('Операция уже принята сервером.')
    }

    this.setState({ ...this.currentState, status: 'submitting', error: null })
    return this.submit(request)
  }

  watch(operationId: string): Promise<OperationRecord | null> {
    this.assertUsable()
    if (this.currentState.request || this.currentState.operation) {
      throw new Error('Контроллер уже связан с операцией.')
    }
    if (this.watchPromise) return this.watchPromise

    const version = this.sessionVersion
    const controller = this.replaceRequestController()
    const promise = this.transport
      .get(operationId, controller.signal)
      .then((record) => {
        if (!this.isCurrentRequest(version, controller)) return null
        this.applyRecord(record)
        return record
      })
      .catch((error: unknown) => {
        if (!this.isCurrentRequest(version, controller)) return null
        this.setState({ ...this.currentState, error })
        throw error
      })
      .finally(() => {
        if (this.watchPromise === promise) this.watchPromise = null
      })
    this.watchPromise = promise
    return promise
  }

  cancel(): Promise<OperationRecord | null> {
    this.assertUsable()
    if (this.cancelPromise) return this.cancelPromise
    const operation = this.currentState.operation
    if (!operation || !ACTIVE_STATUSES.has(operation.status)) return Promise.resolve(operation)

    this.clearPollTimer()
    const version = this.sessionVersion
    const controller = this.replaceRequestController()
    const promise = this.transport
      .cancel(operation.id, controller.signal)
      .then((record) => {
        if (!this.isCurrentRequest(version, controller)) return null
        this.applyRecord(record)
        return record
      })
      .catch((error: unknown) => {
        if (!this.isCurrentRequest(version, controller)) return null
        this.setState({ ...this.currentState, error })
        this.schedulePoll(pollDelay(error, this.pollIntervalMs))
        throw error
      })
      .finally(() => {
        if (this.cancelPromise === promise) this.cancelPromise = null
      })
    this.cancelPromise = promise
    return promise
  }

  dispose(): void {
    if (this.disposed) return
    this.disposed = true
    this.clearPollTimer()
    // Это отмена клиентского ожидания, не повторный вызов серверного cancel endpoint.
    this.requestController?.abort()
    this.requestController = null
    this.unsubscribeSessionReset()
    this.listeners.clear()
  }

  private submit(request: Readonly<OperationRequest>): Promise<OperationRecord | null> {
    const version = this.sessionVersion
    const controller = this.replaceRequestController()
    const promise = this.transport
      .submit(request, controller.signal)
      .then((record) => {
        if (!this.isCurrentRequest(version, controller)) return null
        this.applyRecord(record)
        return record
      })
      .catch((error: unknown) => {
        if (!this.isCurrentRequest(version, controller)) return null
        const status = isUncertainSubmit(error) ? 'unknown' : 'idle'
        this.setState({ ...this.currentState, status, error })
        throw error
      })
      .finally(() => {
        if (this.submitPromise === promise) this.submitPromise = null
      })
    this.submitPromise = promise
    return promise
  }

  private applyRecord(record: OperationRecord): void {
    this.setState({ ...this.currentState, status: record.status, operation: record, error: null })
    if (ACTIVE_STATUSES.has(record.status)) this.schedulePoll()
    else this.clearPollTimer()
  }

  private schedulePoll(delayMs = this.pollIntervalMs): void {
    this.clearPollTimer()
    if (this.disposed || !ACTIVE_STATUSES.has(this.currentState.operation?.status ?? 'completed')) {
      return
    }
    // Очень длинный Retry-After не превращается в 1 ms из-за переполнения setTimeout.
    if (!Number.isFinite(delayMs) || delayMs > 2_147_483_647) return
    this.pollTimer = setTimeout(() => void this.poll(), delayMs)
  }

  private async poll(): Promise<void> {
    this.pollTimer = null
    const operation = this.currentState.operation
    if (!operation || !ACTIVE_STATUSES.has(operation.status) || this.disposed) return

    const version = this.sessionVersion
    const controller = this.replaceRequestController()
    try {
      const record = await this.transport.get(operation.id, controller.signal)
      if (this.isCurrentRequest(version, controller)) this.applyRecord(record)
    } catch (error) {
      if (!this.isCurrentRequest(version, controller)) return
      this.setState({ ...this.currentState, error })
      if (!stopsPolling(error)) this.schedulePoll(pollDelay(error, this.pollIntervalMs))
    }
  }

  private replaceRequestController(): AbortController {
    this.requestController?.abort()
    const controller = new AbortController()
    this.requestController = controller
    return controller
  }

  private handleSessionReset(): void {
    this.sessionVersion = getApiSessionVersion()
    this.clearPollTimer()
    this.requestController?.abort()
    this.requestController = null
    this.submitPromise = null
    this.cancelPromise = null
    this.watchPromise = null
    this.setState({ status: 'idle', operation: null, request: null, error: null })
  }

  private isCurrent(version: number): boolean {
    return !this.disposed && version === this.sessionVersion && version === getApiSessionVersion()
  }

  private isCurrentRequest(version: number, controller: AbortController): boolean {
    return (
      this.isCurrent(version) && this.requestController === controller && !controller.signal.aborted
    )
  }

  private clearPollTimer(): void {
    if (this.pollTimer !== null) clearTimeout(this.pollTimer)
    this.pollTimer = null
  }

  private setState(state: OperationClientState): void {
    this.currentState = state
    for (const listener of this.listeners) listener(state)
  }

  private assertUsable(): void {
    if (this.disposed) throw new Error('Контроллер операции уже освобождён.')
  }
}

function snapshotRequest(input: OperationLaunchInput): Readonly<OperationRequest> {
  const request: OperationRequest = {
    ...input,
    idempotency_key: crypto.randomUUID(),
    ...(input.source_ids ? { source_ids: [...input.source_ids] } : {}),
    ...(input.parameters ? { parameters: { ...input.parameters } } : {}),
  }
  if (request.source_ids) Object.freeze(request.source_ids)
  if (request.parameters) Object.freeze(request.parameters)
  return Object.freeze(request)
}

function isUncertainSubmit(error: unknown): boolean {
  return (
    error instanceof ApiError &&
    (error.kind === 'network' ||
      error.kind === 'timeout' ||
      error.kind === 'invalid_response' ||
      (error.kind === 'http' && (error.status === 408 || error.status >= 500)))
  )
}

function stopsPolling(error: unknown): boolean {
  return (
    error instanceof ApiError &&
    error.kind === 'http' &&
    [401, 403, 404, 422].includes(error.status)
  )
}

function pollDelay(error: unknown, defaultDelayMs: number): number {
  if (
    error instanceof ApiError &&
    error.kind === 'http' &&
    (error.status === 429 || error.status === 503)
  ) {
    return Math.max(defaultDelayMs, error.retryAfterMs ?? 0)
  }
  return defaultDelayMs
}
