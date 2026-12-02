import { ref, watch } from 'vue'

export type Theme = 'system' | 'light' | 'dark'
export const appearanceOptions = [
  { value: 'system', label: 'Системное' },
  { value: 'light', label: 'Светлое' },
  { value: 'dark', label: 'Тёмное' },
]
const theme = ref<Theme>('system')
let initialized = false

/** Единственная сохраняемая клиентская настройка — оформление; запрет storage не мешает работе. */
export function useAppearance() {
  if (!initialized && typeof document !== 'undefined') {
    initialized = true
    try {
      const saved = localStorage.getItem('support-theme')
      if (saved === 'light' || saved === 'dark') theme.value = saved
    } catch {
      /* Браузер может запретить storage в приватном режиме. */
    }
    watch(
      theme,
      (value) => {
        document.documentElement.dataset.theme = value
        try {
          localStorage.setItem('support-theme', value)
        } catch {
          /* Настройка остаётся в памяти. */
        }
      },
      { immediate: true },
    )
  }
  return { theme, appearanceOptions }
}
