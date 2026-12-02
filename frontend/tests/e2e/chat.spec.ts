import { expect, test, type Page, type Route } from '@playwright/test'

const liveUrl = process.env.WEB_E2E_URL
const fixtureMode = !liveUrl || process.env.CHAT_E2E_FIXTURES === '1'
const userId = 'engineer'
const existingId = '11111111-1111-4111-8111-111111111111'
const createdId = '22222222-2222-4222-8222-222222222222'
const now = '2026-10-08T12:00:00Z'

type Summary = {
  id: string
  user_id: string
  title: string
  created_at: string
  updated_at: string
  message_count: number
  preview: string
}

type Message = {
  id: string
  turn_id: string
  role: 'user' | 'assistant'
  content: string
  created_at: string
  status: 'pending' | 'completed' | 'failed'
  response: Record<string, unknown> | null
  error: string | null
}

const appConfig = {
  api_version: 'v1',
  service: 'engineer-support-agent',
  provider: 'fixture',
  model: 'fixture',
  features: {
    chat: true,
    streaming: true,
    resource_management: true,
    operations: true,
    rag: true,
    multi_agent: true,
    orchestration: true,
    human_review: true,
    a2a: false,
    mcp: false,
  },
  authentication: {
    api_key_enabled: false,
    jwt_enabled: false,
    user_scope_enforced: true,
    api_key_header: 'X-API-Key',
    bearer_scheme: 'Bearer',
    browser_session_enabled: true,
    local_login_enabled: true,
    oidc_login_enabled: false,
    csrf_header: 'X-CSRF-Token',
  },
  limits: {
    request_max_chars: 10_000,
    upload_max_bytes: 20_971_520,
    upload_extensions: ['.txt'],
    operation_timeout_seconds: 3600,
    max_history_messages: 50,
    rate_limit_enabled: false,
  },
  openapi_url: '/openapi.json',
  docs_url: '/docs',
}

function response(answer: string, sessionId = existingId) {
  return {
    answer,
    user_id: userId,
    session_id: sessionId,
    tool_calls: ['knowledge_search'],
    citations: [
      {
        reference: 'Документация API',
        point_id: 'point-1',
        chunk_id: 'chunk-external',
        document_id: 'document-1',
        source: 'https://docs.example.test/runbook',
        section: 'Запуск',
        position: 1,
        score: 0.98,
        excerpt: 'Внешний фрагмент',
      },
      {
        reference: 'Локальный регламент',
        point_id: 'point-2',
        chunk_id: 'chunk-local',
        document_id: 'document-2',
        source: 'C:\\regulations\\service.md',
        section: 'Диагностика',
        position: 2,
        score: 0.92,
        excerpt: 'Сохранённый локальный фрагмент без перехода к файлу.',
      },
    ],
    trace: {
      tool_results: [{ name: 'knowledge_search', content: 'Найдено 2 фрагмента', is_error: false }],
    },
    request_id: 'request-chat-1',
    duration_ms: 1250,
    guardrail_action: 'allow',
    review_id: null,
    retrieval: { status: 'completed', retrieved_count: 2, used_count: 2, context_tokens: 120 },
  }
}

function initialMessages(): Message[] {
  const answer =
    '## Результат диагностики\n\nПроверка завершена.\n\n```powershell\nGet-Service api\n```'
  return [
    {
      id: 'aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa',
      turn_id: 'aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa',
      role: 'user',
      content: 'Проверь сервис',
      created_at: now,
      status: 'completed',
      response: null,
      error: null,
    },
    {
      id: 'bbbbbbbb-bbbb-4bbb-8bbb-bbbbbbbbbbbb',
      turn_id: 'aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa',
      role: 'assistant',
      content: answer,
      created_at: now,
      status: 'completed',
      response: response(answer),
      error: null,
    },
  ]
}

