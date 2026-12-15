<script setup lang="ts">
import { computed, nextTick, onMounted, onUnmounted, ref, watch } from 'vue'
import { ArrowLeft, Copy, CornerDownLeft, Download, MessageSquareReply, Search, Trash2 } from 'lucide-vue-next'
import type { HistoryRow, HistoryTurn } from '../types'
import { glideStyle, useGlide } from '../composables/useGlide'
import { callApi } from '../utils/bridge'
import { renderMarkdown } from '../utils/markdown'
import { stripStreamingTags } from '../utils/translationParser'
import { TOOL_KIND_LABELS, TOOL_STATUS_LABELS } from '../utils/toolCalls'

const emit = defineEmits<{
  (e: 'use-text', text: string): void
  (e: 'copy', text: string): void
  (e: 'open-url', url: string): void
  (e: 'continue', conv: string, preset: string): void
  (e: 'export', title: string, turns: HistoryTurn[]): void
}>()

const query = ref('')
const rows = ref<HistoryRow[]>([])
const loading = ref(false)
const openConv = ref<string | null>(null)
const turns = ref<HistoryTurn[]>([])
const searchEl = ref<HTMLInputElement | null>(null)
const listEl = ref<HTMLElement | null>(null)
let debounce: number | undefined
let seq = 0

// Full motion: the hover background glides from row to row (main.css .qc-glide) and
// fades out when the pointer leaves the list or the results change under it.
const { glide, place: placeGlide } = useGlide(listEl)
const hoverRow = (e: MouseEvent) => placeGlide(e.currentTarget as HTMLElement)
watch(rows, () => placeGlide(null))

async function runSearch() {
  const mine = ++seq
  loading.value = true
  const res = await callApi('search_history', query.value, 50)
  if (mine !== seq) return // a newer keystroke already searched
  rows.value = res ?? []
  loading.value = false
}

watch(query, () => {
  window.clearTimeout(debounce)
  debounce = window.setTimeout(runSearch, 200)
})

onMounted(() => {
  void runSearch()
  void nextTick(() => searchEl.value?.focus())
})
onUnmounted(() => window.clearTimeout(debounce))

async function open(conv: string) {
  openConv.value = conv
  turns.value = (await callApi('get_conversation', conv)) ?? []
}

function back() {
  openConv.value = null
  turns.value = []
  void nextTick(() => searchEl.value?.focus())
}

/** Esc inside the panel: leave the conversation view first. Returns true if handled. */
function handleEscape(): boolean {
  if (openConv.value) {
    back()
    return true
  }
  return false
}
defineExpose({ handleEscape })

async function remove(conv: string) {
  const res = await callApi('delete_history', conv)
  if (!res?.ok) return
  rows.value = rows.value.filter((r) => r.conv !== conv)
  if (openConv.value === conv) back()
}

const openRow = computed(() => rows.value.find((r) => r.conv === openConv.value))

function formatTs(ts: number): string {
  const d = new Date(ts)
  const now = new Date()
  const hm = d.toLocaleTimeString('zh-TW', { hour: '2-digit', minute: '2-digit', hour12: false })
  if (d.toDateString() === now.toDateString()) return hm
  const md = `${d.getMonth() + 1}/${d.getDate()}`
  return d.getFullYear() === now.getFullYear() ? `${md} ${hm}` : `${d.getFullYear()}/${md}`
}

