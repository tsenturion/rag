import { expect, test, type Page, type TestInfo } from '@playwright/test'

const liveUrl = process.env.WEB_E2E_URL
const fixtureUsername = 'engineer'
const fixturePassword = 'correct-password'
const allPermissions = [
  'session:read',
  'session:delete',
  'knowledge:read',
  'incident:read',
  'memory:read',
  'run:read',
  'orchestration:read',
  'operation:read',
  'review:read',
  'chat:write',
  'admin:write',
]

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
    max_history_messages: 50,
    rate_limit_enabled: false,
  },
  openapi_url: '/openapi.json',
  docs_url: '/docs',
}

async function installHttpFixtures(page: Page) {
  let authenticated = false

  await page.route('**/v1/**', async (route) => {
    const request = route.request()
    const path = new URL(request.url()).pathname
    const json = (body: unknown, status = 200) =>
      route.fulfill({ status, contentType: 'application/json', body: JSON.stringify(body) })

    if (path === '/v1/app/config') return json(appConfig)
    if (path === '/v1/auth/session') {
      if (!authenticated) return json({ detail: 'unauthorized' }, 401)
      return json({
        user: {
          username: fixtureUsername,
          display_name: 'Тестовый инженер',
          roles: ['engineer'],
          active: true,
        },
        csrf_token: 'fixture-csrf-token',
        expires_at: 4_102_444_800,
      })
    }
    if (path === '/v1/auth/login' && request.method() === 'POST') {
      const credentials = request.postDataJSON() as { username?: string; password?: string }
      if (credentials.username !== fixtureUsername || credentials.password !== fixturePassword) {
        return json({ detail: 'unauthorized' }, 401)
      }
      authenticated = true
      return json({
        user: {
          username: fixtureUsername,
          display_name: 'Тестовый инженер',
          roles: ['engineer'],
          active: true,
        },
        csrf_token: 'fixture-csrf-token',
        expires_at: 4_102_444_800,
      })
    }
    if (path === '/v1/auth/me' && authenticated) {
      return json({
        subject: fixtureUsername,
        roles: ['engineer'],
        permissions: allPermissions,
        auth_method: 'session',
      })
    }
    if (path === '/v1/auth/logout' && request.method() === 'POST') {
      authenticated = false
      return route.fulfill({ status: 204, body: '' })
    }
    if (path === '/v1/conversations' && request.method() === 'GET') {
      return json({
        items: [
          {
            id: '11111111-1111-4111-8111-111111111111',
            user_id: fixtureUsername,
            title: 'Диагностика обращения',
            created_at: '2026-10-08T12:00:00Z',
            updated_at: '2026-10-08T12:00:00Z',
            message_count: 0,
            preview: '',
          },
        ],
        next_cursor: null,
      })
    }
    if (path === '/v1/conversations/11111111-1111-4111-8111-111111111111')
      return json({
        conversation: {
          id: '11111111-1111-4111-8111-111111111111',
          user_id: fixtureUsername,
          title: 'Диагностика обращения',
          created_at: '2026-10-08T12:00:00Z',
          updated_at: '2026-10-08T12:00:00Z',
          message_count: 0,
          preview: '',
        },
        messages: [],
        next_cursor: null,
        active_turn: null,
      })
    if (path === '/v1/admin/users' && authenticated) return json([])
    if (path === '/v1/operations/profiles' && authenticated) return json([])
    if (path === '/v1/knowledge/status' && authenticated)
      return json({
        enabled: true,
        ready: true,
        compatible: true,
        embedding: null,
        collection: null,
      })
    if (path === '/v1/telemetry/browser' && request.method() === 'POST' && authenticated)
      return route.fulfill({ status: 204 })
    if (path === '/v1/auth/sessions' && authenticated) {
      return json([
        {
          id: 'own-session',
          created_at: 1_700_000_000,
          last_seen_at: 1_700_000_000,
          expires_at: 4_102_444_800,
          current: true,
          auth_method: 'local',
        },
      ])
    }
    if (authenticated && request.method() === 'GET') return json({ items: [] })
    return json({ detail: 'unauthorized' }, 401)
  })
}

