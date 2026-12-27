<script setup lang="ts">
import { onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { AppWindow } from 'lucide-vue-next'
import type { WindowInfo } from '../types'
import { glideStyle, useGlide } from '../composables/useGlide'
import type { SwitchMode } from '../composables/useWindowSwitcher'
import { splitByRanges, type RankedWindow } from '../utils/windowMatch'

const props = defineProps<{
  entries: RankedWindow<WindowInfo>[]
  activeIdx: number
  loading: boolean
  query: string
  /** whether there is a reply for Ctrl+Enter to paste */
  canPaste: boolean
  /** The chat area the panel opens over: the panel never grows taller than it. */
  bound?: HTMLElement | null
}>()

const MAX_PANEL_PX = 360

const emit = defineEmits<{
  (e: 'hover', idx: number): void
  (e: 'pick', idx: number, mode: SwitchMode): void
}>()

const listRef = ref<HTMLElement | null>(null)
// The sliding background behind the active row (full motion only).
const { glide, place: placeGlide } = useGlide(listRef)
let lastPointer = { x: -1, y: -1 }

const exeLabel = (exe: string) => exe.replace(/\.exe$/i, '')

function onMouseMove(idx: number, e: MouseEvent) {
  // Scrolling under a resting pointer fires mousemove too: only a real move selects.
  if (e.clientX === lastPointer.x && e.clientY === lastPointer.y) return
  lastPointer = { x: e.clientX, y: e.clientY }
  if (idx !== props.activeIdx) emit('hover', idx)
}

function onPick(idx: number, e: MouseEvent) {
  if (e.button !== 0) return
  emit('pick', idx, e.ctrlKey ? 'paste' : e.shiftKey ? 'move-here' : 'switch')
}

function syncActiveRow() {
  const list = listRef.value
  const row = list?.querySelector<HTMLElement>('.ws-row.active')
  placeGlide(row)
  if (!list || !row) return
  // offsetTop / offsetHeight share the list's own (zoomed) layout space.
  const top = list.scrollTop
  if (row.offsetTop < top + 4) {
    list.scrollTop = Math.max(0, row.offsetTop - 5)
  } else if (row.offsetTop + row.offsetHeight > top + list.clientHeight - 4) {
    list.scrollTop = row.offsetTop + row.offsetHeight - list.clientHeight + 5
  }
}

watch(
  () => [props.activeIdx, props.entries.map((e) => e.win.hwnd).join(',')],
  syncActiveRow,
  { flush: 'post' }
)

// The chat area's offsetHeight is in the same zoomed CSS pixels as the panel, so this
// holds at every UI zoom (a vh cap would not: it ignores the zoom on <html>).
const maxHeight = ref(0)
let boundObserver: ResizeObserver | null = null

function fitHeight() {
  const h = props.bound?.offsetHeight ?? 0
  maxHeight.value = h > 0 ? Math.max(96, Math.min(MAX_PANEL_PX, h - 8)) : 0
}

onMounted(() => {
  fitHeight()
  syncActiveRow()
  // Only while the panel is up: window resize, zoom, a taller composer.
  if (props.bound && typeof ResizeObserver !== 'undefined') {
    boundObserver = new ResizeObserver(fitHeight)
    boundObserver.observe(props.bound)
  }
})

onBeforeUnmount(() => boundObserver?.disconnect())
</script>

<template>
  <div
    class="ws-panel qc-pop-in-up"
    role="dialog"
    aria-label="切換視窗"
    :style="maxHeight ? { maxHeight: `${maxHeight}px` } : undefined"
  >
    <div ref="listRef" class="ws-list qc-edge-fade" role="listbox">
      <span
        class="qc-glide"
        :class="{ off: !glide.on }"
        :style="glideStyle(glide)"
        aria-hidden="true"
      />
      <button
        v-for="(entry, idx) in entries"
        :key="entry.win.hwnd"
        type="button"
        class="ws-row"
        :class="{ active: idx === activeIdx }"
        role="option"
        :aria-selected="idx === activeIdx"
        @mousemove="onMouseMove(idx, $event)"
        @mousedown.prevent="onPick(idx, $event)"
      >
        <span class="ws-icon">
          <img v-if="entry.win.icon" :src="entry.win.icon" alt="" draggable="false" />
          <AppWindow v-else :size="14" />
        </span>
        <span class="ws-title" :title="entry.win.title">
          <template v-for="(seg, si) in splitByRanges(entry.win.title, entry.titleRanges)" :key="si">
            <mark v-if="seg.hit" class="ws-hit">{{ seg.text }}</mark>
            <template v-else>{{ seg.text }}</template>
          </template>
        </span>
        <span class="ws-chip exe" :class="{ hit: entry.exeHit }">{{ exeLabel(entry.win.exe) }}</span>
        <span v-if="entry.win.current" class="ws-chip" title="上一個視窗">原視窗</span>
        <span v-if="entry.win.minimized" class="ws-chip">已最小化</span>
        <span
          v-if="entry.win.otherMonitor"
          class="ws-chip"
          title="拉到這個螢幕 (Shift + Enter)"
        >另一個螢幕</span>
        <span
          v-if="entry.win.elevated"
          class="ws-chip warn"
          title="系統管理員視窗：無法貼上或搬移"
        >管理員</span>
        <span class="kbd ws-num" :class="{ blank: idx >= 9 }">{{ idx < 9 ? idx + 1 : '' }}</span>
      </button>
      <div v-if="!entries.length" class="ws-empty">
        <template v-if="loading">讀取視窗中…</template>
        <template v-else-if="query.trim()">沒有符合「{{ query.trim() }}」的視窗</template>
        <template v-else>沒有其他開著的視窗</template>
      </div>
    </div>
    <div class="ws-footer">
      <span class="ws-hint"><span class="kbd">↵</span>切換</span>
      <span class="ws-hint" :class="{ dim: !canPaste }" :title="canPaste ? '' : '目前沒有回覆可貼上'">
        <span class="kbd">Ctrl</span><span class="kbd">↵</span>切過去並貼上
      </span>
      <span class="ws-hint"><span class="kbd">Shift</span><span class="kbd">↵</span>拉到這個螢幕</span>
      <span class="ws-hint"><span class="kbd">Alt</span><span class="kbd">1–9</span>直選</span>
    </div>
  </div>
</template>

<style scoped>
.ws-panel {
  position: absolute;
  bottom: calc(100% + 2px);
  left: 14px;
  right: 14px;
  display: flex;
  flex-direction: column;
  max-height: 360px; /* fitHeight() lowers it to the chat area's height */
  border-radius: 10px;
  background: var(--bg-popover);
  background-image: var(--grain);
  border: 1px solid var(--border-subtle);
  box-shadow: var(--shadow-popover), var(--specular);
  z-index: 25;
  overflow: hidden;
}

.ws-list {
  position: relative;
  isolation: isolate;
  flex: 1;
  min-height: 0;
  overflow-y: auto;
  scrollbar-gutter: stable;
  display: flex;
  flex-direction: column;
  gap: 2px;
  padding: 5px;
}

.ws-row {
  width: 100%;
  display: flex;
  align-items: center;
  gap: 8px;
  padding: 6px 9px;
  border: none;
  border-radius: 7px;
  background: transparent;
  color: var(--text-secondary);
  font-size: 12.5px;
  text-align: left;
  cursor: pointer;
  transition: background var(--dur-fast) ease;
  flex-shrink: 0;
}

.ws-row.active {
  background: var(--bg-active);
  color: var(--text-primary);
}

html[data-motion='full'] .ws-row.active {
  background: transparent;
}

.ws-icon {
  width: 20px;
  height: 20px;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  flex-shrink: 0;
  color: var(--text-muted);
}

.ws-icon img {
  width: 18px;
  height: 18px;
  object-fit: contain;
}

.ws-title {
  flex: 1;
  min-width: 0;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.ws-hit {
  background: transparent;
  color: var(--skin-accent);
  font-weight: 600;
}

.ws-chip {
  white-space: nowrap;
  flex-shrink: 0;
  padding: 1px 6px;
  border-radius: 5px;
  border: 1px solid var(--border-subtle);
  font-size: 10.5px;
  line-height: 15px;
  color: var(--text-muted);
}

.ws-chip.exe {
  border-color: transparent;
  background: var(--bg-hover);
  color: var(--text-secondary);
  font-family: var(--font-mono);
}

.ws-row.active .ws-chip:not(.warn, .hit) {
  color: var(--text-secondary);
}

/* These have a fill of their own on the lit row. */
.ws-row.active .ws-chip.exe:not(.hit),
.ws-row.active .kbd {
  color: var(--text-primary);
}

.ws-chip.exe.hit {
  color: var(--skin-accent);
}

.ws-chip.warn {
  border-color: color-mix(in srgb, var(--warning) 45%, transparent);
  color: var(--warning);
}

.ws-num {
  flex-shrink: 0;
  min-width: 19px;
}

.ws-num.blank {
  visibility: hidden;
}

.ws-empty {
  padding: 14px 10px;
  text-align: center;
  font-size: 12px;
  color: var(--text-muted);
}

.ws-footer {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 4px 12px;
  padding: 6px 11px;
  border-top: 1px solid var(--border-subtle);
  font-size: 11px;
  color: var(--text-muted);
  flex-shrink: 0;
}

.ws-hint {
  display: inline-flex;
  align-items: center;
  gap: 3px;
  white-space: nowrap;
  flex-shrink: 0;
}

.ws-hint .kbd {
  margin-right: 1px;
}

.ws-hint.dim {
  opacity: 0.5;
}
</style>
