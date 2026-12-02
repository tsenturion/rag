import { expect, test, type Page } from '@playwright/test'

const username = process.env.WEB_E2E_RESOURCE_USERNAME
const password = process.env.WEB_E2E_RESOURCE_PASSWORD
const viewer = process.env.WEB_E2E_RESOURCE_VIEWER
const sessionId = process.env.WEB_E2E_RESOURCE_SESSION
test.skip(
  !process.env.WEB_E2E_URL || !username || !password || !sessionId,
  'Нужны работающий API и временные аккаунты проверочного скрипта',
)

async function login(page: Page, name = username!) {
  await page.goto('/login')
  await expect(page.locator('input[type="password"]')).toBeVisible()
  await page.evaluate(
    ({ name, password }) => {
      for (const [selector, value] of [
        ['input[type="text"]', name],
        ['input[type="password"]', password],
      ] as const) {
        const field = document.querySelector<HTMLInputElement>(selector)!
        field.value = value
        field.dispatchEvent(new Event('input', { bubbles: true }))
      }
    },
    { name, password: password! },
  )
  await page.getByRole('button', { name: 'Войти', exact: true }).click()
  await expect(page).toHaveURL(/\/conversations(?:\/[^/]+)?$/)
}

test('live-ресурсы: память, контекст, инцидент, проект и задачи', async ({ page }, info) => {
  test.setTimeout(120_000)
  await login(page)
  await page.goto('/memory')
  await page.getByRole('button', { name: 'Новая запись', exact: true }).click()
  let dialog = page.getByRole('dialog', { name: 'Новая запись памяти' })
  const key = 'support_channel_' + info.project.name
  await dialog.getByLabel('Ключ', { exact: true }).fill(key)
  await dialog
    .getByLabel('Текст записи')
    .fill('Первичная диагностика проводится дежурным инженером через корпоративный портал.')
  await dialog.getByLabel('Без срока хранения').uncheck()
  await dialog.getByLabel('TTL, секунд').fill('86400')
  await dialog.getByRole('button', { name: 'Сохранить', exact: true }).click()
  await expect(dialog).not.toBeVisible()
  const memoryCard = page.getByRole('region', { name: 'Карточка памяти' })
  await expect(memoryCard).toContainText('Пользователь')
  await memoryCard.getByRole('button', { name: 'Изменить', exact: true }).click()
  dialog = page.getByRole('dialog', { name: 'Изменить запись памяти' })
  await dialog
    .getByLabel('Текст записи')
    .fill('Диагностика и контрольный запрос зафиксированы в портале.')
  await dialog.getByLabel('Без срока хранения').check()
  await dialog.getByRole('button', { name: 'Сохранить', exact: true }).click()
  await expect(dialog).not.toBeVisible()
  await expect(memoryCard).toContainText('Без срока')
  await page.reload()
  await page.getByRole('button', { name: `Открыть запись: ${key}`, exact: true }).click()
  await expect(memoryCard).toContainText('Диагностика и контрольный запрос')
  await page.getByRole('tab', { name: 'Контекст сессии', exact: true }).click()
  await page.getByLabel('Сессия', { exact: true }).fill(sessionId!)
  await page.getByRole('button', { name: 'Показать контекст', exact: true }).click()
  await expect(page.getByRole('region', { name: 'Краткосрочная история' })).toContainText('DNS')
  const summary = page.getByRole('region', { name: 'Резюме сессии' })
  await expect(summary).toContainText('DNS')
  await summary.getByRole('button', { name: 'Изменить резюме' }).click()
  dialog = page.getByRole('dialog', { name: 'Изменить запись памяти' })
  await dialog
    .getByLabel('Текст записи')
    .fill('Проверены DNS и /health. Требуется контроль после изменения конфигурации.')
  await dialog.getByRole('button', { name: 'Сохранить', exact: true }).click()
  await expect(dialog).not.toBeVisible()
  await expect(summary).toContainText('Требуется контроль')
  await page.screenshot({ path: info.outputPath('memory-context.png'), fullPage: true })

  await page.goto('/incidents')
  await page.getByRole('button', { name: 'Создать', exact: true }).click()
  dialog = page.getByRole('dialog', { name: 'Новый инцидент' })
  const incidentTitle = 'Недоступен портал заявок — ' + info.project.name
  await dialog.getByLabel('Название').fill(incidentTitle)
  await dialog
    .getByLabel('Описание')
    .fill('После обновления портал возвращает ошибку 503; проверяем конфигурацию и доступность.')
  await dialog.getByLabel('Приоритет').selectOption('high')
  await dialog.getByLabel('Компонент').fill('support-portal')
  await dialog.getByRole('button', { name: 'Создать', exact: true }).click()
  await expect(dialog).not.toBeVisible()
  const incidentCard = page.getByRole('complementary', { name: 'Карточка инцидента' })
  await expect(incidentCard.getByRole('heading', { name: incidentTitle })).toBeVisible()
  await incidentCard.getByLabel('Состояние', { exact: true }).selectOption('in_progress')
  await expect(incidentCard.getByLabel('Состояние', { exact: true })).toHaveValue('in_progress')
  await incidentCard.getByRole('button', { name: 'Изменить', exact: true }).click()
  dialog = page.getByRole('dialog', { name: 'Изменение инцидента' })
  await dialog.getByLabel('Компонент').fill('')
  await dialog
    .getByLabel('Описание')
    .fill('Конфигурация исправлена. Контрольный запрос выполнен успешно.')
  await dialog.getByRole('button', { name: 'Сохранить', exact: true }).click()
  await expect(dialog).not.toBeVisible()
  await page.reload()
  await expect(incidentCard).toContainText('Контрольный запрос выполнен успешно')
  await page.screenshot({ path: info.outputPath('incident-detail.png'), fullPage: true })

  await page.goto('/projects')
  await page.getByRole('button', { name: 'Создать', exact: true }).click()
  dialog = page.getByRole('dialog', { name: 'Новый проект' })
  const projectTitle = 'Восстановление портала — ' + info.project.name
  await dialog.getByLabel('Название').fill(projectTitle)
  await dialog
    .getByLabel('Цель')
    .fill(
      'Зафиксировать первичную диагностику и подтвердить доступность портала после исправления.',
    )
  await dialog.getByRole('button', { name: 'Создать', exact: true }).click()
  await expect(dialog).not.toBeVisible()
  await expect(page.getByRole('heading', { name: projectTitle })).toBeVisible()
  await page.getByRole('button', { name: 'Добавить задачу' }).click()
  dialog = page.getByRole('dialog', { name: 'Новая задача' })
  await dialog.getByLabel('Название').fill('Проверить контрольный запрос /health')
  await dialog.getByLabel('Ответственный').fill('Дежурный инженер')
  await dialog.getByRole('button', { name: 'Создать', exact: true }).click()
  await expect(dialog).not.toBeVisible()
  const taskStatus = page.getByLabel('Состояние: Проверить контрольный запрос /health', {
    exact: true,
  })
  await taskStatus.selectOption('done')
  await expect(taskStatus).toHaveValue('done')
  await page
    .getByRole('button', { name: 'Изменить: Проверить контрольный запрос /health', exact: true })
    .click()
  dialog = page.getByRole('dialog', { name: 'Изменение задачи' })
  await dialog.getByLabel('Ответственный').fill('Инженер второй линии')
  await dialog.getByRole('button', { name: 'Сохранить', exact: true }).click()
  await expect(dialog).not.toBeVisible()
  await page.reload()
  await expect(page.getByRole('heading', { name: projectTitle })).toBeVisible()
  await expect(page.getByRole('region', { name: 'Задачи проекта' })).toContainText(
    'Инженер второй линии',
  )
  const dimensions = await page.evaluate(() => ({
    viewport: document.documentElement.clientWidth,
    width: document.documentElement.scrollWidth,
  }))
  expect(dimensions.width).toBeLessThanOrEqual(dimensions.viewport)
  await page.screenshot({ path: info.outputPath('project-detail.png'), fullPage: true })
  await page.getByRole('button', { name: 'Удалить проект', exact: true }).click()
  dialog = page.getByRole('dialog', { name: 'Удалить проект', exact: true })
  await dialog.getByRole('button', { name: 'Удалить', exact: true }).click()
  await expect(dialog).not.toBeVisible()
  await expect(page.getByRole('heading', { name: projectTitle })).toHaveCount(0)
  await page.goto('/incidents')
  await page.getByRole('button', { name: `Открыть: ${incidentTitle}`, exact: true }).click()
  await incidentCard.getByRole('button', { name: 'Удалить', exact: true }).click()
  dialog = page.getByRole('dialog', { name: 'Удалить инцидент', exact: true })
  await dialog.getByRole('button', { name: 'Удалить', exact: true }).click()
  await expect(dialog).not.toBeVisible()
  await page.goto('/memory')
  await page.getByRole('button', { name: `Открыть запись: ${key}`, exact: true }).click()
  await memoryCard.getByRole('button', { name: 'Удалить', exact: true }).click()
  dialog = page.getByRole('dialog', { name: 'Удалить запись памяти?' })
  await dialog.getByRole('button', { name: 'Удалить', exact: true }).click()
  await expect(dialog).not.toBeVisible()
  await expect(
    page.getByRole('button', { name: `Открыть запись: ${key}`, exact: true }),
  ).toHaveCount(0)
})

test('live-viewer видит списки без команд изменения', async ({ page }) => {
  test.skip(!viewer, 'Нужен проверочный viewer-аккаунт')
  await login(page, viewer!)
  await page.goto('/memory')
  await expect(page.getByRole('button', { name: 'Новая запись', exact: true })).toHaveCount(0)
  await page.goto('/incidents')
  await expect(page.getByRole('button', { name: 'Создать', exact: true })).toHaveCount(0)
  await page.goto('/projects')
  await expect(page.getByRole('button', { name: 'Создать', exact: true })).toHaveCount(0)
})