async function login(page: Page, username = fixtureUsername, password = fixturePassword) {
  await page.goto('/login')
  await page.getByLabel('Имя пользователя').fill(username)
  await page.getByLabel('Пароль', { exact: true }).fill(password)
  await page.getByRole('button', { name: 'Войти' }).click()
  await expect(page).toHaveURL(/\/conversations(?:\/[^/]+)?$/)
}

async function saveScreenshot(page: Page, testInfo: TestInfo, name: string) {
  await page.evaluate(() => window.scrollTo(0, 0))
  await page.screenshot({ path: testInfo.outputPath(`${name}.png`), fullPage: true })
}

test.describe('каркас приложения с HTTP-фикстурами', () => {
  test.skip(Boolean(liveUrl), 'HTTP-фикстуры используются только для локального и CI-запуска')

  test.beforeEach(async ({ page }) => installHttpFixtures(page))

  test('инженер подтверждает фоновую задачу после выбора профиля', async ({ page }) => {
    const operationId = 'c4a0de62-d1e3-48d0-aaf0-f552d3a9c727'
    const profile = 'multi-agent-openai'
    const message = 'Проверь регламент регистрации инцидента'
    let requestBody: { profile: string; message: string; idempotency_key: string } | undefined
    let submissions = 0
    const record = () => ({
      id: operationId,
      user_id: fixtureUsername,
      profile,
      request: requestBody,
      status: 'queued',
      created_at: 1740000000,
      updated_at: 1740000000,
    })
    await page.route('**/v1/operations/profiles', (route) =>
      route.fulfill({
        json: [
          {
            id: profile,
            title: 'Мультиагент OpenAI',
            kind: 'multi-agent',
            worker_ready: true,
            parameters: [],
          },
        ],
      }),
    )
    await page.route(`**/v1/operations/${operationId}`, (route) =>
      route.fulfill({ json: record() }),
    )
    await page.route('**/v1/agent-operations', async (route) => {
      submissions++
      expect(route.request().method()).toBe('POST')
      expect(route.request().headers()['x-csrf-token']).toBe('fixture-csrf-token')
      requestBody = route.request().postDataJSON()
      expect(requestBody).toEqual({
        profile,
        message,
        idempotency_key: expect.stringMatching(/^[\da-f-]{36}$/i),
      })
      await route.fulfill({ status: 202, json: record() })
    })

    await login(page)
    await page.goto('/runs')
    await page.getByRole('button', { name: 'Новая задача' }).click()
    const form = page.getByRole('dialog', { name: 'Новая задача' })
    const submit = form.getByRole('button', { name: 'Запустить' })
    await form.getByLabel('Задача', { exact: true }).fill(message)
    await expect(submit).toBeDisabled()
    await form.getByLabel('Профиль запуска').selectOption(profile)
    expect(submissions).toBe(0)
    await submit.click()
    await expect(page).toHaveURL(new RegExp(`/runs\\?operation=${operationId}$`))
    await expect(form).toBeHidden()
    const job = page.getByRole('region', { name: 'Задание агента' })
    await expect(job).toContainText('В очереди')
    await page.reload()
    await expect(job).toContainText(message)
    expect(submissions).toBe(1)
  })

  test('вход, навигация, запрет маршрута, 404 и выход', async ({ page }, testInfo) => {
    await page.goto('/knowledge')
    await expect(page).toHaveURL(/\/login\?next=\/knowledge$/)

    await login(page)
    await expect(page.getByRole('heading', { name: 'Диалоги' })).toBeVisible()
    await expect(page.locator('.chat-main__header h2')).toHaveText('Диагностика обращения')

    await page.getByRole('link', { name: 'База знаний' }).click()
    await expect(page).toHaveURL(/\/knowledge$/)
    await expect(page.getByRole('heading', { name: 'База знаний' })).toBeVisible()
    await expect(page.getByRole('region', { name: 'Профиль RAG' })).toContainText('Совместима')

    await page.goto('/missing-page')
    await expect(page.getByRole('heading', { name: 'Страница не найдена' })).toBeVisible()

    await page.goto('/users')
    await expect(page.getByRole('heading', { name: 'Пользователи' })).toBeVisible()
    await page.getByRole('button', { name: 'Выйти' }).click()
    await expect(page).toHaveURL(/\/login$/)
    await expect(page.getByRole('button', { name: 'Войти' })).toBeVisible()
    await saveScreenshot(page, testInfo, 'logout')
  })

  test('скрывает запрещённый пункт и отклоняет прямой переход', async ({ page }) => {
    await page.route('**/v1/auth/me', (route) =>
      route.fulfill({
        contentType: 'application/json',
        body: JSON.stringify({
          subject: fixtureUsername,
          roles: ['engineer'],
          permissions: ['session:read'],
          auth_method: 'session',
        }),
      }),
    )
    await login(page)
    await expect(page.getByRole('link', { name: 'Пользователи' })).toHaveCount(0)

    await page.goto('/users')
    await expect(page).toHaveURL(/\/unavailable\?reason=forbidden$/)
    await expect(page.getByRole('heading', { name: 'Нет доступа' })).toBeVisible()
  })

  test('показывает предупреждение при сетевой ошибке logout', async ({ page }) => {
    await login(page)
    await page.unroute('**/v1/**')
    await page.route('**/v1/auth/logout', (route) => route.abort('failed'))

    await page.getByRole('button', { name: 'Выйти' }).click()

    await expect(page).toHaveURL(/\/login$/)
    await expect(page.getByRole('alert')).toHaveText(
      'Не удалось подтвердить выход на сервере. Локальные данные удалены.',
    )
    await expect(page.getByRole('button', { name: 'Войти' })).toBeVisible()
  })

  test('не создаёт горизонтальное переполнение', async ({ page }, testInfo) => {
    await login(page)
    const dimensions = await page.evaluate(() => ({
      viewport: document.documentElement.clientWidth,
      document: document.documentElement.scrollWidth,
      body: document.body.scrollWidth,
    }))
    expect(dimensions.document).toBeLessThanOrEqual(dimensions.viewport)
    expect(dimensions.body).toBeLessThanOrEqual(dimensions.viewport)
    await saveScreenshot(page, testInfo, 'shell')
  })

  test('управляет аккаунтами и сессиями через защищённые запросы', async ({ page }, testInfo) => {
    const users: {
      username: string
      display_name: string
      roles: string[]
      active: boolean
      auth_source: string
    }[] = []
    await page.route('**/v1/admin/users**', async (route) => {
      const request = route.request()
      const path = new URL(request.url()).pathname
      if (request.method() === 'GET') return route.fulfill({ json: users })
      expect(request.headers()['x-csrf-token']).toBe('fixture-csrf-token')
      const body = request.postDataJSON()
      if (request.method() === 'POST') {
        const user = {
          username: body.username,
          display_name: body.display_name,
          roles: body.roles,
          active: true,
          auth_source: 'local',
        }
        users.push(user)
        return route.fulfill({ status: 201, json: user })
      }
      const user = users.find((item) => item.username === path.split('/').at(-1))!
      Object.assign(user, body)
      return route.fulfill({ json: user })
    })
    await login(page)
    await page.getByRole('link', { name: 'Пользователи', exact: true }).click()
    await page.getByRole('button', { name: 'Создать', exact: true }).click()
    const create = page.getByRole('dialog')
    await create.getByLabel('Логин', { exact: true }).fill('new.engineer')
    await create.getByLabel('Отображаемое имя', { exact: true }).fill('Новый инженер')
    await create.getByLabel('Пароль', { exact: true }).fill('new-password-1234')
    await create.getByRole('button', { name: 'Создать', exact: true }).click()
    await expect(create).not.toBeVisible()
    await expect(page.getByText('Новый инженер', { exact: true })).toBeVisible()
    await page.getByRole('button', { name: 'Изменить: new.engineer', exact: true }).click()
    const edit = page.getByRole('dialog')
    await edit.getByLabel('operator', { exact: true }).check()
    await edit.getByLabel('Учётная запись активна').uncheck()
    await edit.getByRole('button', { name: 'Сохранить', exact: true }).click()
    await expect(edit).not.toBeVisible()
    await expect(page.getByText('Заблокирован', { exact: true })).toBeVisible()
    await saveScreenshot(page, testInfo, 'user-management')
    await page.getByRole('link', { name: 'Учётная запись', exact: true }).click()
    await expect(page.getByRole('heading', { name: 'Активные сессии' })).toBeVisible()
    await page.route('**/v1/auth/logout-all', async (route) => {
      expect(route.request().headers()['x-csrf-token']).toBe('fixture-csrf-token')
      return route.fulfill({ status: 204, body: '' })
    })
    await page.getByRole('button', { name: 'Выйти со всех устройств', exact: true }).click()
    const logoutDialog = page.getByRole('dialog')
    await logoutDialog.getByRole('button', { name: 'Выйти со всех устройств', exact: true }).click()
    await expect(page).toHaveURL(/\/login$/)
  })

  test('корпоративный вход доступен без локальной формы и без JWT в браузере', async ({ page }) => {
    await page.route('**/v1/app/config', (route) =>
      route.fulfill({
        json: {
          ...appConfig,
          authentication: {
            ...appConfig.authentication,
            local_login_enabled: false,
            oidc_login_enabled: true,
            oidc_label: 'Корпоративный вход',
          },
        },
      }),
    )
    await page.goto('/login?next=/account&auth_error=failed')
    await expect(page.getByLabel('Имя пользователя')).toHaveCount(0)
    const link = page.getByRole('link', { name: 'Корпоративный вход', exact: true })
    await expect(link).toHaveAttribute('href', '/v1/auth/oidc/start?next=%2Faccount')
    await expect(page.getByRole('alert')).toHaveText(
      'Не удалось подтвердить вход. Повторите попытку.',
    )
    expect(
      await page.evaluate(() =>
        Object.keys(localStorage).filter((key) => /token|jwt|session/i.test(key)),
      ),
    ).toEqual([])
  })
})

