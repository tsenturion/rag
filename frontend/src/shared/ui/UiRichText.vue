<script setup lang="ts">
import { Copy } from 'lucide-vue-next'
import { computed, h, nextTick, onBeforeUnmount, onMounted, ref, render, watch } from 'vue'
import { renderMarkdown, renderPlainText } from '../lib/markdown'

const props = withDefaults(
  defineProps<{
    text: string
    format?: 'markdown' | 'plain'
  }>(),
  { format: 'markdown' },
)

const emit = defineEmits<{
  copied: []
  'copy-error': []
}>()

const root = ref<HTMLElement>()
const status = ref('')
const renderedText = computed(() =>
  props.format === 'markdown' ? renderMarkdown(props.text) : renderPlainText(props.text),
)

function removeCopyButtons(): void {
  root.value?.querySelectorAll<HTMLElement>('[data-code-copy]').forEach((button) => {
    render(null, button)
    button.remove()
  })
}

function addCopyButtons(): void {
  if (!root.value || props.format !== 'markdown') return

  root.value.querySelectorAll<HTMLElement>('pre.ui-code').forEach((block) => {
    if (block.querySelector('[data-code-copy]')) return

    const button = document.createElement('button')
    button.type = 'button'
    button.className = 'ui-code__copy'
    button.dataset.codeCopy = ''
    button.setAttribute('aria-label', 'Копировать код')
    button.title = 'Копировать код'
    render(h(Copy, { 'aria-hidden': 'true', size: 16 }), button)
    block.append(button)
  })
}

async function handleClick(event: MouseEvent): Promise<void> {
  const target = event.target
  if (!(target instanceof Element)) return

  const button = target.closest<HTMLButtonElement>('[data-code-copy]')
  const code = button?.closest('pre')?.querySelector('code')
  if (!button || !code) return

  try {
    await navigator.clipboard.writeText(code.textContent ?? '')
    status.value = 'Код скопирован'
    emit('copied')
  } catch {
    status.value = 'Не удалось скопировать код'
    emit('copy-error')
  }
}

watch(
  renderedText,
  async () => {
    removeCopyButtons()
    status.value = ''
    await nextTick()
    addCopyButtons()
  },
  { flush: 'pre' },
)

onMounted(addCopyButtons)
onBeforeUnmount(removeCopyButtons)
</script>

<template>
  <div ref="root" class="reader rich-text" @click="handleClick">
    <!-- HTML прошёл обязательную финальную очистку DOMPurify в markdown.ts. -->
    <!-- eslint-disable-next-line vue/no-v-html -->
    <div class="rich-text__content" v-html="renderedText"></div>
    <span class="rich-text__status" role="status" aria-live="polite">{{ status }}</span>
  </div>
</template>
