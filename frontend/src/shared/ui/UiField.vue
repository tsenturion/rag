<script setup lang="ts">
defineProps<{
  id: string
  label: string
  hint?: string | undefined
  error?: string | undefined
  required?: boolean | undefined
}>()
</script>

<template>
  <div class="ui-field" :class="{ 'ui-field--invalid': Boolean(error) }">
    <div class="ui-field__label">
      <label :for="id">{{ label }}</label
      ><span v-if="required" aria-hidden="true" class="ui-field__required"> *</span>
    </div>
    <slot
      :described-by="
        [hint ? `${id}-hint` : '', error ? `${id}-error` : ''].filter(Boolean).join(' ') ||
        undefined
      "
    />
    <p v-if="hint" :id="`${id}-hint`" class="ui-field__hint">{{ hint }}</p>
    <p v-if="error" :id="`${id}-error`" class="ui-field__error">{{ error }}</p>
  </div>
</template>