test.describe('live smoke', () => {
  test.skip(!liveUrl, 'Для live-проверки задайте WEB_E2E_URL, WEB_E2E_USERNAME и WEB_E2E_PASSWORD')

  test('входит, переходит по меню и выходит', async ({ page }) => {
    const username = process.env.WEB_E2E_USERNAME
    const password = process.env.WEB_E2E_PASSWORD
    test.skip(!username || !password, 'Для live-проверки нужны WEB_E2E_USERNAME и WEB_E2E_PASSWORD')

    await login(page, username, password)
    const firstNavigationLink = page.getByRole('navigation').getByRole('link').first()
    await expect(firstNavigationLink).toBeVisible()
    await firstNavigationLink.click()
    await expect(page.locator('#main-content h1')).toBeVisible()
    await page.getByRole('button', { name: 'Выйти' }).click()
    await expect(page).toHaveURL(/\/login$/)
  })
})

test.describe('live access', () => {
  test.skip(!liveUrl, 'Проверка работает с поднятым API и временным аккаунтом скрипта')
  test('просматривает собственные сессии и выполняет подтверждённый выход', async ({
    page,
  }, testInfo) => {
    const username = process.env.WEB_E2E_USERNAME
    const password = process.env.WEB_E2E_PASSWORD
    test.skip(!username || !password, 'Нужны credentials проверочного аккаунта')
    await login(page, username, password)
    await page.getByRole('link', { name: 'Учётная запись', exact: true }).click()
    await expect(page.getByRole('heading', { name: 'Активные сессии' })).toBeVisible()
    await expect(page.getByText('Текущая', { exact: true })).toBeVisible()
    await saveScreenshot(page, testInfo, 'account-live')
    await page.getByRole('button', { name: 'Выйти со всех устройств', exact: true }).click()
    await page
      .getByRole('dialog')
      .getByRole('button', { name: 'Выйти со всех устройств', exact: true })
      .click()
    await expect(page).toHaveURL(/\/login$/)
  })
  test('выход очищает вторую открытую вкладку без повторного logout-запроса', async ({
    page,
    context,
  }) => {
    const username = process.env.WEB_E2E_USERNAME
    const password = process.env.WEB_E2E_PASSWORD
    test.skip(!username || !password, 'Нужны credentials проверочного аккаунта')
    await login(page, username, password)
    await page.goto('/account')
    const other = await context.newPage()
    try {
      await other.goto('/account')
      await expect(other.getByRole('heading', { name: 'Активные сессии' })).toBeVisible()
      await page.getByRole('button', { name: 'Выйти', exact: true }).click()
      await expect(page).toHaveURL(/\/login$/)
      await expect(other).toHaveURL(/\/login\?next=/)
      await expect(
        other.getByText('Сессия изменилась в другой вкладке. Войдите снова.'),
      ).toBeVisible()
      await expect(other.getByRole('heading', { name: 'Активные сессии' })).toHaveCount(0)
    } finally {
      await other.close()
    }
  })
})

