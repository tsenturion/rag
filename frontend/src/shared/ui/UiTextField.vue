<script setup lang="ts">
import { computed, ref, useId } from 'vue'
import { Eye, EyeOff } from 'lucide-vue-next'
import UiField from './UiField.vue'
import UiButton from './UiButton.vue'

defineOptions({ inheritAttrs: false })
const model = defineModel<string>({ default: '' })
const props = withDefaults(
  defineProps<{
    id?: string
    label: string
    hint?: string
    error?: string
    type?: 'text' | 'email' | 'password' | 'search' | 'url' | 'tel' | 'number'
    multiline?: boolean
    required?: boolean
    disabled?: boolean
    rows?: number
  }>(),
  {
    id: '',
    hint: '',
    error: '',
    type: 'text',
    multiline: false,
    required: false,
    disabled: false,
    rows: 5,
  },
)
const fallbackId = useId()
const id = computed(() => props.id || fallbackId)
const revealed = ref(false)
const inputType = computed(() =>
  props.type === 'password' && revealed.value ? 'text' : props.type,
)
</script>

<template>
  <UiField :id="id" :label="label" :hint="hint" :error="error" :required="required">
    <template #default="{ describedBy }">
      <div class="ui-input-wrap" :class="{ 'ui-input-wrap--password': type === 'password' }">
        <textarea
          v-if="multiline"
          :id="id"
          v-model="model"
          v-bind="$attrs"
          class="ui-input ui-textarea"
          :rows="rows"
          :required="required"
          :disabled="disabled"
          :aria-invalid="Boolean(error) || undefined"
          :aria-describedby="describedBy"
        />
        <input
          v-else
          :id="id"
          v-model="model"
          v-bind="$attrs"
          class="ui-input"
          :type="inputType"
          :required="required"
          :disabled="disabled"
          :aria-invalid="Boolean(error) || undefined"
          :aria-describedby="describedBy"
        />
        <UiButton
          v-if="type === 'password' && !multiline"
          icon-only
          variant="quiet"
          :label="revealed ? 'Скрыть пароль' : 'Показать пароль'"
          :aria-pressed="revealed"
          :aria-controls="id"
          :disabled="disabled"
          class="ui-password-toggle"
          @click="revealed = !revealed"
        >
          <template #icon><component :is="revealed ? EyeOff : Eye" :size="18" /></template>
        </UiButton>
      </div>
    </template>
  </UiField>
</template>
