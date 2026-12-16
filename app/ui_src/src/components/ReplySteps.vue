<script setup lang="ts">
import { computed, ref } from 'vue'
import {
  ChevronRight,
  FilePen,
  FilePlus,
  FileSearch,
  FileText,
  Globe,
  Loader2,
  ShieldX,
  SquareTerminal,
  TextSearch,
} from 'lucide-vue-next'
import type { ToolCall, ToolCallStatus, ToolKind } from '../types'
import { BLOCK_REASONS, RISK_LABELS, TOOL_KIND_LABELS, TOOL_STATUS_LABELS } from '../utils/toolCalls'
import { stepFailed, stepLive, stepsSummary, type StepItem } from '../utils/replySteps'
import { linkHost } from '../utils/webSearch'

/**
 * A group of a reply's steps (searches, tool calls) between two of its paragraphs, the
 * way Claude shows them (DESIGN.md "Reply Steps"): open with a row per step while one is
 * under way, then folded into one line that says what was done; a click opens it again.
 * A search's row opens the links it found. Everything here is plain text from the
 * model or the search service, opened only through open_url.
 */
const props = defineProps<{
  items: StepItem[]
}>()

const emit = defineEmits<{
  (e: 'open-url', url: string): void
}>()

const live = computed(() => props.items.some(stepLive))
/** null: open while a step is under way, folded after; a click decides from then on. */
const userOpen = ref<boolean | null>(null)
const open = computed(() => userOpen.value ?? live.value)
const failed = computed(() => props.items.filter(stepFailed).length)

const FOLD_AFTER = 6
const showAll = ref(false)
const shown = computed(() =>
  showAll.value || props.items.length <= FOLD_AFTER ? props.items : props.items.slice(-FOLD_AFTER)
)

const linksOpen = ref(new Set<string>())
function toggleLinks(id: string) {
  const next = new Set(linksOpen.value)
  if (next.has(id)) next.delete(id)
  else next.add(id)
  linksOpen.value = next
}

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

function iconOf(item: StepItem): unknown {
  if (item.kind === 'search') return Globe
  return item.tool.status === 'blocked' ? ShieldX : ICONS[item.tool.kind]
}

const TONE: Record<ToolCallStatus, string> = {
  running: 'live',
  asking: 'warn',
  done: '',
  failed: 'bad',
  denied: 'muted',
  blocked: 'bad',
  expired: 'muted',
  cancelled: 'muted',
}

function toneOf(item: StepItem): string {
  if (item.kind === 'search') {
    return item.search.status === 'searching' ? 'live' : item.search.status === 'failed' ? 'bad' : ''
  }
  return TONE[item.tool.status]
}

function labelOf(item: StepItem): string {
  return item.kind === 'search' ? '搜尋網路' : TOOL_KIND_LABELS[item.tool.kind]
}

function detailOf(item: StepItem): string {
  return item.kind === 'search' ? item.search.query : item.tool.summary
}

function statusOf(item: StepItem): string {
  if (item.kind === 'search') {
    const s = item.search
    if (s.status === 'searching') return '搜尋中'
    if (s.status === 'failed') return '無法搜尋'
    return typeof s.resultCount === 'number' ? `${s.resultCount} 筆結果` : '完成'
  }
  const t = item.tool
  if (t.status === 'running' && t.remembered) return '已允許'
  return TOOL_STATUS_LABELS[t.status]
}

function hintOf(item: StepItem): string {
  if (item.kind === 'search') return `搜尋網路：${item.search.query || '…'}`
  const t: ToolCall = item.tool
  const parts = [`${TOOL_KIND_LABELS[t.kind]}：${t.summary || '…'}`]
  if (t.status === 'blocked' && BLOCK_REASONS[t.block]) parts.push(`已封鎖：${BLOCK_REASONS[t.block]}`)
  const risks = t.labels.map((l) => RISK_LABELS[l]).filter(Boolean)
  if (risks.length) parts.push(risks.join('、'))
  if (t.remembered) parts.push('這次對話已允許過，沒有再詢問')
  return parts.join('\n')
}

