import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { effectScope } from 'vue'
import { ApiError } from '../src/shared/api/client'
import {
  OperationController,
  type OperationRecord,
  type OperationRequest,
  type OperationStatus,
  type OperationTransport,
  useOperation,
} from '../src/features/operations'

const IDEMPOTENCY_KEY = '12345678-1234-4234-8234-123456789abc'
const session = vi.hoisted(() => ({
  version: 0,
  listener: null as (() => void) | null,
}))

vi.mock('../src/shared/api/client', async (importOriginal) => ({
  ...(await importOriginal<typeof import('../src/shared/api/client')>()),
  getApiSessionVersion: () => session.version,
  subscribeApiSessionReset: (listener: () => void) => {
    session.listener = listener
    return () => {
      if (session.listener === listener) session.listener = null
    }
  },
}))

function record(status: OperationStatus, request: OperationRequest): OperationRecord {
  return {
    id: 'operation-1',
    user_id: 'user-1',
    profile: request.profile,
    status,
    created_at: 1,
    updated_at: 2,
    request,
  }
}

function transport(): OperationTransport & {
  submit: ReturnType<typeof vi.fn<OperationTransport['submit']>>
  get: ReturnType<typeof vi.fn<OperationTransport['get']>>
  cancel: ReturnType<typeof vi.fn<OperationTransport['cancel']>>
} {
  return {
    submit: vi.fn<OperationTransport['submit']>(),
    get: vi.fn<OperationTransport['get']>(),
    cancel: vi.fn<OperationTransport['cancel']>(),
  }
}

function uncertainError(kind: 'network' | 'timeout' | 'invalid_response'): ApiError {
  return Object.assign(Object.create(ApiError.prototype) as ApiError, { kind })
}

function httpError(status: number, retryAfter: string | null = null): ApiError {
  return new ApiError(status, null, retryAfter)
}

