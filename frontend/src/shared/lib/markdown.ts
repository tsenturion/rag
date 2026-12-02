import DOMPurify from 'dompurify'
import hljs from 'highlight.js/lib/core'
import bash from 'highlight.js/lib/languages/bash'
import json from 'highlight.js/lib/languages/json'
import python from 'highlight.js/lib/languages/python'
import typescript from 'highlight.js/lib/languages/typescript'
import { Marked, Renderer } from 'marked'

hljs.registerLanguage('bash', bash)
hljs.registerLanguage('json', json)
hljs.registerLanguage('python', python)
hljs.registerLanguage('typescript', typescript)

const languageAliases: Readonly<Record<string, string>> = {
  bash: 'bash',
  json: 'json',
  py: 'python',
  python: 'python',
  sh: 'bash',
  shell: 'bash',
  ts: 'typescript',
  typescript: 'typescript',
}

const renderer = new Renderer()

function escapeHtml(value: string): string {
  return value
    .replaceAll('&', '&amp;')
    .replaceAll('<', '&lt;')
    .replaceAll('>', '&gt;')
    .replaceAll('"', '&quot;')
    .replaceAll("'", '&#39;')
}

function safeLinkHref(href: string): string | null {
  const value = href.trim()

  if (
    value.startsWith('#') ||
    value.startsWith('/') ||
    value.startsWith('./') ||
    value.startsWith('../')
  ) {
    return value
  }

  try {
    const url = new URL(value)
    return url.protocol === 'http:' || url.protocol === 'https:' || url.protocol === 'mailto:'
      ? value
      : null
  } catch {
    return null
  }
}

renderer.code = ({ text, lang }) => {
  const requestedLanguage = lang?.trim().split(/\s+/, 1)[0]?.toLowerCase()
  const language = requestedLanguage ? languageAliases[requestedLanguage] : undefined
  const highlighted = language
    ? hljs.highlight(text, { language, ignoreIllegals: true }).value
    : escapeHtml(text)
  const languageClass = language ? ` language-${language}` : ''

  return `<pre class="ui-code" tabindex="0" aria-label="Блок кода"><code class="hljs${languageClass}">${highlighted}</code></pre>\n`
}

renderer.link = function ({ href, title, tokens }) {
  const label = this.parser.parseInline(tokens)
  const safeHref = safeLinkHref(href)

  if (!safeHref) return label

  const titleAttribute = title ? ` title="${escapeHtml(title)}"` : ''
  return `<a href="${escapeHtml(safeHref)}" target="_blank" rel="noopener noreferrer"${titleAttribute}>${label}</a>`
}

renderer.image = ({ text }) => escapeHtml(text)
renderer.html = () => ''

renderer.table = function (token) {
  const header = token.header
    .map((cell) => `<th scope="col">${this.parser.parseInline(cell.tokens)}</th>`)
    .join('')
  const body = token.rows
    .map(
      (row) =>
        `<tr>${row.map((cell) => `<td>${this.parser.parseInline(cell.tokens)}</td>`).join('')}</tr>`,
    )
    .join('')

  return `<div class="rich-text__table-scroll" role="region" tabindex="0" aria-label="Прокручиваемая таблица"><table><thead><tr>${header}</tr></thead><tbody>${body}</tbody></table></div>\n`
}

const marked = new Marked({
  async: false,
  breaks: true,
  gfm: true,
  renderer,
})

export function renderMarkdown(text: string): string {
  const rendered = marked.parse(text) as string

  return DOMPurify.sanitize(rendered, {
    ADD_ATTR: ['target'],
    FORBID_ATTR: ['style', 'src', 'srcset', 'data-code-copy'],
    FORBID_TAGS: [
      'audio',
      'button',
      'embed',
      'form',
      'iframe',
      'img',
      'input',
      'link',
      'math',
      'meta',
      'object',
      'source',
      'style',
      'svg',
      'video',
    ],
  })
}

export function renderPlainText(text: string): string {
  return `<div class="rich-text__plain">${escapeHtml(text)}</div>`
}
