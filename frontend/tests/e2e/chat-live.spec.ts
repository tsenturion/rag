import { expect, test, type Page, type TestInfo } from '@playwright/test'

const liveUrl = process.env.WEB_E2E_URL
const username = process.env.WEB_E2E_CHAT_USERNAME
const password = process.env.WEB_E2E_CHAT_PASSWORD
const prompt =
  'Вызови calculator для 17 * 23. Затем найди в базе знаний инструкцию по обработке заявки на сброс пароля и кратко перечисли её шаги со ссылкой на источник.'

function sseResult(body: string): Record<string, unknown> {
  const block = body.split(/\r?\n\r?\n/).find((part) => /^event: result$/m.test(part))
  const data = block
    ?.split(/\r?\n/)
    .find((line) => line.startsWith('data: '))
    ?.slice(6)
  if (!data) throw new Error('SSE-поток не содержит событие result.')
  return JSON.parse(data) as Record<string, unknown>
}

async function loginWithoutSecretInStep(page: Page) {
  await page.goto('/login')
  await expect(page.locator('input[type="password"]')).toBeVisible()
  await page.evaluate(
    (credentials) => {
      const values = [
        ['input[type="text"]', credentials.username],
        ['input[type="password"]', credentials.password],
      ] as const
      for (const [selector, value] of values) {
        const field = document.querySelector<HTMLInputElement>(selector)
        if (!field) throw new Error('Форма входа недоступна.')
        field.value = value
        field.dispatchEvent(new Event('input', { bubbles: true }))
      }
    },
    { username: username || '', password: password || '' },
  )
  await page.getByRole('button', { name: 'Войти' }).click()
  await expect(page).toHaveURL(/\/conversations(?:\/.*)?$/)
}

async function saveScreenshot(page: Page, testInfo: TestInfo, name: string) {
  await page.screenshot({ path: testInfo.outputPath(`${name}.png`), fullPage: true })
}

