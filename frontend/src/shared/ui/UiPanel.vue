<script setup lang="ts">
import { useId } from 'vue'
defineProps<{ title: string; description?: string }>()
const titleId = useId()
</script>
<template>
  <section class="ui-panel" :aria-labelledby="titleId">
    <header class="ui-panel__header">
      <div>
        <h2 :id="titleId">{{ title }}</h2>
        <p v-if="description" class="ui-muted">{{ description }}</p>
      </div>
      <div v-if="$slots.actions" class="ui-panel__actions"><slot name="actions" /></div>
    </header>
    <div class="ui-panel__body"><slot /></div>
    <footer v-if="$slots.footer" class="ui-panel__footer"><slot name="footer" /></footer>
  </section>
</template>
