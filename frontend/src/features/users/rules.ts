import type { UserAccount, UserRole } from './api'

export function isCurrentUser(user: Pick<UserAccount, 'username'>, principalUsername: string) {
  return user.username === principalUsername
}

export function selfUpdateError(
  user: Pick<UserAccount, 'username' | 'roles'>,
  principalUsername: string,
  roles: readonly UserRole[],
  active: boolean,
): string {
  if (!isCurrentUser(user, principalUsername)) return ''
  if (!active) return 'Нельзя заблокировать собственную учётную запись.'
  if (user.roles.includes('admin') && !roles.includes('admin')) {
    return 'Нельзя снять роль администратора с собственной учётной записи.'
  }
  return ''
}

export function canResetPassword(user: Pick<UserAccount, 'auth_source'>) {
  return user.auth_source === 'local'
}