test('live-чат сохраняет результат, идемпотентно повторяет запрос и удаляет архив', async ({
  page,
}, testInfo) => {
  test.setTimeout(240_000)
  test.skip(testInfo.project.name !== 'desktop', 'Платный live-вызов выполняется только в desktop')
  test.skip(
    !liveUrl || !username || !password,
    'Нужны WEB_E2E_URL, WEB_E2E_CHAT_USERNAME и WEB_E2E_CHAT_PASSWORD',
  )

  await loginWithoutSecretInStep(page)
  await page.getByRole('button', { name: 'Новый диалог' }).click()
  await expect(page).toHaveURL(/\/conversations\/[^/]+$/)
  const conversationId = page.url().split('/').at(-1)
  expect(conversationId).toBeTruthy()

  const streamRequestPromise = page.waitForRequest(
    (request) =>
      request.method() === 'POST' && new URL(request.url()).pathname === '/v1/chat/stream',
    { timeout: 10_000 },
  )
  const streamResponsePromise = page.waitForResponse(
    (response) =>
      response.request().method() === 'POST' &&
      new URL(response.url()).pathname === '/v1/chat/stream',
    { timeout: 180_000 },
  )
  await page.getByLabel('Сообщение').fill(prompt)
  await page.getByRole('button', { name: 'Отправить' }).click()

  const streamRequest = await streamRequestPromise
  // Chromium не всегда предоставляет postData для fetch(Request) с потоковым body.
  // Идентификатор принятого запроса проверяем по настоящему SQL-архиву, не по CDP.
  expect(streamRequest.method()).toBe('POST')
  const streamResponse = await streamResponsePromise
  expect(streamResponse.ok()).toBe(true)
  const assistantMessage = page.locator('.chat-message--assistant').last()
  await expect(assistantMessage, 'Ожидается полный ответ агента').toContainText('391', {
    timeout: 180_000,
  })
  // После result клиент закрывает SSE reader. CDP не гарантирует доступ к body
  // такого потока; проверяем тот же публичный контракт из сохранённой истории.
  const archived = await page.evaluate(async (id) => {
    const detail = (await fetch(`/v1/conversations/${id}`).then((response) => response.json())) as {
      messages: { id: string; role: string; content: string; response?: Record<string, unknown> }[]
    }
    return {
      submission: detail.messages.find((message) => message.role === 'user'),
      result: detail.messages.find((message) => message.role === 'assistant')?.response,
    }
  }, conversationId)
  const { submission, result: originalResult } = archived
  expect(submission?.content).toBe(prompt)
  expect(submission?.id).toBeTruthy()
  expect(originalResult).toBeTruthy()
  const originalAnswer = String(originalResult?.answer || '')
  expect(originalAnswer).toContain('391')
  const sources = assistantMessage.getByRole('region', { name: 'Источники' })
  await expect(sources.locator('a, button')).not.toHaveCount(0)
  await assistantMessage.getByText('Инструменты', { exact: true }).click()
  await expect(assistantMessage.locator('.chat-message__details[open]')).toContainText(
    /calculator/i,
  )
  await saveScreenshot(page, testInfo, 'chat-live-result')

  await page.reload()
  await expect(page.locator('.chat-message--assistant').last()).toContainText('391')
  await expect(page.getByText(prompt, { exact: true })).toHaveCount(1)

  const replay = await page.evaluate(
    async ({ conversationId, messageId, message }) => {
      const sessionResponse = await fetch('/v1/auth/session')
      const session = (await sessionResponse.json()) as { csrf_token: string }
      const principalResponse = await fetch('/v1/auth/me')
      const principal = (await principalResponse.json()) as { subject: string }
      const before = (await fetch(`/v1/conversations/${conversationId}`).then((response) =>
        response.json(),
      )) as { messages: { role: string }[] }
      const response = await fetch('/v1/chat/stream', {
        method: 'POST',
        headers: {
          'Content-Type': 'application/json',
          'X-CSRF-Token': session.csrf_token,
        },
        body: JSON.stringify({
          user_id: principal.subject,
          session_id: conversationId,
          message_id: messageId,
          message,
        }),
      })
      const body = await response.text()
      const afterResponse = await fetch(`/v1/conversations/${conversationId}`)
      const after = (await afterResponse.json()) as { messages: { role: string }[] }
      return {
        status: response.status,
        body,
        archiveStatus: afterResponse.status,
        usersBefore: before.messages.filter((item) => item.role === 'user').length,
        usersAfter: after.messages.filter((item) => item.role === 'user').length,
      }
    },
    { conversationId: conversationId!, messageId: submission!.id, message: prompt },
  )
  expect(replay.status).toBe(200)
  expect(replay.archiveStatus).toBe(200)
  expect(String(sseResult(replay.body).answer || '')).toBe(originalAnswer)
  expect(replay.usersAfter).toBe(replay.usersBefore)

  await page.setViewportSize({ width: 390, height: 844 })
  const widths = await page.evaluate(() => ({
    viewport: document.documentElement.clientWidth,
    document: document.documentElement.scrollWidth,
    body: document.body.scrollWidth,
  }))
  expect(widths.document).toBeLessThanOrEqual(widths.viewport)
  expect(widths.body).toBeLessThanOrEqual(widths.viewport)
  await saveScreenshot(page, testInfo, 'chat-live-390')

  const activeRow = page.locator('.chat-conversation[aria-current="page"]').locator('..')
  await activeRow.getByRole('button', { name: 'Удалить диалог' }).click()
  const dialog = page.getByRole('dialog', { name: 'Удалить диалог?' })
  await dialog.getByRole('button', { name: 'Удалить', exact: true }).click()
  await expect(dialog).not.toBeVisible()

  const deletedStatus = await page.evaluate(
    async (id) => fetch(`/v1/conversations/${id}`).then((response) => response.status),
    conversationId,
  )
  expect(deletedStatus).toBe(404)
})
