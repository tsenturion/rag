<script setup lang="ts">
import { computed, useId } from 'vue'
import UiField from './UiField.vue'

defineOptions({ inheritAttrs: false })
const model = defineModel<string>({ default: '' })
const props = defineProps<{
  id?: string
  label: string
  options: readonly { value: string; label: string; disabled?: boolean }[]
  hint?: string
  error?: string
  required?: boolean
  disabled?: boolean
}>()
const fallbackId = useId()
const id = computed(() => props.id || fallbackId)
</script>

<template>
  <UiField :id="id" :label="label" :hint="hint" :error="error" :required="required">
    <template #default="{ describedBy }">
      <select
        :id="id"
        v-model="model"
        v-bind="$attrs"
        class="ui-input ui-select"
        :disabled="disabled"
        :required="required"
        :aria-invalid="Boolean(error) || undefined"
        :aria-describedby="describedBy"
      >
        <option
          v-for="option in options"
          :key="option.value"
          :value="option.value"
          :disabled="option.disabled"
        >
          {{ option.label }}
        </option>
      </select>
    </template>
  </UiField>
</template>