function handleBodyClick(e: MouseEvent) {
  const a = (e.target as HTMLElement | null)?.closest('a[href]') as HTMLAnchorElement | null
  if (!a) return
  e.preventDefault()
  const href = a.getAttribute('href') || ''
  if (/^https?:\/\//i.test(href)) emit('open-url', href)
}
</script>

<template>
  <div class="glass-menu history-panel" role="dialog" aria-label="對話紀錄">
    <template v-if="!openConv">
      <div class="hp-search">
        <Search :size="13" class="hp-search-icon" />
        <input
          ref="searchEl"
          v-model="query"
          type="text"
          placeholder="搜尋問題、回覆或主題"
          aria-label="搜尋對話紀錄"
          spellcheck="false"
        />
      </div>
      <div ref="listEl" class="hp-list qc-edge-fade" @mouseleave="placeGlide(null)">
        <span
          class="qc-glide hp-glide"
          :class="{ off: !glide.on }"
          :style="glideStyle(glide)"
          aria-hidden="true"
        />
        <div v-if="!rows.length" class="hp-empty">
          {{ loading ? '搜尋中…' : query ? '找不到符合的對話' : '還沒有對話紀錄' }}
        </div>
        <div
          v-for="row in rows"
          :key="row.conv"
          class="hp-row"
          role="button"
          tabindex="0"
          @mouseenter="hoverRow"
          @click="open(row.conv)"
          @keydown.enter.prevent="open(row.conv)"
        >
          <div class="hp-row-head">
            <span class="hp-chip">{{ row.presetName || row.preset || '對話' }}</span>
            <span class="hp-title">{{ row.title }}</span>
            <span class="hp-time">{{ formatTs(row.ts) }}</span>
          </div>
          <div class="hp-snippet">{{ row.snippet }}</div>
          <button
            type="button"
            class="hp-del"
            title="刪除"
            aria-label="刪除這段對話紀錄"
            @click.stop="remove(row.conv)"
          >
            <Trash2 :size="12" />
          </button>
        </div>
      </div>
    </template>

    <template v-else>
      <div class="hp-conv-head">
        <button type="button" class="hp-icon-btn" title="返回列表 (Esc)" @click="back">
          <ArrowLeft :size="13" />
        </button>
        <span class="hp-chip">{{ openRow?.presetName || openRow?.preset || '對話' }}</span>
        <span class="hp-conv-title">{{ openRow?.title }}</span>
        <button
          v-if="turns.length"
          type="button"
          class="hp-icon-btn"
          title="匯出 Markdown"
          aria-label="匯出成 Markdown 檔"
          @click="emit('export', openRow?.title || turns[0].user || '對話', turns)"
        >
          <Download :size="13" />
        </button>
        <button
          v-if="openConv && turns.length"
          type="button"
          class="hp-continue"
          title="接續對話"
          @click="emit('continue', openConv, openRow?.preset || turns[turns.length - 1].preset)"
        >
          <MessageSquareReply :size="12" />
          繼續對話
        </button>
      </div>
      <div class="hp-conv qc-edge-fade">
        <div v-for="(t, i) in turns" :key="i" class="hp-turn">
          <div class="hp-q">
            <span class="hp-q-text">{{ t.user || '（附件）' }}</span>
            <span v-if="t.attachments?.length" class="hp-attach">附件：{{ t.attachments.join('、') }}</span>
            <button
              type="button"
              class="hp-icon-btn"
              title="帶入輸入框"
              @click="emit('use-text', t.user)"
            >
              <CornerDownLeft :size="12" />
            </button>
          </div>
          <!-- What the turn did with 操作電腦 (kept by the host, plain text). -->
          <div v-if="t.tools?.length" class="hp-tools">
            <div v-for="(tool, ti) in t.tools" :key="ti" class="hp-tool" :title="tool.summary">
              <span class="hp-tool-kind">{{ TOOL_KIND_LABELS[tool.kind] || tool.tool }}</span>
              <span class="hp-tool-summary">{{ tool.summary }}</span>
              <span class="hp-tool-status">{{ TOOL_STATUS_LABELS[tool.status] || tool.status }}</span>
            </div>
          </div>
          <!-- eslint-disable-next-line vue/no-v-html -->
          <div class="hp-a markdown-body" @click="handleBodyClick" v-html="renderMarkdown(stripStreamingTags(t.assistant))" />
          <div class="hp-a-foot">
            <span class="hp-time">{{ formatTs(t.ts) }}<template v-if="t.model"> · {{ t.model }}</template></span>
            <button type="button" class="hp-icon-btn" title="複製回覆" @click="emit('copy', stripStreamingTags(t.assistant).trim())">
              <Copy :size="12" />
            </button>
          </div>
        </div>
      </div>
    </template>
  </div>
</template>

<style scoped>
.history-panel {
  width: min(380px, calc(100vw - 24px));
  max-height: min(480px, calc(100vh - 70px));
  display: flex;
  flex-direction: column;
  padding: 6px;
}

.hp-search {
  position: relative;
  flex-shrink: 0;
  margin-bottom: 6px;
}

.hp-search-icon {
  position: absolute;
  left: 9px;
  top: 50%;
  transform: translateY(-50%);
  color: var(--text-muted);
  pointer-events: none;
}

.hp-search input {
  width: 100%;
  height: 30px;
  padding: 0 10px 0 28px;
  border-radius: 8px;
  border: 1px solid var(--border-subtle);
  background: var(--bg-surface);
  color: var(--text-primary);
  font-size: 12.5px;
  outline: none;
}

.hp-search input:focus {
  border-color: var(--skin-accent);
}

.hp-list,
.hp-conv {
  overflow-y: auto;
  min-height: 0;
  flex: 1;
}

.hp-list {
  position: relative;
  isolation: isolate;
}

.hp-glide {
  border-radius: 8px;
  background: var(--bg-hover);
}

.hp-empty {
  padding: 22px 8px;
  text-align: center;
  font-size: 12px;
  color: var(--text-muted);
}

.hp-row {
  position: relative;
  padding: 7px 30px 7px 8px;
  border-radius: 8px;
  cursor: pointer;
}

.hp-row:hover,
.hp-row:focus-visible {
  background: var(--bg-hover);
  outline: none;
}

html[data-motion='full'] .hp-row:hover:not(:focus-visible) {
  background: transparent;
}

.hp-row-head,
.hp-conv-head {
  display: flex;
  align-items: center;
  gap: 6px;
  min-width: 0;
}

.hp-conv-head {
  flex-shrink: 0;
  padding: 2px 2px 6px;
  border-bottom: 1px solid var(--border-subtle);
  margin-bottom: 6px;
}

.hp-chip {
  font-size: 10px;
  font-weight: 600;
  padding: 1px 6px;
  border-radius: 999px;
  background: var(--skin-accent-soft);
  color: var(--skin-accent);
  white-space: nowrap;
  flex-shrink: 0;
}

.hp-title,
.hp-conv-title {
  flex: 1;
  min-width: 0;
  font-size: 12.5px;
  font-weight: 600;
  color: var(--text-primary);
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.hp-time {
  font-family: var(--font-mono);
  font-size: 10.5px;
  color: var(--text-muted);
  white-space: nowrap;
  flex-shrink: 0;
}

.hp-snippet {
  margin-top: 2px;
  font-size: 11.5px;
  color: var(--text-secondary);
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.hp-del {
  position: absolute;
  right: 6px;
  top: 50%;
  transform: translateY(-50%);
  display: none;
  align-items: center;
  justify-content: center;
  width: 22px;
  height: 22px;
  border: none;
  border-radius: 6px;
  background: transparent;
  color: var(--text-muted);
  cursor: pointer;
}

.hp-row:hover .hp-del,
.hp-row:focus-within .hp-del {
  display: inline-flex;
}

.hp-del:hover {
  color: var(--danger);
  background: var(--danger-soft);
}

.hp-continue {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  flex-shrink: 0;
  white-space: nowrap;
  height: 22px;
  padding: 0 8px;
  border: 1px solid var(--skin-accent-soft);
  border-radius: 6px;
  background: var(--skin-accent-soft);
  color: var(--skin-accent);
  font-size: 11px;
  font-weight: 600;
  cursor: pointer;
}

.hp-continue:hover {
  border-color: var(--skin-accent);
}

.hp-icon-btn {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 22px;
  height: 22px;
  border: none;
  border-radius: 6px;
  background: transparent;
  color: var(--text-muted);
  cursor: pointer;
  flex-shrink: 0;
}

.hp-icon-btn:hover {
  color: var(--skin-accent);
  background: var(--skin-accent-soft);
}

.hp-turn {
  padding: 4px 4px 10px;
}

.hp-turn + .hp-turn {
  border-top: 1px solid var(--border-subtle);
  padding-top: 10px;
}

.hp-q {
  display: flex;
  align-items: flex-start;
  flex-wrap: wrap;
  gap: 6px;
  padding: 6px 8px;
  border-radius: 8px;
  background: var(--bg-user-bubble);
  font-size: 12.5px;
  color: var(--text-primary);
}

.hp-q-text {
  flex: 1;
  min-width: 0;
  white-space: pre-wrap;
  word-break: break-word;
}

.hp-attach {
  flex-basis: 100%;
  order: 3;
  font-size: 11px;
  color: var(--text-muted);
}

.hp-tools {
  margin-top: 6px;
  padding: 4px 7px;
  display: grid;
  gap: 1px;
  border-radius: 7px;
  background: var(--bg-elevated);
  border: 1px solid var(--border-subtle);
}

.hp-tool {
  display: flex;
  align-items: center;
  gap: 6px;
  min-width: 0;
  font-size: 11px;
  line-height: 18px;
}

.hp-tool-kind,
.hp-tool-status {
  color: var(--text-muted);
  white-space: nowrap;
  flex-shrink: 0;
}

.hp-tool-summary {
  flex: 1;
  min-width: 0;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  font-family: var(--font-mono);
  color: var(--text-secondary);
}

.hp-a {
  margin-top: 6px;
  padding: 0 4px;
  font-size: 12.5px;
}

.hp-a-foot {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 6px;
  padding: 2px 4px 0;
}
</style>