function hasLinks(item: StepItem): boolean {
  return item.kind === 'search' && Boolean(item.search.results?.length)
}

/** While a step is under way the folded line says what it is doing now. */
const headLabel = computed(() => {
  const current = [...props.items].reverse().find(stepLive)
  if (!current) return stepsSummary(props.items)
  if (current.kind === 'search') {
    return current.search.query ? `搜尋中「${current.search.query}」` : '搜尋中'
  }
  if (current.tool.status === 'asking') return '等待你允許'
  return `${TOOL_KIND_LABELS[current.tool.kind]}中`
})
</script>

<template>
  <div class="reply-steps" :class="{ open, live }">
    <button type="button" class="steps-head" :aria-expanded="open" @click="userOpen = !open">
      <Loader2 v-if="live" :size="13" class="head-icon spin" />
      <component :is="iconOf(items[0])" v-else :size="13" class="head-icon" />
      <span class="head-label" :title="headLabel">{{ headLabel }}</span>
      <span v-if="failed && !live" class="head-failed">· {{ failed }} 個未完成</span>
      <ChevronRight :size="13" class="head-chevron" />
    </button>

    <div v-if="open" class="steps-body" role="list">
      <button v-if="shown.length < items.length" type="button" class="steps-more" @click="showAll = true">
        還有 {{ items.length - shown.length }} 個步驟
      </button>
      <div v-for="item in shown" :key="`${item.kind}-${item.id}`" class="step" role="listitem">
        <component
          :is="hasLinks(item) ? 'button' : 'div'"
          :type="hasLinks(item) ? 'button' : undefined"
          class="step-row"
          :class="{ clickable: hasLinks(item) }"
          :aria-expanded="hasLinks(item) ? linksOpen.has(item.id) : undefined"
          :title="hintOf(item)"
          @click="hasLinks(item) && toggleLinks(item.id)"
        >
          <span class="step-dot" :class="toneOf(item)">
            <component :is="iconOf(item)" :size="11" />
          </span>
          <span class="step-label">{{ labelOf(item) }}</span>
          <span class="step-detail" :class="{ mono: item.kind === 'tool' }">{{ detailOf(item) || '…' }}</span>
          <span class="step-status" :class="toneOf(item)">
            <Loader2 v-if="stepLive(item) && toneOf(item) === 'live'" :size="11" class="spin" />
            {{ statusOf(item) }}
          </span>
          <ChevronRight v-if="hasLinks(item)" :size="12" class="link-chevron" />
        </component>
        <div v-if="item.kind === 'search' && linksOpen.has(item.id)" class="step-links">
          <button
            v-for="link in item.search.results"
            :key="link.url"
            type="button"
            class="step-link"
            :title="link.url"
            @click="emit('open-url', link.url)"
          >
            <span class="link-host">{{ linkHost(link.url) }}</span>
            <span class="link-title">{{ link.title || link.url }}</span>
          </button>
        </div>
      </div>
    </div>
  </div>
</template>

<style scoped>
.reply-steps {
  font-size: 12.5px;
}

/* The folded line: an icon, what was done, a chevron that turns when open. */
.steps-head {
  display: inline-flex;
  align-items: center;
  gap: 7px;
  max-width: 100%;
  height: 26px;
  padding: 0 8px 0 2px;
  border: none;
  border-radius: 7px;
  background: transparent;
  color: var(--text-muted);
  font: inherit;
  cursor: pointer;
  transition:
    color 0.13s ease,
    background 0.13s ease;
}

.steps-head:hover {
  color: var(--text-primary);
}

.head-icon {
  flex-shrink: 0;
}