test.describe('live OIDC', () => {
  test.skip(!liveUrl, 'Проверка работает с поднятыми API, frontend и Keycloak')

  test('входит через Keycloak и полностью завершает OIDC-сессию', async ({ page }, testInfo) => {
    const username = process.env.WEB_E2E_OIDC_USERNAME
    const password = process.env.WEB_E2E_OIDC_PASSWORD
    const oidcOrigin = process.env.WEB_E2E_OIDC_ORIGIN || 'http://127.0.0.1:8090'
    test.skip(!username || !password, 'Нужны credentials демонстрационного аккаунта Keycloak')
    if (!username || !password) return

    await page.goto('/login?next=/account')
    const oidcButton = page.locator('a[href*="/v1/auth/oidc/start"]')
    await expect(oidcButton).toBeVisible()
    await oidcButton.click()
    await expect
      .poll(() => new URL(page.url()).origin, { message: 'Ожидается переход в Keycloak' })
      .toBe(oidcOrigin)

    const usernameField = page.locator('#username')
    const passwordField = page.locator('#password')
    try {
      await expect(usernameField).toBeVisible()
      await expect(passwordField).toBeVisible()
      // fill(secret) включает значение в название шага HTML-отчёта Playwright.
      // Evaluate не публикует аргументы; отправка настоящей формы остаётся браузерной.
      await page.evaluate(
        (credentials) => {
          const fields = [
            ['#username', credentials.username],
            ['#password', credentials.password],
          ] as const
          for (const [selector, value] of fields) {
            const field = document.querySelector<HTMLInputElement>(selector)
            if (!field) throw new Error('Форма корпоративного входа недоступна.')
            field.value = value
            field.dispatchEvent(new Event('input', { bubbles: true }))
          }
        },
        { username, password },
      )
      await page.locator('#kc-login').click()
    } finally {
      if (new URL(page.url()).origin === oidcOrigin) {
        await Promise.all([
          usernameField.fill('', { timeout: 1_000 }).catch(() => undefined),
          passwordField.fill('', { timeout: 1_000 }).catch(() => undefined),
        ])
      }
    }

    await expect
      .poll(() => new URL(page.url()).pathname, { message: 'Ожидается возврат в приложение' })
      .toBe('/account')
    await expect(page.getByRole('heading', { name: 'Активные сессии' })).toBeVisible()

    const session = await page.evaluate(async () => {
      const response = await fetch('/v1/auth/session')
      return { status: response.status, body: await response.json() }
    })
    expect(session.status).toBe(200)
    const sessionBody = session.body as {
      user: { auth_source: string; roles: string[] }
    }
    expect(sessionBody.user.auth_source).toBe('oidc')
    expect(sessionBody.user.roles).toContain('engineer')

    const principal = await page.evaluate(async () => {
      const response = await fetch('/v1/auth/me')
      return { status: response.status, body: await response.json() }
    })
    expect(principal.status).toBe(200)
    expect((principal.body as { permissions: string[] }).permissions).toContain('chat:write')
    expect(
      await page.evaluate(async () => fetch('/v1/admin/users').then((response) => response.status)),
    ).toBe(403)
    expect(
      await page.evaluate(async () =>
        fetch('/v1/auth/logout', {
          method: 'POST',
          headers: { 'X-CSRF-Token': 'incorrect' },
        }).then((response) => response.status),
      ),
    ).toBe(403)
    await expect(
      page.getByText('Паролем управляет ваш провайдер корпоративного входа.'),
    ).toBeVisible()

    const browserStorage = await page.evaluate(() => ({
      unexpectedLocalEntries: Object.keys(localStorage).filter((key) => key !== 'support-theme')
        .length,
      sessionEntries: sessionStorage.length,
    }))
    expect(browserStorage).toEqual({ unexpectedLocalEntries: 0, sessionEntries: 0 })
    await saveScreenshot(page, testInfo, 'oidc-account')

    await page.getByRole('button', { name: 'Выйти', exact: true }).click()
    await expect(page).toHaveURL(/\/login$/)
    const statusAfterLogout = await page.evaluate(async () =>
      fetch('/v1/auth/session').then((response) => response.status),
    )
    expect(statusAfterLogout).toBe(401)
  })
})
