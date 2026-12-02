<script setup lang="ts">
import { computed } from 'vue'
import UiRichText from './UiRichText.vue'

const props = defineProps<{ record: Record<string, unknown> }>()
const labels: Record<string, string> = {
  id: 'Идентификатор',
  session_id: 'Сессия',
  run_id: 'Запуск',
  username: 'Имя пользователя',
  display_name: 'Отображаемое имя',
  title: 'Название',
  name: 'Название',
  status: 'Состояние',
  description: 'Описание',
  text: 'Текст',
  answer: 'Ответ',
  value: 'Значение',
  key: 'Ключ',
  source: 'Источник',
  metadata: 'Метаданные',
  active: 'Активность',
  roles: 'Роли',
  created_at: 'Создано',
  updated_at: 'Обновлено',
  profile: 'Профиль',
  size_bytes: 'Размер, байт',
  user_id: 'Пользователь',
  request: 'Запрос',
  error: 'Ошибка',
  goal: 'Цель',
  priority: 'Приоритет',
  component: 'Компонент',
  memory_type: 'Тип памяти',
  tags: 'Теги',
  importance: 'Важность',
  last_accessed_at: 'Последнее обращение',
  access_count: 'Количество обращений',
  ttl_seconds: 'TTL, секунд',
}
const entries = computed(() =>
  Object.entries(props.record).filter(([, value]) => value !== undefined),
)
function display(value: unknown) {
  if (value === null) return '—'
  if (typeof value === 'boolean') return value ? 'Да' : 'Нет'
  return typeof value === 'object' ? JSON.stringify(value, null, 2) : String(value)
}
</script>

<template>
  <dl class="ui-record">
    <div v-for="[key, value] in entries" :key="key" class="ui-record__entry">
      <dt>{{ labels[key] || key }}</dt>
      <dd>
        <UiRichText
          v-if="
            typeof value === 'string' && ['answer', 'text', 'description', 'value'].includes(key)
          "
          :text="value"
          :format="key === 'answer' ? 'markdown' : 'plain'"
        />
        <pre
          v-else-if="value !== null && typeof value === 'object'"
          class="ui-record__json"
          tabindex="0"
          :aria-label="labels[key] || key"
          >{{ display(value) }}</pre>
        <span v-else>{{ display(value) }}</span>
      </dd>
    </div>
  </dl>
</template>
