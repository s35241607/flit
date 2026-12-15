<script setup lang="ts">
import { computed, ref } from 'vue'
import {
  ChevronDown,
  ChevronUp,
  FilePen,
  FilePlus,
  FileSearch,
  FileText,
  Globe,
  ShieldX,
  SquareTerminal,
  TextSearch,
} from 'lucide-vue-next'
import type { ToolCall, ToolCallStatus, ToolKind } from '../types'
import { BLOCK_REASONS, RISK_LABELS, TOOL_KIND_LABELS, TOOL_STATUS_LABELS } from '../utils/toolCalls'

/** What a reply did with computer access: one compact row per tool call; a long list
 *  shows its newest rows until it is opened. */
const props = defineProps<{
  tools: ToolCall[]
}>()

const FOLD_AFTER = 4
const expanded = ref(false)
const folded = computed(() => !expanded.value && props.tools.length > FOLD_AFTER)
const shown = computed(() => (folded.value ? props.tools.slice(-FOLD_AFTER) : props.tools))

const ICONS: Record<ToolKind, unknown> = {
  command: SquareTerminal,
  read: FileText,
  find: FileSearch,
  grep: TextSearch,
  write: FilePlus,
  edit: FilePen,
  search: Globe,
  other: SquareTerminal,
}

function statusLabel(t: ToolCall): string {
  if (t.status === 'running' && t.remembered) return '已允許'
  return TOOL_STATUS_LABELS[t.status]
}

function rowTitle(t: ToolCall): string {
  const parts = [`${TOOL_KIND_LABELS[t.kind]}：${t.summary || '…'}`]
  if (t.status === 'blocked' && BLOCK_REASONS[t.block]) parts.push(`已封鎖：${BLOCK_REASONS[t.block]}`)
  const risks = t.labels.map((l) => RISK_LABELS[l]).filter(Boolean)
  if (risks.length) parts.push(risks.join('、'))
  if (t.remembered) parts.push('這次對話已允許過，沒有再詢問')
  return parts.join('\n')
}

const TONE: Record<ToolCallStatus, string> = {
  running: 'live',
  asking: 'warn',
  done: 'ok',
  failed: 'bad',
  denied: 'muted',
  blocked: 'bad',
  expired: 'muted',
  cancelled: 'muted',
}
</script>

<template>
  <div class="tool-activity" role="list" aria-label="這一回合的動作">
    <button v-if="folded" type="button" class="fold" @click="expanded = true">
      <ChevronDown :size="12" />
      <span>還有 {{ tools.length - FOLD_AFTER }} 個動作</span>
    </button>
    <div v-for="t in shown" :key="t.id" class="tool-row" role="listitem" :title="rowTitle(t)">
      <component :is="t.status === 'blocked' ? ShieldX : ICONS[t.kind]" :size="12" class="tool-icon" :class="TONE[t.status]" />
      <span class="tool-kind">{{ TOOL_KIND_LABELS[t.kind] }}</span>
      <span class="tool-summary">{{ t.summary || '…' }}</span>
      <span class="tool-status" :class="TONE[t.status]">{{ statusLabel(t) }}</span>
    </div>
    <button v-if="expanded && tools.length > FOLD_AFTER" type="button" class="fold" @click="expanded = false">
      <ChevronUp :size="12" />
      <span>收起</span>
    </button>
  </div>
</template>

<style scoped>
.tool-activity {
  display: grid;
  gap: 2px;
  margin-bottom: 8px;
  padding: 5px 7px;
  border-radius: 8px;
  background: var(--bg-elevated);
  border: 1px solid var(--border-subtle);
}

.tool-row {
  display: flex;
  align-items: center;
  gap: 6px;
  min-width: 0;
  height: 22px;
  font-size: 11.5px;
}

.tool-icon {
  flex-shrink: 0;
  color: var(--text-muted);
}

.tool-kind {
  color: var(--text-secondary);
  white-space: nowrap;
  flex-shrink: 0;
}

.tool-summary {
  flex: 1;
  min-width: 0;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  font-family: var(--font-mono);
  font-size: 11px;
  color: var(--text-primary);
}

.tool-status {
  white-space: nowrap;
  flex-shrink: 0;
  font-size: 11px;
  color: var(--text-muted);
}

.tool-status.ok,
.tool-icon.ok {
  color: var(--success);
}

.tool-status.bad,
.tool-icon.bad {
  color: var(--danger);
}

.tool-status.warn,
.tool-icon.warn {
  color: var(--warning);
}

.tool-status.live,
.tool-icon.live {
  color: var(--skin-accent);
}

.fold {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  height: 20px;
  padding: 0;
  border: none;
  background: transparent;
  color: var(--text-muted);
  font: inherit;
  font-size: 11px;
  cursor: pointer;
  white-space: nowrap;
  justify-self: start;
}

.fold:hover {
  color: var(--skin-accent);
}
</style>
