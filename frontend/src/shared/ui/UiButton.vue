<script setup lang="ts">
import { LoaderCircle } from 'lucide-vue-next'

withDefaults(
  defineProps<{
    variant?: 'primary' | 'secondary' | 'danger' | 'quiet'
    type?: 'button' | 'submit' | 'reset'
    busy?: boolean
    disabled?: boolean
    iconOnly?: boolean
    label?: string
  }>(),
  {
    variant: 'secondary',
    type: 'button',
    busy: false,
    disabled: false,
    iconOnly: false,
    label: '',
  },
)
</script>

<template>
  <button
    :type="type"
    :class="['ui-button', `ui-button--${variant}`, { 'ui-icon-button': iconOnly }]"
    :disabled="disabled || busy"
    :aria-busy="busy || undefined"
    :aria-label="iconOnly ? label : undefined"
    :title="iconOnly ? label : undefined"
  >
    <span class="ui-button__icon" aria-hidden="true">
      <LoaderCircle v-if="busy" :size="18" class="ui-spinner" />
      <slot v-else name="icon" />
    </span>
    <span v-if="!iconOnly" class="ui-button__label"><slot /></span>
  </button>
</template>
