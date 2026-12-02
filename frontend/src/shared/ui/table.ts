export type TableColumn = {
  key: string
  label: string
  sortable?: boolean
  numeric?: boolean
  mono?: boolean
  width?: string
}

const collator = new Intl.Collator('ru', { numeric: true, sensitivity: 'base' })

/** Сортируется только полученная страница; исходный серверный порядок не изменяется. */
export function orderRows(
  rows: readonly Record<string, unknown>[],
  key: string,
  direction: 'asc' | 'desc',
) {
  if (!key) return [...rows]
  return [...rows].sort((first, second) => {
    const left = first[key]
    const right = second[key]
    const value =
      typeof left === 'number' && typeof right === 'number'
        ? left - right
        : collator.compare(String(left ?? ''), String(right ?? ''))
    return direction === 'asc' ? value : -value
  })
}
