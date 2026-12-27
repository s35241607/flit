<script setup lang="ts">
import { computed, onMounted, onUnmounted, ref, watch } from 'vue'
import { Check, Download, Search, SquarePen, Trash2 } from 'lucide-vue-next'
import type { HistoryRow, HistoryTurn, Preset } from '../types'
import { glideStyle, useGlide } from '../composables/useGlide'
import { callApi } from '../utils/bridge'
import { fullMotion, zoomOf } from '../utils/dom'
import PresetIcon from './PresetIcon.vue'

const props = defineProps<{
  /** The conversation now in the chat, marked in the list. */
  activeConv: string | null
  /** For each row's preset icon (a deleted preset falls back to a speech bubble). */
  presets: Preset[]
}>()

const emit = defineEmits<{
  (e: 'open', conv: string, preset: string): void
  (e: 'new'): void
  (e: 'export', title: string, turns: HistoryTurn[]): void
  (e: 'deleted', conv: string): void
}>()

const query = ref('')
const rows = ref<HistoryRow[]>([])
const loading = ref(false)
const searchEl = ref<HTMLInputElement | null>(null)
const listEl = ref<HTMLElement | null>(null)
let debounce: number | undefined
let seq = 0

// Full motion: the hover background glides from row to row (main.css .qc-glide) and
// fades out when the pointer leaves the list or the results change under it. A soft
// light of the accent follows the pointer along it, and a sheen crosses the row the
// pointer settles on (DESIGN.md "History Sidebar"). Nothing runs while the pointer rests.
const { glide, place: placeGlide } = useGlide(listEl)
const glowEl = ref<HTMLElement | null>(null)
const sheenEl = ref<HTMLElement | null>(null)
let glowFrame = 0
let glowX = 0
let sheenTimer = 0
let sheen: Animation | null = null
const SHEEN_SETTLE_MS = 110

function trackGlow(e: PointerEvent | MouseEvent) {
  const list = listEl.value
  if (!list || !fullMotion() || ('pointerType' in e && e.pointerType === 'touch')) return
  const r = list.getBoundingClientRect()
  const z = zoomOf(list, r)
  glowX = (e.clientX - r.left) / z + list.scrollLeft - glide.x
  if (glowFrame) return
  glowFrame = requestAnimationFrame(() => {
    glowFrame = 0
    glowEl.value?.style.setProperty('transform', `translateX(${Math.round(glowX)}px)`)
  })
}

function hoverRow(e: MouseEvent) {
  const row = e.currentTarget as HTMLElement
  placeGlide(row)
  trackGlow(e)
  window.clearTimeout(sheenTimer)
  if (!fullMotion() || row.classList.contains('active')) return
  // Only a row the pointer stays on: running down the list starts no sheen per row.
  sheenTimer = window.setTimeout(() => {
    if (!row.matches(':hover')) return
    sheen?.cancel()
    sheen =
      sheenEl.value?.animate([{ transform: 'translateX(-100%)' }, { transform: 'translateX(100%)' }], {
        duration: 720,
        easing: 'cubic-bezier(0.3, 0.7, 0.2, 1)',
      }) ?? null
  }, SHEEN_SETTLE_MS)
}

function leaveList() {
  placeGlide(null)
  window.clearTimeout(sheenTimer)
}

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

onMounted(() => void runSearch())
onUnmounted(() => {
  window.clearTimeout(debounce)
  window.clearTimeout(disarmTimer)
  window.clearTimeout(sheenTimer)
  cancelAnimationFrame(glowFrame)
  sheen?.cancel()
})

/** Search again (after a turn is saved), keeping what is typed in the box. */
function refresh() {
  window.clearTimeout(debounce)
  debounce = window.setTimeout(runSearch, 120)
}
defineExpose({ refresh })

// Delete takes two clicks: the first arms the row's button (it turns red and says so),
// a second within DISARM_MS deletes. Nothing asks in a dialog.
const DISARM_MS = 3000
const armed = ref<string | null>(null)
let disarmTimer: number | undefined

