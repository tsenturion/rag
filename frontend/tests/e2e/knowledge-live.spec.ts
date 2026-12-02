import { expect, test, type Page } from '@playwright/test'
const username = process.env.WEB_E2E_KNOWLEDGE_USERNAME,
  password = process.env.WEB_E2E_KNOWLEDGE_PASSWORD
const fixtures = process.env.WEB_E2E_KNOWLEDGE_FIXTURES
const withApi = process.env.WEB_E2E_KNOWLEDGE_WITH_API === '1'
test.skip(
  !process.env.WEB_E2E_URL || !username || !password || !fixtures,
  'Нужны API, worker и временный аккаунт проверки',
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
        const input = document.querySelector<HTMLInputElement>(selector)!
        input.value = value
        input.dispatchEvent(new Event('input', { bubbles: true }))
      }
    },
    { name, password: password! },
  )
  await page.getByRole('button', { name: 'Войти', exact: true }).click()
  await expect(page).toHaveURL(/\/conversations$/)
}
async function run(page: Page, label: string, profile: string) {
  const dialog = page.getByRole('dialog', { name: `Запустить: ${label}`, exact: true })
  await expect(dialog).toBeVisible()
  await dialog.getByLabel('Профиль операции').selectOption(profile)
  await expect(dialog.getByText('Worker готов', { exact: true })).toBeVisible()
  await dialog.getByRole('button', { name: 'Запустить', exact: true }).click()
  await expect(dialog).not.toBeVisible()
  const job = page.getByRole('region', { name: 'Карточка операции' })
  await expect(job.getByRole('heading', { level: 2 })).toContainText(
    label === 'Чанкинг'
      ? 'Чанкинг'
      : label === 'Embeddings'
        ? 'embeddings'
        : label === 'Индексация'
          ? 'Индексация'
          : 'Подготовка',
  )
  await expect
    .poll(async () => job.locator(':scope > header .ui-badge').textContent(), {
      timeout: 150_000,
    })
    .toMatch(/Завершено|Ошибка|Прервано|Отменено/)
  await expect(job.locator(':scope > header')).toContainText('Завершено')
  await expect(job.getByLabel('Артефакт', { exact: true })).toBeVisible()
  return job
}
test('живой RAG: загрузка четырёх форматов, задания, артефакты и поиск', async ({ page }, info) => {
  test.setTimeout(360_000)
  await login(page)
  await page.goto('/knowledge')
  await expect(page.getByRole('region', { name: 'Профиль RAG' })).toContainText(
    'text-embedding-3-small',
  )
  await page.getByRole('button', { name: 'Загрузить', exact: true }).click()
  const upload = page.getByRole('dialog', { name: 'Загрузка источников' })
  await upload
    .getByLabel('Файлы', { exact: true })
    .setInputFiles(
      ['guide.txt', 'guide.html', 'guide.csv', 'guide.pdf'].map((file) => fixtures + '/' + file),
    )
  await upload.getByRole('button', { name: 'Загрузить файлы' }).click()
  await expect(upload.getByText('Загружен', { exact: true })).toHaveCount(4)
  await upload.getByRole('button', { name: 'Закрыть', exact: true }).first().click()
  await page.getByRole('button', { name: 'Подготовить', exact: true }).click()
  let job = await run(page, 'Подготовка', 'prepare')
  let options = await job
    .getByLabel('Артефакт', { exact: true })
    .locator('option')
    .allTextContents()
  const documents = options.find((value) => value.startsWith('documents.jsonl'))!
  await job.getByLabel('Артефакт', { exact: true }).selectOption({ label: documents })
  await expect(page.getByRole('region', { name: 'Документы и чанки' })).toBeVisible()
  await page
    .getByRole('button', { name: /^Открыть фрагмент:/ })
    .first()
    .click()
  await expect(page.getByRole('dialog', { name: 'Фрагмент и метаданные' })).toContainText('source')
  await page
    .getByRole('dialog', { name: 'Фрагмент и метаданные' })
    .getByRole('button', { name: 'Закрыть' })
    .click()
  await job.getByRole('button', { name: 'Чанкинг', exact: true }).click()
  job = await run(page, 'Чанкинг', 'chunk-openai')
  await page.reload()
  await expect(
    page.getByRole('region', { name: 'Карточка операции' }).locator(':scope > header'),
  ).toContainText('Завершено')
  job = page.getByRole('region', { name: 'Карточка операции' })
  options = await job.getByLabel('Артефакт', { exact: true }).locator('option').allTextContents()
  await job
    .getByLabel('Артефакт', { exact: true })
    .selectOption({ label: options.find((value) => value.startsWith('chunks.jsonl'))! })
  await expect(page.getByRole('region', { name: 'Документы и чанки' })).toBeVisible()
  await page.screenshot({ path: info.outputPath('knowledge-chunks.png'), fullPage: true })
  if (withApi) {
    await job.getByRole('button', { name: 'Embeddings', exact: true }).click()
    job = await run(page, 'Embeddings', 'embed-openai')
    await job.getByRole('button', { name: 'Индексация', exact: true }).click()
    job = await run(page, 'Индексация', 'index-openai')
    await page.getByRole('button', { name: 'Обновить базу знаний' }).click()
    await expect(page.getByRole('region', { name: 'Профиль RAG' })).toContainText('Совместима')
    await page.getByRole('button', { name: 'Поиск', exact: true }).click()
    await page
      .getByLabel('Поисковый запрос')
      .fill('Как инженер проверяет доступность портала и фиксирует инцидент?')
    await page.getByLabel('Результатов', { exact: true }).fill('20')
    await page.getByRole('button', { name: 'Найти', exact: true }).click()
    await expect(
      page.getByRole('button', { name: 'Открыть источник', exact: true }).first(),
    ).toBeVisible({ timeout: 30_000 })
    await page.screenshot({ path: info.outputPath('knowledge-search.png'), fullPage: true })
    await page.getByRole('button', { name: 'Открыть источник', exact: true }).first().click()
    await expect(page.getByRole('complementary', { name: 'Карточка источника' })).toContainText(
      'guide.',
    )
  } else {
    await page.getByRole('button', { name: 'Источники', exact: true }).click()
    await page
      .getByRole('button', { name: 'Открыть источник: guide.html', exact: true })
      .first()
      .click()
  }
  const card = page.getByRole('complementary', { name: 'Карточка источника' })
  await expect(card.getByRole('button', { name: 'Скачать источник' })).toBeVisible()
  await page.screenshot({ path: info.outputPath('knowledge-source.png'), fullPage: true })
  expect(
    await page.evaluate(
      () => document.documentElement.scrollWidth <= document.documentElement.clientWidth,
    ),
  ).toBe(true)
})
test('viewer не получает команды загрузки и выполнения', async ({ page }) => {
  const viewer = process.env.WEB_E2E_KNOWLEDGE_VIEWER
  test.skip(!viewer, 'Нужен viewer аккаунт')
  await login(page, viewer!)
  await page.goto('/knowledge')
  await expect(page.getByRole('heading', { name: 'База знаний', exact: true })).toBeVisible()
  await expect(page.getByRole('button', { name: 'Загрузить', exact: true })).toHaveCount(0)
  await expect(page.getByRole('button', { name: 'Подготовить', exact: true })).toHaveCount(0)
})
