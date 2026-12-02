import { beforeEach, describe, expect, it, vi } from 'vitest'
import { api } from '../src/shared/api/client'
import {
  USER_PAGE_SIZE,
  createUser,
  listUsers,
  updateUser,
  type UserAccount,
} from '../src/features/users/api'
import { canResetPassword, selfUpdateError } from '../src/features/users/rules'

const localAdmin: UserAccount = {
  username: 'admin',
  display_name: 'Администратор',
  roles: ['admin'],
  active: true,
  auth_source: 'local',
}

describe('API управления пользователями', () => {
  beforeEach(() => vi.restoreAllMocks())

  it('передаёт серверный курсор и размер страницы', async () => {
    const get = vi.spyOn(api, 'GET').mockResolvedValue({
      data: [localAdmin],
      response: new Response(null, { status: 200 }),
    })

    await expect(listUsers('alex')).resolves.toEqual([localAdmin])
    expect(get).toHaveBeenCalledWith('/v1/admin/users', {
      params: { query: { after: 'alex', limit: USER_PAGE_SIZE } },
    })
  })

  it('отправляет создание и изменение через OpenAPI-клиент', async () => {
    const post = vi.spyOn(api, 'POST').mockResolvedValue({
      data: localAdmin,
      response: new Response(null, { status: 201 }),
    })
    const patch = vi.spyOn(api, 'PATCH').mockResolvedValue({
      data: localAdmin,
      response: new Response(null, { status: 200 }),
    })

    await createUser({
      username: 'admin',
      display_name: 'Администратор',
      password: 'very-long-password',
      roles: ['admin'],
    })
    await updateUser('admin', { display_name: 'Новый администратор', active: true })

    expect(post).toHaveBeenCalledWith('/v1/admin/users', {
      body: {
        username: 'admin',
        display_name: 'Администратор',
        password: 'very-long-password',
        roles: ['admin'],
      },
    })
    expect(patch).toHaveBeenCalledWith('/v1/admin/users/{username}', {
      params: { path: { username: 'admin' } },
      body: { display_name: 'Новый администратор', active: true },
    })
  })
})

describe('ограничения управления пользователями', () => {
  it('запрещает собственную блокировку и снятие роли admin', () => {
    expect(selfUpdateError(localAdmin, 'admin', ['admin'], false)).toContain('заблокировать')
    expect(selfUpdateError(localAdmin, 'admin', ['viewer'], true)).toContain('администратора')
    expect(selfUpdateError(localAdmin, 'other', ['viewer'], false)).toBe('')
  })

  it('разрешает сброс пароля только локальной учётной записи', () => {
    expect(canResetPassword(localAdmin)).toBe(true)
    expect(canResetPassword({ ...localAdmin, auth_source: 'oidc' })).toBe(false)
  })
})