async function remove(conv: string) {
  if (armed.value !== conv) {
    armed.value = conv
    window.clearTimeout(disarmTimer)
    disarmTimer = window.setTimeout(() => (armed.value = null), DISARM_MS)
    return
  }
  armed.value = null
  window.clearTimeout(disarmTimer)
  const res = await callApi('delete_history', conv)
  if (!res?.ok) return
  rows.value = rows.value.filter((r) => r.conv !== conv)
  emit('deleted', conv)
}

async function exportRow(row: HistoryRow) {
  const turns: HistoryTurn[] = (await callApi('get_conversation', row.conv)) ?? []
  if (turns.length) emit('export', row.title || turns[0].user || '對話', turns)
}

const timeFmt = new Intl.DateTimeFormat('zh-TW', { hour: '2-digit', minute: '2-digit', hour12: false })

const presetIconMap = computed(() => {
  const m = new Map<string, string>()
  for (const p of props.presets) m.set(p.id, p.icon || 'message-circle')
  return m
})

/** Rows by day, newest first: 今天, 昨天, 過去 7 天, then one group per month. */
const groups = computed(() => {
  const out: { label: string; rows: Array<HistoryRow & { timeLabel: string; iconName: string }> }[] = []
  const start = new Date()
  start.setHours(0, 0, 0, 0)
  const today = start.getTime()
  const day = 86_400_000
  const icons = presetIconMap.value
  for (const row of rows.value) {
    const d = new Date(row.ts)
    const label =
      row.ts >= today
        ? '今天'
        : row.ts >= today - day
          ? '昨天'
          : row.ts >= today - 7 * day
            ? '過去 7 天'
            : d.getFullYear() === start.getFullYear()
              ? `${d.getMonth() + 1} 月`
              : `${d.getFullYear()} 年 ${d.getMonth() + 1} 月`
    const item = {
      ...row,
      timeLabel: row.ts >= today ? timeFmt.format(d) : `${d.getMonth() + 1}/${d.getDate()}`,
      iconName: icons.get(row.preset) || 'message-circle',
    }
    const last = out[out.length - 1]
    if (last?.label === label) last.rows.push(item)
    else out.push({ label, rows: [item] })
  }
  return out
})

const isActive = (row: HistoryRow) => row.conv === props.activeConv

/** ↑ / ↓ walk the rows (from the search box or row buttons too); Enter opens the focused one. */
function handleListKeys(e: KeyboardEvent) {
  if (e.key !== 'ArrowDown' && e.key !== 'ArrowUp') return
  const list = [...(listEl.value?.querySelectorAll<HTMLElement>('.hp-row') ?? [])]
  if (!list.length) return
  e.preventDefault()
  const active = document.activeElement as HTMLElement | null
  const activeRow = active?.closest<HTMLElement>('.hp-row') ?? null
  const at = activeRow ? list.indexOf(activeRow) : -1
  const next =
    at < 0 ? (e.key === 'ArrowDown' ? 0 : list.length - 1) : at + (e.key === 'ArrowDown' ? 1 : -1)
  if (next < 0) {
    searchEl.value?.focus()
    return
  }
  list[Math.min(next, list.length - 1)].focus()
}
</script>

