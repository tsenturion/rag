<script setup lang="ts">
import { computed, useId } from 'vue'
defineOptions({ inheritAttrs: false })
const model = defineModel<boolean>({ default: false })
const props = defineProps<{ id?: string; label: string; hint?: string; disabled?: boolean }>()
const fallbackId = useId()
const id = computed(() => props.id || fallbackId)
</script>

<template>
  <div class="ui-checkbox-field">
    <label class="ui-checkbox-label" :for="id">
      <input
        :id="id"
        v-model="model"
        v-bind="$attrs"
        type="checkbox"
        :disabled="disabled"
        :aria-describedby="hint ? `${id}-hint` : undefined"
      />
      <span>{{ label }}</span>
    </label>
    <p v-if="hint" :id="`${id}-hint`" class="ui-field__hint">{{ hint }}</p>
  </div>
</template>
