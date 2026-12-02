<script setup lang="ts">
import type { Citation } from './api'
import { safeExternalUrl } from '../knowledge/presentation'
import UiRichText from '../../shared/ui/UiRichText.vue'
import UiRecordDetails from '../../shared/ui/UiRecordDetails.vue'
withDefaults(defineProps<{ citations?: Citation[] }>(), { citations: () => [] })
</script>
<template>
  <section aria-label="Источники ответа" class="run-sources">
    <h3>Источники</h3>
    <p v-if="!citations.length" class="ui-empty">Источники не приложены.</p>
    <details v-for="(item, index) in citations" :key="`${item.point_id}-${index}`">
      <summary>{{ item.reference }} · {{ item.section || item.source || 'Фрагмент' }}</summary>
      <a
        v-if="safeExternalUrl(item.source)"
        :href="safeExternalUrl(item.source)!"
        target="_blank"
        rel="noopener noreferrer"
        >{{ item.source }}</a
      >
      <UiRichText :text="item.excerpt" format="plain" />
      <UiRecordDetails
        :record="{
          source: item.source,
          chunk_id: item.chunk_id,
          document_id: item.document_id,
          point_id: item.point_id,
          position: item.position,
          score: item.score,
        }"
      />
    </details>
  </section>
</template>
<style scoped>
h3 {
  font-size: 1rem;
}
details {
  padding: 12px 0;
  border-top: 1px solid var(--ui-border);
}
summary,
a {
  overflow-wrap: anywhere;
}
summary {
  cursor: pointer;
  margin-bottom: 8px;
}
</style>