async function installChatFixtures(page: Page, title = 'Диагностика сервиса') {
  const summaries: Summary[] = [
    {
      id: existingId,
      user_id: userId,
      title,
      created_at: now,
      updated_at: now,
      message_count: 2,
      preview: 'Проверка завершена',
    },
  ]
  const messages = new Map<string, Message[]>([[existingId, initialMessages()]])
  let holdStream = false
  let releaseStream: (() => void) | null = null

  const json = (route: Route, body: unknown, status = 200) =>
    route.fulfill({ status, contentType: 'application/json', body: JSON.stringify(body) })

  await page.route('**/v1/**', async (route) => {
    const request = route.request()
    const url = new URL(request.url())
    const path = url.pathname

    if (path === '/v1/app/config') return json(route, appConfig)
    if (path === '/v1/auth/session') {
      return json(route, {
        user: {
          username: userId,
          display_name: 'Тестовый инженер',
          roles: ['engineer'],
          active: true,
        },
        csrf_token: 'fixture-csrf-token',
        expires_at: 4_102_444_800,
      })
    }
    if (path === '/v1/auth/me') {
      return json(route, {
        subject: userId,
        roles: ['engineer'],
        permissions: ['session:read', 'session:delete', 'chat:write', 'review:read'],
        auth_method: 'session',
      })
    }
    if (path === '/v1/conversations' && request.method() === 'GET') {
      return json(route, { items: summaries, next_cursor: null })
    }
    if (path === '/v1/conversations' && request.method() === 'POST') {
      expect(request.headers()['x-csrf-token']).toBe('fixture-csrf-token')
      const created: Summary = {
        id: createdId,
        user_id: userId,
        title: 'Новый диалог',
        created_at: now,
        updated_at: now,
        message_count: 0,
        preview: '',
      }
      summaries.unshift(created)
      messages.set(createdId, [])
      return json(route, created, 201)
    }
    if (path === '/v1/chat/stream' && request.method() === 'POST') {
      expect(request.headers()['x-csrf-token']).toBe('fixture-csrf-token')
      if (holdStream) {
        await new Promise<void>((resolve) => {
          releaseStream = resolve
        })
        return route.abort('aborted').catch(() => undefined)
      }

      const input = request.postDataJSON() as {
        message: string
        message_id: string
        session_id: string
        user_id: string
      }
      expect(input.user_id).toBe(userId)
      const answer = '## Новый ответ\n\nОтвет получен через SSE.\n\n```text\nготово\n```'
      const stored = messages.get(input.session_id) || []
      stored.push(
        {
          id: input.message_id,
          turn_id: input.message_id,
          role: 'user',
          content: input.message,
          created_at: now,
          status: 'completed',
          response: null,
          error: null,
        },
        {
          id: 'cccccccc-cccc-4ccc-8ccc-cccccccccccc',
          turn_id: input.message_id,
          role: 'assistant',
          content: answer,
          created_at: now,
          status: 'completed',
          response: response(answer, input.session_id),
          error: null,
        },
      )
      messages.set(input.session_id, stored)
      const summary = summaries.find((item) => item.id === input.session_id)
      if (summary) {
        summary.message_count = stored.length
        summary.preview = 'Ответ получен через SSE'
      }
      const body =
        `event: started\ndata: ${JSON.stringify({ request_id: 'request-chat-1' })}\n\n` +
        `event: result\ndata: ${JSON.stringify(response(answer, input.session_id))}\n\n`
      return route.fulfill({
        status: 200,
        contentType: 'text/event-stream',
        headers: { 'X-Request-ID': 'request-chat-1', 'Cache-Control': 'no-cache' },
        body,
      })
    }

    const match = path.match(/^\/v1\/conversations\/([^/]+)$/)
    if (match) {
      const id = decodeURIComponent(match[1] || '')
      const summary = summaries.find((item) => item.id === id)
      if (!summary) return json(route, { detail: 'not found' }, 404)
      if (request.method() === 'DELETE') {
        expect(request.headers()['x-csrf-token']).toBe('fixture-csrf-token')
        summaries.splice(summaries.indexOf(summary), 1)
        messages.delete(id)
        return route.fulfill({ status: 204, body: '' })
      }
      return json(route, {
        conversation: summary,
        messages: messages.get(id) || [],
        next_cursor: null,
        active_turn: null,
      })
    }

    return json(route, { detail: 'unexpected fixture request' }, 404)
  })

  return {
    holdNextStream() {
      holdStream = true
    },
    releaseHeldStream() {
      releaseStream?.()
      holdStream = false
    },
  }
}

