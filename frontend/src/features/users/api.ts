import { api, unwrap } from '../../shared/api/client'
import type { components } from '../../shared/api/schema'

export const USER_PAGE_SIZE = 50

export const USER_ROLES = ['viewer', 'engineer', 'operator', 'admin'] as const
export type UserRole = (typeof USER_ROLES)[number]
export type UserAccount = components['schemas']['UserAccount']

export type CreateUserInput = {
  username: string
  display_name: string
  password: string
  roles: UserRole[]
}

export type UpdateUserInput = {
  display_name?: string
  roles?: UserRole[]
  active?: boolean
  password?: string
}

export async function listUsers(after = ''): Promise<UserAccount[]> {
  const query = { ...(after ? { after } : {}), limit: USER_PAGE_SIZE }
  return unwrap(await api.GET('/v1/admin/users', { params: { query } })) as UserAccount[]
}

export async function createUser(input: CreateUserInput): Promise<UserAccount> {
  return unwrap(await api.POST('/v1/admin/users', { body: input })) as UserAccount
}

export async function updateUser(username: string, input: UpdateUserInput): Promise<UserAccount> {
  return unwrap(
    await api.PATCH('/v1/admin/users/{username}', {
      params: { path: { username } },
      body: input,
    }),
  ) as UserAccount
}