.head-label {
  min-width: 0;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.head-failed {
  flex-shrink: 0;
  white-space: nowrap;
  color: var(--danger);
}

.head-chevron {
  flex-shrink: 0;
  transition: transform var(--dur-fast) ease;
}

.open .head-chevron {
  transform: rotate(90deg);
}

/* Full motion: a light sweeps across what it is doing now, like 思考中. */
html[data-motion='full'] .live .head-label {
  background: linear-gradient(
    90deg,
    var(--text-muted) 0%,
    var(--text-muted) 38%,
    var(--text-primary) 50%,
    var(--text-muted) 62%,
    var(--text-muted) 100%
  );
  background-size: 250% 100%;
  -webkit-background-clip: text;
  background-clip: text;
  color: transparent;
  animation: stepSweep 1.8s linear infinite;
}

@keyframes stepSweep {
  from {
    background-position: 100% 0;
  }
  to {
    background-position: -150% 0;
  }
}

/* One row per step on a thread: the line runs through the step icons. */
.steps-body {
  position: relative;
  display: grid;
  gap: 1px;
  margin: 2px 0 0;
  padding-left: 2px;
}

.steps-body::before {
  content: '';
  position: absolute;
  top: 13px;
  bottom: 13px;
  left: 11px;
  width: 1px;
  background: var(--border-subtle);
}

.steps-more {
  justify-self: start;
  height: 22px;
  margin-left: 26px;
  padding: 0;
  border: none;
  background: transparent;
  color: var(--text-muted);
  font: inherit;
  font-size: 11.5px;
  cursor: pointer;
  white-space: nowrap;
}

.steps-more:hover {
  color: var(--skin-accent);
}

.step-row {
  position: relative;
  display: flex;
  align-items: center;
  gap: 8px;
  width: 100%;
  min-width: 0;
  height: 26px;
  padding: 0 6px 0 0;
  border: none;
  border-radius: 7px;
  background: transparent;
  color: inherit;
  font: inherit;
  text-align: left;
}

.step-row.clickable {
  cursor: pointer;
}

.step-row.clickable:hover {
  background: var(--bg-hover);
}

.step-dot {
  position: relative;
  z-index: 1;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  flex-shrink: 0;
  width: 20px;
  height: 20px;
  border-radius: 50%;
  background: var(--bg-elevated);
  border: 1px solid var(--border-subtle);
  color: var(--text-muted);
}

.step-label {
  flex-shrink: 0;
  color: var(--text-secondary);
  white-space: nowrap;
}

.step-detail {
  flex: 1;
  min-width: 0;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  color: var(--text-primary);
}

.step-detail.mono {
  font-family: var(--font-mono);
  font-size: 11.5px;
}

.step-status {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  flex-shrink: 0;
  white-space: nowrap;
  font-size: 11.5px;
  color: var(--text-muted);
}

.link-chevron {
  flex-shrink: 0;
  color: var(--text-muted);
  transition: transform var(--dur-fast) ease;
}

.step-row[aria-expanded='true'] .link-chevron {
  transform: rotate(90deg);
}

.step-dot.live,
.step-status.live {
  color: var(--skin-accent);
}

.step-dot.warn,
.step-status.warn {
  color: var(--warning);
}

.step-dot.bad,
.step-status.bad {
  color: var(--danger);
}

/* The links a search found: site, then title, one line each. */
.step-links {
  display: grid;
  gap: 1px;
  margin: 2px 0 4px 28px;
  padding: 4px;
  border-radius: 9px;
  background: var(--bg-elevated);
  border: 1px solid var(--border-subtle);
}

.step-link {
  display: flex;
  align-items: baseline;
  gap: 8px;
  min-width: 0;
  height: 24px;
  padding: 0 8px;
  border: none;
  border-radius: 6px;
  background: transparent;
  color: var(--text-secondary);
  font: inherit;
  font-size: 12px;
  line-height: 24px;
  text-align: left;
  cursor: pointer;
}

.step-link:hover {
  background: var(--bg-hover);
  color: var(--text-primary);
}

.link-host {
  flex-shrink: 0;
  max-width: 40%;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  color: var(--text-muted);
  font-size: 11.5px;
}

.link-title {
  min-width: 0;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.spin {
  animation: stepSpin 0.9s linear infinite;
}

@keyframes stepSpin {
  to {
    transform: rotate(360deg);
  }
}

html[data-motion='off'] .spin {
  animation: none;
}
</style>
