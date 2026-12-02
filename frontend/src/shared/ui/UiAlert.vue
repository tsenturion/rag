<script setup lang="ts">
import { CircleAlert, CircleCheck, Info, TriangleAlert } from 'lucide-vue-next'
import { computed } from 'vue'
const props = withDefaults(
  defineProps<{ tone?: 'info' | 'success' | 'warning' | 'danger'; title?: string }>(),
  { tone: 'info', title: '' },
)
const icon = computed(
  () =>
    ({ info: Info, success: CircleCheck, warning: TriangleAlert, danger: CircleAlert })[props.tone],
)
</script>

<template>
  <div :class="['ui-alert', `ui-alert--${tone}`]" :role="tone === 'danger' ? 'alert' : 'status'">
    <component :is="icon" :size="20" aria-hidden="true" />
    <div class="ui-alert__content">
      <p v-if="title" class="ui-alert__title">{{ title }}</p>
      <slot />
    </div>
  </div>
</template>