<template>
  <div class="history-panel" role="navigation" aria-label="對話紀錄" @keydown="handleListKeys">
    <div class="hp-head">
      <span class="hp-heading">對話紀錄</span>
      <button type="button" class="hp-head-btn" title="新對話 (Ctrl + L)" @click="emit('new')">
        <SquarePen :size="15" />
      </button>
    </div>
    <div class="hp-search">
      <Search :size="13" class="hp-search-icon" />
      <input
        ref="searchEl"
        v-model="query"
        type="text"
        placeholder="搜尋紀錄"
        aria-label="搜尋對話紀錄"
        spellcheck="false"
      />
    </div>
    <div ref="listEl" class="hp-list qc-edge-fade" @mouseleave="leaveList" @pointermove="trackGlow">
      <span
        class="qc-glide hp-glide"
        :class="{ off: !glide.on }"
        :style="glideStyle(glide)"
        aria-hidden="true"
      >
        <span ref="glowEl" class="hp-glow" />
        <span ref="sheenEl" class="hp-sheen" />
      </span>
      <div v-if="!rows.length" class="hp-empty">
        {{ loading ? '搜尋中…' : query ? '找不到符合的對話' : '還沒有對話紀錄' }}
      </div>
      <template v-for="group in groups" :key="group.label">
        <div class="hp-group">{{ group.label }}</div>
        <div
          v-for="row in group.rows"
          :key="row.conv"
          class="hp-row"
          :class="{ active: isActive(row), armed: armed === row.conv }"
          role="button"
          tabindex="0"
          :aria-current="isActive(row) ? 'true' : undefined"
          @mouseenter="hoverRow"
          @click="emit('open', row.conv, row.preset)"
          @keydown.enter.self.prevent="emit('open', row.conv, row.preset)"
        >
          <span class="hp-row-icon" :title="row.presetName || row.preset">
            <PresetIcon :name="row.iconName" :size="13" />
          </span>
          <span class="hp-title">{{ row.title }}</span>
          <span class="hp-time">{{ row.timeLabel }}</span>
          <span class="hp-actions">
            <button
              type="button"
              class="hp-icon-btn"
              title="匯出 Markdown"
              aria-label="把這段對話匯出成 Markdown 檔"
              @click.stop="exportRow(row)"
            >
              <Download :size="13" />
            </button>
            <button
              type="button"
              class="hp-icon-btn danger"
              :class="{ armed: armed === row.conv }"
              :title="armed === row.conv ? '再按一次刪除' : '刪除'"
              :aria-label="armed === row.conv ? '再按一次刪除這段對話紀錄' : '刪除這段對話紀錄'"
              @click.stop="remove(row.conv)"
            >
              <Check v-if="armed === row.conv" :size="13" />
              <Trash2 v-else :size="13" />
            </button>
          </span>
        </div>
      </template>
    </div>
  </div>
</template>

<style scoped>
.history-panel {
  /* Fills the sidebar it lives in (App.vue .history-sidebar). */
  flex: 1 1 auto;
  min-height: 0;
  width: 100%;
  display: flex;
  flex-direction: column;
  gap: 8px;
}

/* As tall as the title bar beside it, carrying its line on (App.vue moves the window
   from here). */
.hp-head {
  display: flex;
  align-items: center;
  gap: 2px;
  flex-shrink: 0;
  height: 46px;
  margin: 0 -8px 8px;
  padding: 0 9px 0 14px;
  border-bottom: 1px solid var(--border-subtle);
  user-select: none;
}

.hp-heading {
  flex: 1;
  min-width: 0;
  font-size: 13px;
  font-weight: 600;
  color: var(--text-secondary);
  white-space: nowrap;
}

.hp-head-btn {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 28px;
  height: 28px;
  border: none;
  border-radius: 7px;
  background: transparent;
  color: var(--text-muted);
  cursor: pointer;
  flex-shrink: 0;
  transition:
    background var(--dur-fast) ease,
    color var(--dur-fast) ease;
}

.hp-head-btn:hover {
  background: var(--bg-hover);
  color: var(--text-primary);
}

.hp-search {
  position: relative;
  flex-shrink: 0;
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
  border: 1px solid transparent;
  background: var(--bg-hover);
  color: var(--text-primary);
  font-size: 12.5px;
  outline: none;
  transition:
    background var(--dur-fast) ease,
    border-color var(--dur-fast) ease;
}

.hp-search input:focus {
  border-color: var(--skin-accent);
  background: var(--bg-surface);
}

.hp-list {
  position: relative;
  isolation: isolate;
  overflow-y: auto;
  scrollbar-gutter: stable;
  min-height: 0;
  flex: 1;
  margin: 0 -4px;
  padding: 0 4px 4px;
}

/* The app's slim scrollbar (main.css), shown only while the pointer is over the list.
   Not scrollbar-width / scrollbar-color: setting those swaps in Windows' own bar, arrows
   and all. */
