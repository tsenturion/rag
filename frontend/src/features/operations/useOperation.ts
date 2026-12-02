import { onScopeDispose, readonly, shallowRef } from 'vue'
import { OperationController, type OperationControllerOptions } from './controller'

/** Связывает жизненный цикл операции с Vue scope: уход со страницы останавливает polling, не серверную работу. */
export function useOperation(options: OperationControllerOptions = {}) {
  const controller = new OperationController(options)
  const state = shallowRef(controller.state)
  const unsubscribe = controller.subscribe((value) => {
    state.value = value
  })
  onScopeDispose(() => {
    unsubscribe()
    controller.dispose()
  })
  return {
    state: readonly(state),
    start: controller.start.bind(controller),
    watch: controller.watch.bind(controller),
    retrySubmit: controller.retrySubmit.bind(controller),
    cancel: controller.cancel.bind(controller),
  }
}
