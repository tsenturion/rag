<script setup lang="ts">
import { useResource, isRecord } from '../features/resources/queries'
import UiPanel from '../shared/ui/UiPanel.vue'
import UiAlert from '../shared/ui/UiAlert.vue'
import UiRecordDetails from '../shared/ui/UiRecordDetails.vue'
const query = useResource('integrations')
</script>
<template>
  <section>
    <h1>Интеграции</h1>
    <p v-if="query.isPending.value" role="status">Загрузка…</p>
    <UiAlert v-else-if="query.error.value" tone="danger">Не удалось загрузить подключения.</UiAlert>
    <UiPanel v-else title="Подключения">
      <UiRecordDetails v-if="isRecord(query.data.value)" :record="query.data.value" />
    </UiPanel>
  </section>
</template>
