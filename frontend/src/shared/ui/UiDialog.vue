<script lang="ts">
let openDialogCount = 0
let initialBodyOverflow = ''
</script>

<script setup lang="ts">
import { nextTick, onBeforeUnmount, ref, useId, watch } from 'vue'
import { X } from 'lucide-vue-next'

const props = withDefaults(
  defineProps<{
    title: string
    description?: string
    busy?: boolean
  }>(),
  { description: '', busy: false },
)

const open = defineModel<boolean>('open', { default: false })

const dialog = ref<HTMLDialogElement | null>(null)
const titleId = useId()
const descriptionId = useId()
let previouslyFocused: HTMLElement | null = null
let scrollLocked = false

function lockBodyScroll() {
  if (scrollLocked || typeof document === 'undefined') return

  if (openDialogCount === 0) initialBodyOverflow = document.body.style.overflow
  openDialogCount += 1
  scrollLocked = true
  document.body.style.overflow = 'hidden'
}

function unlockBodyScroll() {
  if (!scrollLocked || typeof document === 'undefined') return

  openDialogCount = Math.max(0, openDialogCount - 1)
  scrollLocked = false
  if (openDialogCount === 0) document.body.style.overflow = initialBodyOverflow
}

function restoreFocus() {
  const target = previouslyFocused
  previouslyFocused = null
  if (target?.isConnected) target.focus()
}

function focusInitialElement(element: HTMLDialogElement) {
  const target =
    element.querySelector<HTMLElement>('[autofocus]') ??
    element.querySelector<HTMLElement>(
      'button:not([disabled]), [href], input:not([disabled]), select:not([disabled]), textarea:not([disabled]), [tabindex]:not([tabindex="-1"])',
    )
  target?.focus()
}

async function showDialog(element: HTMLDialogElement) {
  if (typeof document !== 'undefined' && document.activeElement instanceof HTMLElement) {
    previouslyFocused = document.activeElement
  }

  try {
    if (typeof element.showModal === 'function') element.showModal()
    else element.setAttribute('open', '')
  } catch {
    open.value = false
    previouslyFocused = null
    return
  }

  lockBodyScroll()
  await nextTick()
  if (open.value && dialog.value === element && element.open) focusInitialElement(element)
}

function hideDialog(element: HTMLDialogElement) {
  if (element.open) {
    if (typeof element.close === 'function') element.close()
    else element.removeAttribute('open')
  }
  unlockBodyScroll()
  restoreFocus()
}

function requestClose() {
  if (!props.busy) open.value = false
}

function handleCancel(event: Event) {
  event.preventDefault()
  requestClose()
}

function handleTab(event: KeyboardEvent) {
  if (event.key !== 'Tab' || !dialog.value) return
  const controls = [
    ...dialog.value.querySelectorAll<HTMLElement>(
      'button:not([disabled]), a[href], input:not([disabled]), select:not([disabled]), textarea:not([disabled]), [tabindex]:not([tabindex="-1"])',
    ),
  ].filter((element) => element.getClientRects().length && !element.closest('[hidden]'))
  const first = controls[0]
  const last = controls.at(-1)
  // Native dialog делает фон inert. Явное замыкание краёв дополнительно
  // исключает переход Tab в браузерную панель до первого элемента диалога.
  if (
    (event.shiftKey && document.activeElement === first) ||
    (!event.shiftKey && document.activeElement === last)
  ) {
    event.preventDefault()
    ;(event.shiftKey ? last : first)?.focus()
  }
}

function handleBackdropClick(event: MouseEvent) {
  if (event.target === event.currentTarget) requestClose()
}

function handleNativeClose() {
  unlockBodyScroll()
  restoreFocus()
  if (open.value) open.value = false
}

watch(
  [open, dialog],
  ([isOpen, element]) => {
    if (!element) return
    if (isOpen && !element.open) void showDialog(element)
    if (!isOpen && element.open) hideDialog(element)
  },
  { immediate: true, flush: 'post' },
)

onBeforeUnmount(() => {
  const element = dialog.value
  if (element?.open) {
    if (typeof element.close === 'function') element.close()
    else element.removeAttribute('open')
  }
  unlockBodyScroll()
  restoreFocus()
})
</script>

<template>
  <dialog
    ref="dialog"
    class="ui-dialog"
    :aria-labelledby="titleId"
    :aria-describedby="description ? descriptionId : undefined"
    :aria-busy="busy || undefined"
    @cancel="handleCancel"
    @keydown="handleTab"
    @click="handleBackdropClick"
    @close="handleNativeClose"
  >
    <div class="ui-dialog__surface">
      <header class="ui-dialog__header">
        <div>
          <h2 :id="titleId">{{ title }}</h2>
          <p v-if="description" :id="descriptionId">{{ description }}</p>
        </div>
        <button
          class="ui-icon-button"
          type="button"
          aria-label="Закрыть"
          :disabled="busy"
          @click="requestClose"
        >
          <X aria-hidden="true" />
        </button>
      </header>

      <div class="ui-dialog__body">
        <slot />
      </div>

      <footer v-if="$slots.footer" class="ui-dialog__footer">
        <slot name="footer" />
      </footer>
    </div>
  </dialog>
</template>