.hp-list:not(:hover)::-webkit-scrollbar-thumb {
  background: transparent;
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

.hp-group {
  padding: 12px 8px 4px;
  font-size: 11px;
  font-weight: 600;
  color: var(--text-muted);
  white-space: nowrap;
}

.hp-group:first-of-type {
  padding-top: 2px;
}

.hp-row {
  position: relative;
  display: flex;
  align-items: center;
  gap: 8px;
  height: 32px;
  padding: 0 8px;
  border-radius: 8px;
  cursor: pointer;
}

.hp-row:hover,
.hp-row:focus-visible {
  background: var(--bg-hover);
  outline: none;
}

html[data-motion='full'] .hp-row:hover:not(:focus-visible):not(.active) {
  background: transparent;
}

/* The gliding highlight (full motion only, like .qc-glide itself): a faint accent ring,
   the light that follows the pointer, and the sheen, both clipped to it. */
.hp-glide {
  overflow: hidden;
  box-shadow:
    var(--specular),
    inset 0 0 0 1px color-mix(in oklab, var(--skin-accent) 16%, transparent);
}

.hp-glow {
  position: absolute;
  top: 50%;
  left: -90px;
  width: 180px;
  height: 72px;
  margin-top: -36px;
  background: radial-gradient(
    closest-side,
    color-mix(in oklab, var(--skin-accent) 40%, transparent),
    transparent
  );
  transition: transform var(--dur-fast) var(--ease-out);
  pointer-events: none;
}

.hp-sheen {
  position: absolute;
  inset: 0;
  transform: translateX(-100%);
  background: linear-gradient(
    105deg,
    transparent 30%,
    color-mix(in srgb, var(--sheen) 30%, transparent) 50%,
    transparent 70%
  );
  pointer-events: none;
}

/* The row under the pointer: its icon takes the accent with a small spring, its title
   leans in. */
html[data-motion='full'] .hp-row-icon,
html[data-motion='full'] .hp-title {
  transition:
    transform var(--dur-spring) var(--spring),
    color var(--dur-fast) ease-out;
}

html[data-motion='full'] .hp-row:hover:not(.active) .hp-row-icon {
  color: var(--skin-accent);
  transform: scale(1.14) rotate(-8deg);
}

html[data-motion='full'] .hp-row:hover:not(.active) .hp-title {
  transform: translateX(2px);
}

.hp-row.active {
  background: var(--bg-active);
}

.hp-row-icon {
  display: inline-flex;
  flex-shrink: 0;
  color: var(--text-muted);
}

.hp-row.active .hp-row-icon {
  color: var(--skin-accent);
}

.hp-title {
  flex: 1;
  min-width: 0;
  font-size: 12.5px;
  color: var(--text-secondary);
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.hp-row:hover .hp-title,
.hp-row.active .hp-title {
  color: var(--text-primary);
}

.hp-row.active .hp-title {
  font-weight: 600;
}

.hp-time {
  font-family: var(--font-mono);
  font-size: 10.5px;
  color: var(--text-muted);
  white-space: nowrap;
  flex-shrink: 0;
}

.hp-row.active .hp-time {
  color: var(--text-secondary);
}

/* Export and delete take the time's place on the row under the pointer or the keyboard
   (and stay while a delete waits for its second click). */
.hp-actions {
  display: none;
  gap: 1px;
  flex-shrink: 0;
  margin-right: -4px;
}

.hp-row:hover .hp-actions,
.hp-row:focus-within .hp-actions,
.hp-row.armed .hp-actions {
  display: inline-flex;
}

.hp-row:hover .hp-time,
.hp-row:focus-within .hp-time,
.hp-row.armed .hp-time {
  display: none;
}

.hp-icon-btn {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 24px;
  height: 24px;
  border: none;
  border-radius: 6px;
  background: transparent;
  color: var(--text-muted);
  cursor: pointer;
  flex-shrink: 0;
}

.hp-icon-btn:hover {
  color: var(--text-primary);
  background: var(--bg-hover);
}

.hp-icon-btn.danger:hover,
.hp-icon-btn.armed {
  color: var(--danger);
  background: var(--danger-soft);
}
</style>
