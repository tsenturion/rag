<script setup lang="ts">
import { computed, ref } from 'vue'
import { ArrowDown, ArrowUp, ArrowUpDown, LoaderCircle } from 'lucide-vue-next'
import { orderRows, type TableColumn } from './table'

const props = withDefaults(
  defineProps<{
    columns: readonly TableColumn[]
    rows: readonly Record<string, unknown>[]
    caption: string
    rowKey?: string
    busy?: boolean
    emptyText?: string
  }>(),
  { rowKey: 'id', busy: false, emptyText: 'Записей пока нет.' },
)
const sortKey = ref('')
const direction = ref<'asc' | 'desc'>('asc')
const sorted = computed(() => orderRows(props.rows, sortKey.value, direction.value))
function sort(key: string) {
  direction.value = sortKey.value === key && direction.value === 'asc' ? 'desc' : 'asc'
  sortKey.value = key
}
</script>

<template>
  <div class="ui-table-shell" :aria-busy="busy || undefined">
    <p v-if="busy && !rows.length" class="ui-empty" role="status">
      <LoaderCircle class="ui-spinner" :size="20" aria-hidden="true" />Загрузка…
    </p>
    <p v-else-if="!rows.length" class="ui-empty" role="status">{{ emptyText }}</p>
    <div v-else class="ui-table-scroll" role="region" :aria-label="caption" tabindex="0">
      <table class="ui-table">
        <caption class="sr-only">
          {{
            caption
          }}
        </caption>
        <colgroup>
          <col
            v-for="column in columns"
            :key="column.key"
            :style="column.width ? { width: column.width } : undefined"
          />
        </colgroup>
        <thead>
          <tr>
            <th
              v-for="column in columns"
              :key="column.key"
              scope="col"
              :class="{ 'ui-table__numeric': column.numeric }"
              :aria-sort="
                column.sortable
                  ? sortKey === column.key
                    ? direction === 'asc'
                      ? 'ascending'
                      : 'descending'
                    : 'none'
                  : undefined
              "
            >
              <button
                v-if="column.sortable"
                type="button"
                class="ui-table__sort"
                :aria-label="`Сортировать: ${column.label}`"
                @click="sort(column.key)"
              >
                {{ column.label
                }}<component
                  :is="
                    sortKey === column.key
                      ? direction === 'asc'
                        ? ArrowUp
                        : ArrowDown
                      : ArrowUpDown
                  "
                  :size="15"
                  aria-hidden="true"
                />
              </button>
              <template v-else>{{ column.label }}</template>
            </th>
          </tr>
        </thead>
        <tbody>
          <tr v-for="(row, index) in sorted" :key="String(row[rowKey] ?? index)">
            <td
              v-for="column in columns"
              :key="column.key"
              :class="{ 'ui-table__numeric': column.numeric, 'ui-table__mono': column.mono }"
            >
              <slot :name="`cell-${column.key}`" :row="row" :value="row[column.key]">
                {{ row[column.key] ?? '—' }}
              </slot>
            </td>
          </tr>
        </tbody>
      </table>
    </div>
  </div>
</template>
