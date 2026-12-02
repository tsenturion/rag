import { mount } from '@vue/test-utils'
import { afterEach, describe, expect, it, vi } from 'vitest'
import UiRichText from '../src/shared/ui/UiRichText.vue'
import { renderMarkdown } from '../src/shared/lib/markdown'

afterEach(() => {
  vi.restoreAllMocks()
})

describe('renderMarkdown', () => {
  it('удаляет исполняемый HTML и источники внешних загрузок', () => {
    const html = renderMarkdown(
      '<script>alert(1)</script><img src="https://example.test/tracker.png" onerror="alert(2)">\n\n![описание](https://example.test/image.png)',
    )

    expect(html).not.toContain('<script')
    expect(html).not.toContain('<img')
    expect(html).not.toContain('onerror')
    expect(html).not.toContain('https://example.test')
    expect(html).toContain('описание')
  })

  it('оставляет безопасные ссылки и обезвреживает опасные протоколы', () => {
    const html = renderMarkdown(
      '[сайт](https://example.com) [почта](mailto:test@example.com) [опасная](javascript:alert(1)) [файл](file:///tmp/a)',
    )

    expect(html).toContain(
      '<a href="https://example.com" target="_blank" rel="noopener noreferrer">сайт</a>',
    )
    expect(html).toContain('href="mailto:test@example.com"')
    expect(html).not.toContain('javascript:')
    expect(html).not.toContain('file:')
    expect(html).toContain('опасная')
    expect(html).toContain('файл')
  })

  it('подсвечивает только зарегистрированный язык и делает таблицу доступной', () => {
    const html = renderMarkdown('```json\n{"ok": true}\n```\n\n| A | B |\n| - | - |\n| 1 | 2 |')

    expect(html).toContain('class="hljs language-json"')
    expect(html).toContain('class="hljs-attr"')
    expect(html).toContain('class="rich-text__table-scroll"')
    expect(html).toContain('tabindex="0"')
    expect(html).toContain('aria-label="Прокручиваемая таблица"')
  })
})

describe('UiRichText', () => {
  it('копирует точный текст блока кода и сообщает об успехе', async () => {
    const writeText = vi.fn().mockResolvedValue(undefined)
    Object.defineProperty(navigator, 'clipboard', {
      configurable: true,
      value: { writeText },
    })
    const wrapper = mount(UiRichText, {
      props: { text: '```ts\nconst value = 1\n```' },
    })

    await wrapper.get<HTMLButtonElement>('[data-code-copy]').trigger('click')

    expect(writeText).toHaveBeenCalledWith('const value = 1')
    expect(wrapper.emitted('copied')).toHaveLength(1)
    expect(wrapper.get('[role="status"]').text()).toBe('Код скопирован')
  })

  it('сообщает об ошибке clipboard', async () => {
    Object.defineProperty(navigator, 'clipboard', {
      configurable: true,
      value: { writeText: vi.fn().mockRejectedValue(new Error('denied')) },
    })
    const wrapper = mount(UiRichText, { props: { text: '```\ntext\n```' } })

    await wrapper.get<HTMLButtonElement>('[data-code-copy]').trigger('click')

    expect(wrapper.emitted('copy-error')).toHaveLength(1)
    expect(wrapper.get('[role="status"]').text()).toBe('Не удалось скопировать код')
  })

  it('показывает plain-текст без интерпретации HTML и Markdown', () => {
    const wrapper = mount(UiRichText, {
      props: { text: '# Заголовок\n<script>alert(1)</script>', format: 'plain' },
    })

    expect(wrapper.find('h1').exists()).toBe(false)
    expect(wrapper.find('script').exists()).toBe(false)
    expect(wrapper.get('.rich-text__plain').text()).toContain('# Заголовок')
  })
})
