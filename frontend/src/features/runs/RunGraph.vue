<script setup lang="ts">
import { computed, nextTick, useId, watch } from 'vue'
import { Handle, Position, VueFlow, useVueFlow } from '@vue-flow/core'
import { Maximize2, ZoomIn, ZoomOut } from 'lucide-vue-next'
import type { MultiAgentResponse } from './api'
import { buildRunGraph, taskStateLabels } from './graph'

const props = defineProps<{ response: MultiAgentResponse }>()
const emit = defineEmits<{ selectTask: [taskId: string] }>()
const flowId = `run-graph-${useId()}`
const { zoomIn, zoomOut, fitView } = useVueFlow({ id: flowId })
const graph = computed(() => buildRunGraph(props.response))
const canvasHeight = computed(() =>
  Math.min(1600, Math.max(520, ...graph.value.nodes.map((node) => node.position.y + 220))),
)

watch(
  graph,
  async () => {
    await nextTick()
    void fitView({ padding: 0.15 })
  },
  { flush: 'post' },
)

function selectNode(event: { node: { data: { taskId?: string } } }) {
  if (event.node.data.taskId) emit('selectTask', event.node.data.taskId)
}
</script>

<template>
  <section class="run-graph" aria-label="Граф выполнения">
    <div class="run-graph__toolbar">
      <button type="button" title="Приблизить" aria-label="Приблизить" @click="zoomIn()">
        <ZoomIn :size="18" />
      </button>
      <button type="button" title="Отдалить" aria-label="Отдалить" @click="zoomOut()">
        <ZoomOut :size="18" />
      </button>
      <button
        type="button"
        title="Показать весь граф"
        aria-label="Показать весь граф"
        @click="fitView({ padding: 0.15 })"
      >
        <Maximize2 :size="18" />
      </button>
    </div>
    <div class="run-graph__canvas" :style="{ height: `${canvasHeight}px` }">
      <VueFlow
        :id="flowId"
        :nodes="graph.nodes"
        :edges="graph.edges"
        :nodes-draggable="false"
        :nodes-connectable="false"
        :nodes-focusable="false"
        :edges-focusable="false"
        :elements-selectable="false"
        :delete-key-code="null"
        :zoom-on-scroll="false"
        :min-zoom="0.1"
        :fit-view-on-init="true"
        @node-click="selectNode"
        @nodes-initialized="fitView({ padding: 0.15 })"
      >
        <template #node-run="{ data }">
          <Handle type="target" :position="Position.Top" :is-connectable="false" />
          <div
            class="run-graph__node"
            :class="[`run-graph__node--${data.kind}`, `run-graph__node--${data.state}`]"
          >
            <strong>{{ data.label }}</strong>
            <small v-if="data.kind === 'task'"
              >{{ data.subtitle }} ·
              {{ taskStateLabels[data.state as keyof typeof taskStateLabels] ?? data.state }}</small
            >
          </div>
          <Handle type="source" :position="Position.Bottom" :is-connectable="false" />
        </template>
      </VueFlow>
    </div>
    <ol v-if="response.tasks?.length" class="run-graph__task-list" aria-label="Задачи">
      <li v-for="(task, index) in response.tasks" :key="index">
        <button v-if="task.id" type="button" @click="emit('selectTask', task.id)">
          {{ task.title }}
        </button>
        <span v-else>{{ task.title }}</span>
      </li>
    </ol>
  </section>
</template>

<style>
@import '@vue-flow/core/dist/style.css';
@import '@vue-flow/core/dist/theme-default.css';

.run-graph {
  min-width: 0;
  border: 1px solid var(--ui-border);
  border-radius: var(--ui-radius);
  background: var(--ui-surface);
  overflow: hidden;
}
.run-graph__toolbar {
  display: flex;
  gap: var(--ui-space-1);
  padding: var(--ui-space-2);
  border-bottom: 1px solid var(--ui-border);
}
.run-graph__toolbar button {
  width: 34px;
  height: 34px;
  display: grid;
  place-items: center;
  border: 1px solid var(--ui-border);
  border-radius: var(--ui-radius);
  color: var(--ui-foreground);
  background: var(--ui-surface);
}
.run-graph__toolbar button:hover {
  background: var(--ui-surface-muted);
}
.run-graph__canvas {
  height: 420px;
  min-width: 0;
}
.run-graph .vue-flow {
  background: var(--ui-surface);
}
.run-graph .vue-flow__edge-path {
  stroke: var(--ui-muted);
  stroke-width: 1.5;
}
.run-graph .vue-flow__node-run {
  width: 210px;
}
.run-graph .vue-flow__handle {
  width: 1px;
  height: 1px;
  opacity: 0;
  pointer-events: none;
}
.run-graph__node {
  height: 90px;
  display: flex;
  flex-direction: column;
  justify-content: center;
  gap: 4px;
  padding: 10px;
  border: 1px solid var(--ui-border);
  border-radius: var(--ui-radius);
  color: var(--ui-foreground);
  background: var(--ui-surface);
  overflow: auto;
  overflow-wrap: anywhere;
  font-size: var(--ui-text-small);
}
.run-graph__node strong {
  font-weight: 650;
}
.run-graph__node small {
  color: var(--ui-muted);
  font-size: 0.75rem;
}
.run-graph__node--task {
  border-left: 3px solid var(--ui-info);
}
.run-graph__node--completed {
  border-left: 3px solid var(--ui-success);
}
.run-graph__node--failed,
.run-graph__node--timed_out {
  border-left: 3px solid var(--ui-danger);
}
.run-graph__task-list {
  margin: 0;
  padding: var(--ui-space-2) var(--ui-space-4) var(--ui-space-3) calc(var(--ui-space-4) + 1.5rem);
  border-top: 1px solid var(--ui-border);
  columns: 2;
}
.run-graph__task-list li {
  break-inside: avoid;
  overflow-wrap: anywhere;
}
.run-graph__task-list button {
  padding: 2px 0;
  border: 0;
  background: none;
  color: var(--ui-accent);
  text-align: left;
  text-decoration: underline;
}
@media (max-width: 600px) {
  .run-graph__task-list {
    columns: 1;
  }
}
</style>