describe('OperationController', () => {
  beforeEach(() => {
    session.version = 0
    session.listener = null
    vi.useFakeTimers()
    vi.spyOn(globalThis.crypto, 'randomUUID').mockReturnValue(IDEMPOTENCY_KEY)
  })

  afterEach(() => {
    vi.useRealTimers()
    vi.restoreAllMocks()
  })

  it('создаёт один ключ и неизменяемый snapshot на подтверждённый запуск', async () => {
    const api = transport()
    api.submit.mockImplementation(async (request) => record('queued', request))
    const controller = new OperationController({ transport: api })
    const sourceIds = ['source-1']
    const parameters = { threshold: 0.5 }

    await controller.start({ profile: 'prepare', source_ids: sourceIds, parameters })
    sourceIds.push('source-2')
    parameters.threshold = 0.9

    const submitted = api.submit.mock.calls[0]?.[0]
    expect(submitted).toEqual({
      profile: 'prepare',
      source_ids: ['source-1'],
      parameters: { threshold: 0.5 },
      idempotency_key: IDEMPOTENCY_KEY,
    })
    expect(Object.isFrozen(submitted)).toBe(true)
    expect(Object.isFrozen(submitted?.source_ids)).toBe(true)
    expect(Object.isFrozen(submitted?.parameters)).toBe(true)
    expect(() => controller.start({ profile: 'prepare' })).toThrow(
      'Для контроллера уже создан подтверждённый запуск.',
    )
    expect(crypto.randomUUID).toHaveBeenCalledOnce()
    controller.dispose()
  })

  it('после неопределённого результата повторяет POST только вручную с прежним ключом', async () => {
    const api = transport()
    api.submit
      .mockRejectedValueOnce(uncertainError('timeout'))
      .mockImplementationOnce(async (request) => record('queued', request))
    const controller = new OperationController({ transport: api })

    await expect(controller.start({ profile: 'prepare' })).rejects.toMatchObject({
      kind: 'timeout',
    })
    expect(controller.state.status).toBe('unknown')
    expect(api.submit).toHaveBeenCalledOnce()

    await controller.retrySubmit()

    expect(api.submit).toHaveBeenCalledTimes(2)
    expect(api.submit.mock.calls[1]?.[0]).toBe(api.submit.mock.calls[0]?.[0])
    expect(controller.state.status).toBe('queued')
    controller.dispose()
  })

  it('считает потерянный ответ gateway неопределённым результатом submit', async () => {
    const api = transport()
    api.submit
      .mockRejectedValueOnce(httpError(502))
      .mockImplementationOnce(async (request) => record('queued', request))
    const controller = new OperationController({ transport: api })

    await expect(controller.start({ profile: 'prepare' })).rejects.toMatchObject({ status: 502 })
    expect(controller.state.status).toBe('unknown')

    await controller.retrySubmit()
    expect(api.submit.mock.calls[1]?.[0]).toBe(api.submit.mock.calls[0]?.[0])
    controller.dispose()
  })

  it('наблюдение за существующей операцией не разрешает запустить новую тем же контроллером', async () => {
    const api = transport()
    api.get.mockResolvedValue(
      record('queued', { profile: 'prepare', idempotency_key: IDEMPOTENCY_KEY }),
    )
    const controller = new OperationController({ transport: api })
    await controller.watch('operation-1')
    expect(() => controller.start({ profile: 'prepare' })).toThrow(
      'Для контроллера уже создан подтверждённый запуск.',
    )
    expect(api.submit).not.toHaveBeenCalled()
    controller.dispose()
  })

  it('останавливает polling после терминального состояния', async () => {
    const api = transport()
    api.submit.mockImplementation(async (request) => record('queued', request))
    api.get.mockImplementation(async () => record('completed', api.submit.mock.calls[0]![0]))
    const controller = new OperationController({ pollIntervalMs: 100, transport: api })

    await controller.start({ profile: 'prepare' })
    await vi.advanceTimersByTimeAsync(100)
    expect(controller.state.status).toBe('completed')

    await vi.advanceTimersByTimeAsync(1_000)
    expect(api.get).toHaveBeenCalledOnce()
    controller.dispose()
  })

  it('не применяет поздний ответ polling после cancel', async () => {
    const api = transport()
    let resolvePoll!: (value: OperationRecord) => void
    api.submit.mockImplementation(async (request) => record('queued', request))
    api.get.mockImplementation(
      async () =>
        await new Promise<OperationRecord>((resolve) => {
          resolvePoll = resolve
        }),
    )
    api.cancel.mockImplementation(async () => record('cancelled', api.submit.mock.calls[0]![0]))
    const controller = new OperationController({ pollIntervalMs: 100, transport: api })

    await controller.start({ profile: 'prepare' })
    await vi.advanceTimersByTimeAsync(100)
    await controller.cancel()
    resolvePoll(record('running', api.submit.mock.calls[0]![0]))
    await Promise.resolve()
    await Promise.resolve()

    expect(controller.state.status).toBe('cancelled')
    await vi.advanceTimersByTimeAsync(1_000)
    expect(api.get).toHaveBeenCalledOnce()
    controller.dispose()
  })

  it('учитывает Retry-After для следующего polling после 503', async () => {
    const api = transport()
    api.submit.mockImplementation(async (request) => record('queued', request))
    api.get
      .mockRejectedValueOnce(httpError(503, '10'))
      .mockImplementationOnce(async () => record('completed', api.submit.mock.calls[0]![0]))
    const controller = new OperationController({ pollIntervalMs: 100, transport: api })

    await controller.start({ profile: 'prepare' })
    await vi.advanceTimersByTimeAsync(100)
    await vi.advanceTimersByTimeAsync(9_999)
    expect(api.get).toHaveBeenCalledOnce()

    await vi.advanceTimersByTimeAsync(1)
    expect(api.get).toHaveBeenCalledTimes(2)
    expect(controller.state.status).toBe('completed')
    controller.dispose()
  })

  it('не продолжает polling после постоянной ошибки чтения', async () => {
    const api = transport()
    api.submit.mockImplementation(async (request) => record('queued', request))
    api.get.mockRejectedValue(httpError(404))
    const controller = new OperationController({ pollIntervalMs: 100, transport: api })

    await controller.start({ profile: 'prepare' })
    await vi.advanceTimersByTimeAsync(1_000)

    expect(api.get).toHaveBeenCalledOnce()
    expect(controller.state.error).toMatchObject({ status: 404 })
    controller.dispose()
  })

  it('не отправляет два cancel параллельно', async () => {
    const api = transport()
    let resolveCancel!: (value: OperationRecord) => void
    api.submit.mockImplementation(async (request) => record('running', request))
    api.cancel.mockImplementation(
      async () =>
        await new Promise<OperationRecord>((resolve) => {
          resolveCancel = resolve
        }),
    )
    const controller = new OperationController({ transport: api })
    await controller.start({ profile: 'prepare' })

    const first = controller.cancel()
    const second = controller.cancel()
    expect(second).toBe(first)
    expect(api.cancel).toHaveBeenCalledOnce()

    resolveCancel(record('cancelled', api.submit.mock.calls[0]![0]))
    await first
    controller.dispose()
  })

  it('отклоняет некорректный интервал polling', () => {
    expect(() => new OperationController({ pollIntervalMs: 0, transport: transport() })).toThrow(
      'Интервал опроса должен быть от 100 до 60000 миллисекунд.',
    )
    expect(
      () => new OperationController({ pollIntervalMs: Number.NaN, transport: transport() }),
    ).toThrow('Интервал опроса должен быть от 100 до 60000 миллисекунд.')
  })

  it('наблюдает существующую операцию без submit', async () => {
    const api = transport()
    const existingRequest: OperationRequest = {
      profile: 'prepare',
      idempotency_key: IDEMPOTENCY_KEY,
    }
    api.get.mockResolvedValue(record('completed', existingRequest))
    const controller = new OperationController({ transport: api })

    await controller.watch('operation-1')

    expect(api.submit).not.toHaveBeenCalled()
    expect(api.get).toHaveBeenCalledWith('operation-1', expect.any(AbortSignal))
    expect(controller.state.status).toBe('completed')
    controller.dispose()
  })

  it('dispose очищает polling и отменяет текущий запрос', async () => {
    const api = transport()
    let submitSignal: AbortSignal | undefined
    api.submit.mockImplementation(async (request, signal) => {
      submitSignal = signal
      return record('queued', request)
    })
    const controller = new OperationController({ pollIntervalMs: 100, transport: api })

    await controller.start({ profile: 'prepare' })
    controller.dispose()
    await vi.advanceTimersByTimeAsync(1_000)

    expect(submitSignal?.aborted).toBe(true)
    expect(api.get).not.toHaveBeenCalled()
    expect(() => controller.retrySubmit()).toThrow('Контроллер операции уже освобождён.')
  })

  it('Vue scope освобождает контроллер и polling при уходе со страницы', async () => {
    const api = transport()
    api.submit.mockImplementation(async (request) => record('queued', request))
    const scope = effectScope()
    const operation = scope.run(() => useOperation({ pollIntervalMs: 100, transport: api }))!
    await operation.start({ profile: 'prepare' })
    expect(operation.state.value.status).toBe('queued')
    scope.stop()
    await vi.advanceTimersByTimeAsync(1000)
    expect(api.get).not.toHaveBeenCalled()
    expect(() => operation.retrySubmit()).toThrow('Контроллер операции уже освобождён.')
  })

  it('останавливает polling и забывает запуск при смене сессии', async () => {
    const api = transport()
    api.submit.mockImplementation(async (request) => record('queued', request))
    const controller = new OperationController({ pollIntervalMs: 100, transport: api })
    await controller.start({ profile: 'prepare' })

    session.version += 1
    session.listener?.()
    await vi.advanceTimersByTimeAsync(1_000)

    expect(controller.state).toMatchObject({
      status: 'idle',
      operation: null,
      request: null,
    })
    expect(api.get).not.toHaveBeenCalled()
    controller.dispose()
  })
})