test.describe('страница диалогов', () => {
  test.skip(!fixtureMode, 'HTTP-фикстуры используются только для локального и CI-запуска')

  test('показывает Markdown, код, источники и инструменты без переполнения', async ({ page }) => {
    await installChatFixtures(page)
    await page.goto('/conversations')

    await expect(page.getByRole('heading', { name: 'Диагностика сервиса' })).toBeVisible()
    await expect(page.getByRole('heading', { name: 'Результат диагностики' })).toBeVisible()
    await expect(page.locator('pre code')).toContainText('Get-Service api')
    await expect(page.getByRole('link', { name: /Документация API/ })).toHaveAttribute(
      'href',
      'https://docs.example.test/runbook',
    )
    await expect(page.locator('a[href^="file:"]')).toHaveCount(0)

    await page.getByRole('button', { name: 'Открыть фрагмент' }).click()
    const sourceDialog = page.getByRole('dialog', { name: 'Фрагмент источника' })
    await expect(sourceDialog).toContainText('Сохранённый локальный фрагмент')
    await page.keyboard.press('Escape')

    await page.getByText('Инструменты', { exact: true }).click()
    await expect(page.getByText('knowledge_search', { exact: true })).toBeVisible()
    await expect(page.locator('.chat-message__details[open] pre')).toContainText(
      'Найдено 2 фрагмента',
    )

    const dimensions = await page.evaluate(() => ({
      viewport: document.documentElement.clientWidth,
      document: document.documentElement.scrollWidth,
      body: document.body.scrollWidth,
    }))
    expect(dimensions.document).toBeLessThanOrEqual(dimensions.viewport)
    expect(dimensions.body).toBeLessThanOrEqual(dimensions.viewport)
  })

  test('создаёт, восстанавливает после перезагрузки и удаляет диалог', async ({ page }) => {
    await installChatFixtures(page)
    await page.goto('/conversations')

    await page.locator('.chat-page__heading .ui-button').click()
    await expect(page).toHaveURL(new RegExp(`/conversations/${createdId}$`))
    await expect(page.getByRole('heading', { name: 'Новый диалог' })).toBeVisible()
    await expect(page.getByText('Начните диалог с сообщения.')).toBeVisible()

    await page.reload()
    await expect(page).toHaveURL(new RegExp(`/conversations/${createdId}$`))
    await expect(page.getByRole('heading', { name: 'Новый диалог' })).toBeVisible()

    const row = page.locator('.chat-conversations li').filter({ hasText: 'Новый диалог' })
    await row.getByRole('button', { name: 'Удалить диалог' }).click()
    const dialog = page.getByRole('dialog', { name: 'Удалить диалог?' })
    await dialog.getByRole('button', { name: 'Удалить', exact: true }).click()
    await expect(page).toHaveURL(new RegExp(`/conversations/${existingId}$`))
    await expect(page.getByRole('heading', { name: 'Диагностика сервиса' })).toBeVisible()
    await expect(
      page.locator('.chat-conversations li').filter({ hasText: 'Новый диалог' }),
    ).toHaveCount(0)
  })

  test('длинный заголовок не расширяет сетку диалога на узком экране', async ({ page }) => {
    const title = 'Проверка состояния сервиса после обновления и расследование инцидента '.repeat(2)
    await installChatFixtures(page, title)
    await page.setViewportSize({ width: 320, height: 760 })
    await page.goto(`/conversations/${existingId}`)
    await expect(page.locator('.chat-main__header h2')).toHaveText(title.trim())
    const dimensions = await page.evaluate(() => ({
      viewport: document.documentElement.clientWidth,
      document: document.documentElement.scrollWidth,
      main: document.querySelector('.chat-main')!.getBoundingClientRect().width,
    }))
    expect(dimensions.document).toBeLessThanOrEqual(dimensions.viewport)
    expect(dimensions.main).toBeLessThanOrEqual(dimensions.viewport)
  })

  test('обрабатывает поток started → result и показывает итоговый ответ', async ({ page }) => {
    await installChatFixtures(page)
    await page.goto(`/conversations/${existingId}`)

    await page.getByLabel('Сообщение').fill('Повтори диагностику')
    await page.getByRole('button', { name: 'Отправить' }).click()

    await expect(page.getByText('Повтори диагностику', { exact: true })).toBeVisible()
    await expect(page.getByRole('heading', { name: 'Новый ответ' })).toBeVisible()
    await expect(page.getByText('Ответ получен через SSE.')).toBeVisible()
    await expect(page.getByLabel('Сообщение')).toHaveValue('')
  })

  test('прекращает только ожидание и честно сообщает о возможном продолжении запроса', async ({
    page,
  }) => {
    const fixture = await installChatFixtures(page)
    fixture.holdNextStream()
    await page.goto(`/conversations/${existingId}`)

    await page.getByLabel('Сообщение').fill('Долгий запрос')
    await page.getByRole('button', { name: 'Отправить' }).click()
    const stop = page.getByRole('button', { name: 'Прекратить ожидание' })
    await expect(stop).toBeVisible()
    await stop.click()

    await expect(page.getByRole('status').filter({ hasText: 'Ожидание прекращено' })).toContainText(
      'Это не подтверждает отмену серверного запроса',
    )
    await expect(page.getByText('Запрос отменён.', { exact: true })).toHaveCount(0)
    await expect(page.getByLabel('Сообщение')).toHaveValue('Долгий запрос')
    fixture.releaseHeldStream()
  })
})
