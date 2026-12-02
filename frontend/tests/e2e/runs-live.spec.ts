import { expect, test, type Page } from '@playwright/test'
const username = process.env.WEB_E2E_RUNS_USERNAME,
  password = process.env.WEB_E2E_RUNS_PASSWORD
const operationId = process.env.WEB_E2E_RUNS_OPERATION,
  comparisonId = process.env.WEB_E2E_RUNS_COMPARISON
test.skip(
  !process.env.WEB_E2E_URL || !username || !password || !operationId || !comparisonId,
  'Нужны API, реальные результаты и временный аккаунт',
)
async function login(page: Page, name: string) {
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
test('сохранённый запуск: план, модели, критик, граф, временная шкала и сравнение', async ({
  page,
}, info) => {
  await login(page, username!)
  await page.goto('/runs?operation=' + operationId)
  await expect(page.getByRole('region', { name: 'Результат запуска', exact: true })).toBeVisible()
  await page.getByRole('tab', { name: 'План и подзадачи' }).click()
  await page
    .getByRole('button', { name: /^Открыть подзадачу:/ })
    .first()
    .click()
  await expect(page.getByRole('dialog')).toContainText('Роль')
  await page.getByRole('dialog').getByRole('button', { name: 'Закрыть', exact: true }).click()
  await page.getByRole('tab', { name: 'Модели', exact: true }).click()
  await expect(page.getByRole('region', { name: 'Фактические LLM-вызовы' })).toContainText(
    process.env.WEB_E2E_RUNS_PROVIDER!,
  )
  await page.getByRole('tab', { name: 'Критик', exact: true }).click()
  await expect(page.getByRole('tabpanel')).not.toBeEmpty()
  await page.getByRole('tab', { name: 'Граф', exact: true }).click()
  await expect(page.locator('.vue-flow__node').first()).toBeVisible()
  await expect
    .poll(() =>
      page
        .locator('.vue-flow__edge-path')
        .first()
        .evaluate((path) => (path as SVGPathElement).getTotalLength()),
    )
    .toBeGreaterThan(0)
  await page.getByRole('button', { name: 'Показать весь граф' }).click()
  await page.screenshot({ path: info.outputPath('runs-graph.png'), fullPage: true })
  await page.getByRole('tab', { name: 'Временная шкала', exact: true }).click()
  await expect(page.getByRole('region', { name: 'Хронология выполнения' })).toContainText(
    'Получено',
  )
  await page.screenshot({ path: info.outputPath('runs-timeline.png'), fullPage: true })
  await page.reload()
  await expect(page.getByRole('region', { name: 'Результат запуска', exact: true })).toBeVisible()
  await page.goto('/runs?operation=' + comparisonId)
  const compare = page.getByRole('region', {
    name: 'Сравнение single-agent и multi-agent',
    exact: true,
  })
  await expect(compare).toBeVisible()
  await expect(compare.getByRole('region', { name: 'Single-agent', exact: true })).toContainText(
    'Оценка стоимости',
  )
  await expect(compare.getByRole('region', { name: 'Multi-agent', exact: true })).toContainText(
    'Токены',
  )
  await page.screenshot({ path: info.outputPath('runs-comparison.png'), fullPage: true })
  expect(
    await page.evaluate(
      () => document.documentElement.scrollWidth <= document.documentElement.clientWidth,
    ),
  ).toBe(true)
})
test('viewer читает свой архив, но не видит платные команды', async ({ page }) => {
  const viewer = process.env.WEB_E2E_RUNS_VIEWER
  test.skip(!viewer, 'Нужен viewer аккаунт')
  await login(page, viewer!)
  await page.goto('/runs')
  await expect(page.getByRole('heading', { name: 'Запуски агентов', exact: true })).toBeVisible()
  await expect(page.getByRole('button', { name: 'Новая задача', exact: true })).toHaveCount(0)
  await expect(page.getByRole('button', { name: 'Сравнить режимы', exact: true })).toHaveCount(0)
})
