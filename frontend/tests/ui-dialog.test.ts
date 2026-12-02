import { mount } from '@vue/test-utils'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { defineComponent, nextTick, ref } from 'vue'
import UiDialog from '../src/shared/ui/UiDialog.vue'

beforeEach(() => {
  Object.defineProperty(HTMLDialogElement.prototype, 'showModal', {
    configurable: true,
    value: vi.fn(function (this: HTMLDialogElement) {
      this.setAttribute('open', '')
    }),
  })
  Object.defineProperty(HTMLDialogElement.prototype, 'close', {
    configurable: true,
    value: vi.fn(function (this: HTMLDialogElement) {
      this.removeAttribute('open')
      this.dispatchEvent(new Event('close'))
    }),
  })
})

afterEach(() => {
  document.body.innerHTML = ''
  document.body.style.overflow = ''
  delete (HTMLDialogElement.prototype as Partial<HTMLDialogElement>).showModal
  delete (HTMLDialogElement.prototype as Partial<HTMLDialogElement>).close
  vi.restoreAllMocks()
})

function mountControlled(options: { open?: boolean; busy?: boolean } = {}) {
  const trigger = document.createElement('button')
  trigger.dataset.trigger = ''
  trigger.textContent = 'Открыть'
  document.body.append(trigger)

  const Host = defineComponent({
    components: { UiDialog },
    setup() {
      const open = ref(options.open ?? false)
      const busy = ref(options.busy ?? false)
      return { open, busy }
    },
    template: `
      <UiDialog v-model:open="open" title="Заголовок" description="Описание" :busy="busy">
        <input autofocus data-initial />
        <template #footer><button data-footer>Готово</button></template>
      </UiDialog>
    `,
  })

  return { wrapper: mount(Host, { attachTo: document.body }), trigger }
}

describe('UiDialog', () => {
  it('синхронизирует v-model с native dialog и блокировкой прокрутки', async () => {
    const { wrapper } = mountControlled()
    const vm = wrapper.vm as unknown as { open: boolean }
    const element = wrapper.get('dialog').element as HTMLDialogElement

    vm.open = true
    await nextTick()

    expect(element.open).toBe(true)
    expect(document.body.style.overflow).toBe('hidden')

    vm.open = false
    await nextTick()

    expect(element.open).toBe(false)
    expect(document.body.style.overflow).toBe('')
    wrapper.unmount()
  })

  it('закрывается по cancel и клику только по подложке', async () => {
    const { wrapper } = mountControlled({ open: true })
    const vm = wrapper.vm as unknown as { open: boolean }
    const element = wrapper.get('dialog').element as HTMLDialogElement
    await nextTick()

    const cancel = new Event('cancel', { cancelable: true })
    element.dispatchEvent(cancel)
    await nextTick()
    expect(cancel.defaultPrevented).toBe(true)
    expect(vm.open).toBe(false)

    vm.open = true
    await nextTick()
    await wrapper.get('.ui-dialog__surface').trigger('click')
    expect(vm.open).toBe(true)

    await wrapper.get('dialog').trigger('click')
    expect(vm.open).toBe(false)
    wrapper.unmount()
  })

  it('не позволяет пользователю закрыть занятый диалог', async () => {
    const { wrapper } = mountControlled({ open: true, busy: true })
    const vm = wrapper.vm as unknown as { open: boolean }
    const element = wrapper.get('dialog').element as HTMLDialogElement
    await nextTick()

    element.dispatchEvent(new Event('cancel', { cancelable: true }))
    await wrapper.get('dialog').trigger('click')
    await wrapper.get('[aria-label="Закрыть"]').trigger('click')

    expect(vm.open).toBe(true)
    expect(wrapper.get('[aria-label="Закрыть"]').attributes('disabled')).toBeDefined()
    wrapper.unmount()
  })

  it('переводит фокус внутрь и возвращает его при закрытии и размонтировании', async () => {
    const { wrapper, trigger } = mountControlled()
    const vm = wrapper.vm as unknown as { open: boolean }
    trigger.focus()

    vm.open = true
    await nextTick()
    await nextTick()
    expect(document.activeElement).toBe(wrapper.get('[data-initial]').element)

    vm.open = false
    await nextTick()
    expect(document.activeElement).toBe(trigger)

    vm.open = true
    await nextTick()
    wrapper.unmount()
    expect(document.activeElement).toBe(trigger)
  })

  it('не снимает общую блокировку прокрутки до закрытия последнего диалога', async () => {
    const { wrapper: first } = mountControlled({ open: true })
    const { wrapper: second } = mountControlled({ open: true })
    await nextTick()
    await nextTick()

    first.unmount()
    expect(document.body.style.overflow).toBe('hidden')

    second.unmount()
    expect(document.body.style.overflow).toBe('')
  })
})
