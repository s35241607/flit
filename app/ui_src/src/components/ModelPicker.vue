<script setup lang="ts">
import { computed, nextTick, onMounted, onUnmounted, ref, watch } from 'vue'
import { Check, ChevronDown, KeyRound, RefreshCw, RotateCcw } from 'lucide-vue-next'
import { effortLabel, useModelFamilies, type ModelFamily } from '../composables/useModelFamilies'
import { glideStyle, useGlide } from '../composables/useGlide'
import { ENGINE_LABELS, engineOfModel, type ModelEngine, type ModelOption, type QuotaGroup } from '../types'
import {
  agyGroups,
  bucketLabel,
  groupPercent,
  quotaBadge,
  quotaFor,
  quotaTone,
  shortReset,
} from '../utils/quota'

/**
 * Proposal F (Refined) — Shared Model Picker for topbar & Settings:
 * - Brand-logo engine tabs (Antigravity / Claude / Codex / API)
 * - Full quota breakdown visible by default (collapsible via chevron or Q)
 * - Compact, icon-free model rows with inline interactive effort dots
 * - Zero horizontal jitter during ←/→ effort switching
 */
const props = withDefaults(
  defineProps<{
    models: ModelOption[]
    /** Selected slug; "" = follow the default model (only with `followDefault`). */
    modelValue: string
    quotaGroups: QuotaGroup[]
    /** Official installed app icons keyed by tab id ('agy' | 'claude' | 'codex'). */
    engineIcons?: Record<string, string>
    /** Default model slug; when set, a "follow default" row is offered. */
    followDefault?: string
    refreshable?: boolean
    refreshing?: boolean
  }>(),
  { followDefault: undefined, refreshable: false, refreshing: false }
)

const emit = defineEmits<{
  (e: 'select', slug: string, keepOpen: boolean): void
  (e: 'close'): void
  (e: 'refresh'): void
}>()

interface EngineTab {
  id: 'agy' | 'claude' | 'codex' | 'api'
  label: string
  engines: ModelEngine[]
}

const TABS: EngineTab[] = [
  { id: 'agy', label: 'Antigravity', engines: ['agy'] },
  { id: 'claude', label: 'Claude', engines: ['claude-code'] },
  { id: 'codex', label: 'Codex', engines: ['codex'] },
  { id: 'api', label: 'API', engines: ['gemini-api', 'claude-api'] },
]

const effectiveSlug = computed(() => props.modelValue || props.followDefault || '')
const models = computed(() => props.models)
const { families, activeFamily, activeEffort, familyOf, effortOf } =
  useModelFamilies(models, effectiveSlug)
const following = computed(() => props.followDefault !== undefined && !props.modelValue)

// API stays without models: its list needs a key, and the empty tab says where to put it.
const tabs = computed(() =>
  TABS.filter((t) => t.id === 'api' || families.value.some((f) => t.engines.includes(f.engine)))
)
const tabOf = (engine: ModelEngine): EngineTab['id'] =>
  TABS.find((t) => t.engines.includes(engine))?.id ?? 'agy'
const tabId = ref<EngineTab['id']>(tabOf(activeFamily.value?.engine ?? engineOfModel(effectiveSlug.value)))
const tab = computed(() => tabs.value.find((t) => t.id === tabId.value) ?? tabs.value[0])

const listRef = ref<HTMLElement | null>(null)
const rowEls = new Map<string, HTMLElement>()
const quotaExpanded = ref(true)
const hoveredDot = ref<{ key: string; effort: string } | null>(null)

function setRowEl(key: string, el: unknown) {
  if (el instanceof HTMLElement) rowEls.set(key, el)
  else rowEls.delete(key)
}

// Full motion: the highlighted row's background glides from row to row (main.css .qc-glide).
const { glide, place: placeGlide } = useGlide(listRef)

// ---- quota -----------------------------------------------------------------
interface QuotaSection {
  key: string
  title: string
  group: QuotaGroup | null
}

const quotaSections = computed<QuotaSection[]>(() => {
  if (!tab.value) return []
  const out: QuotaSection[] = []
  for (const engine of tab.value.engines) {
    if (tab.value.id !== 'api' && !families.value.some((f) => f.engine === engine)) continue
    if (engine === 'agy') {
      const groups = agyGroups(props.quotaGroups)
      if (!groups.length) out.push({ key: 'agy', title: 'Antigravity', group: null })
      for (const g of groups) {
        const pool = g.name.replace(/\s*Models?$/i, '').replace(/\s+and\s+/i, ' / ')
        out.push({ key: `agy:${g.name}`, title: pool, group: g })
      }
    } else {
      out.push({
        key: engine,
        title: ENGINE_LABELS[engine],
        group: quotaFor(props.quotaGroups, engine),
      })
    }
  }
  return out
})

const tabQuotaSummary = computed<{
  pct: number | null
  text: string
  color: string
  disconnected: boolean
}>(() => {
  const groups = quotaSections.value.map((s) => s.group).filter((g): g is QuotaGroup => Boolean(g))
  if (!groups.length) {
    return { pct: null, text: '讀取中…', color: 'var(--text-muted)', disconnected: false }
  }
  if (groups.every((g) => g.status === 'disconnected')) {
    return { pct: null, text: '未連接', color: 'var(--danger)', disconnected: true }
  }
  if (groups.every((g) => g.status === 'payg' || g.status === 'disconnected')) {
    return { pct: null, text: '按用量', color: 'var(--text-muted)', disconnected: false }
  }
  const pcts = groups
    .filter((g) => g.status !== 'disconnected')
    .map(groupPercent)
    .filter((p): p is number => p != null)
  if (pcts.length) {
    const min = Math.min(...pcts)
    return { pct: min, text: `${min}%`, color: quotaTone(min), disconnected: false }
  }
  return { pct: null, text: '已連接', color: 'var(--skin-accent)', disconnected: false }
})

const BUCKET_ORDER = ['5h', 'weekly', 'monthly']
function sortedBuckets(g: QuotaGroup) {
  return [...g.buckets].sort(
    (a, b) =>
      ((BUCKET_ORDER.indexOf(a.window) + 9) % 9) - ((BUCKET_ORDER.indexOf(b.window) + 9) % 9)
  )
}

function pctColor(p: number | null): string {
  return p != null && p <= 50 ? quotaTone(p) : 'var(--text-primary)'
}

function sectionBadge(s: QuotaSection) {
  const b = quotaBadge(s.group)
  return b.text === '已連接' ? null : b
}

function tabOff(t: EngineTab): boolean {
  const groups = t.engines.flatMap((e) =>
    e === 'agy' ? agyGroups(props.quotaGroups) : [quotaFor(props.quotaGroups, e)]
  )
  const known = groups.filter((g): g is QuotaGroup => Boolean(g))
  return known.length > 0 && known.every((g) => g.status === 'disconnected')
}

function sectionNote(s: QuotaSection): string {
  const g = s.group
  if (!g || !g.description) return ''
  if (g.engine === undefined || g.engine === 'agy') return ''
  return g.description
}

// ---- model rows ------------------------------------------------------------
const AGY_POOLS: { name: string; test: RegExp }[] = [
  { name: 'Gemini', test: /^gemini/i },
  { name: 'Claude / GPT', test: /^(claude|gpt)/i },
  { name: 'Orchestrator', test: /^orchestrator/i },
]

const listGroups = computed(() => {
  if (!tab.value) return []
  const out: { key: string; name: string; families: ModelFamily[] }[] = []
  for (const engine of tab.value.engines) {
    const fams = families.value.filter((f) => f.engine === engine)
    if (!fams.length) continue
    if (engine !== 'agy') {
      out.push({ key: engine, name: ENGINE_LABELS[engine], families: fams })
      continue
    }
    const rest = [...fams]
    for (const pool of AGY_POOLS) {
      const hit = rest.filter((f) => pool.test.test(f.label))
      if (hit.length) out.push({ key: `agy:${pool.name}`, name: pool.name, families: hit })
      for (const f of hit) rest.splice(rest.indexOf(f), 1)
    }
    if (rest.length) out.push({ key: 'agy:other', name: '其他', families: rest })
  }
  return out
})

const visibleFamilies = computed<ModelFamily[]>(() =>
  listGroups.value.flatMap((g) => g.families)
)
const familyIndexMap = computed(() => {
  const map = new Map<string, number>()
  visibleFamilies.value.forEach((f, i) => map.set(f.key, i + 1))
  return map
})
const showSubheads = computed(() => listGroups.value.length > 1)

// Keyboard highlight (guarded against stationary pointer hijacking)
const highlightedKey = ref('')
let lastPointer = { x: -1, y: -1 }

function syncHighlightToTab() {
  const list = visibleFamilies.value
  if (!list.length) {
    highlightedKey.value = ''
    return
  }
  if (!following.value && activeFamily.value && list.some((f) => f.key === activeFamily.value!.key)) {
    highlightedKey.value = activeFamily.value.key
  } else {
    highlightedKey.value = list[0].key
  }
}

watch(
  [tabId, visibleFamilies],
  () => {
    hoveredDot.value = null
    syncHighlightToTab()
    nextTick(() => {
      if (listRef.value) listRef.value.scrollTop = 0
      scrollHighlightedIntoView()
    })
  },
  { immediate: true }
)

function scrollHighlightedIntoView() {
  const container = listRef.value
  const row = highlightedKey.value ? rowEls.get(highlightedKey.value) : null
  if (!container || !row) return
  const top = row.offsetTop
  const bottom = top + row.offsetHeight
  if (top < container.scrollTop + 4) {
    container.scrollTop = Math.max(0, top - 6)
  } else if (bottom > container.scrollTop + container.clientHeight - 4) {
    container.scrollTop = bottom - container.clientHeight + 6
  }
}

function syncGlide() {
  placeGlide(highlightedKey.value ? rowEls.get(highlightedKey.value) : null)
}

watch([highlightedKey, visibleFamilies], syncGlide, { flush: 'post' })
onMounted(syncGlide)

function handleRowMouseMove(key: string, e: MouseEvent) {
  if (Math.abs(e.clientX - lastPointer.x) < 2 && Math.abs(e.clientY - lastPointer.y) < 2) return
  lastPointer = { x: e.clientX, y: e.clientY }
  highlightedKey.value = key
}

function isCurrent(f: ModelFamily): boolean {
  return !following.value && activeFamily.value?.key === f.key
}

function isHighlighted(f: ModelFamily): boolean {
  return highlightedKey.value === f.key
}

function showEffortDots(f: ModelFamily): boolean {
  return f.options.length > 1 && (isCurrent(f) || isHighlighted(f))
}

function displayedEffort(f: ModelFamily): string {
  if (hoveredDot.value?.key === f.key) return hoveredDot.value.effort
  if (isCurrent(f) && activeEffort.value) return activeEffort.value
  if (activeEffort.value && f.options.some((o) => o.effort === activeEffort.value)) {
    return activeEffort.value
  }
  return f.defaultEffort || f.options[0]?.effort || ''
}

function effortIndex(f: ModelFamily): number {
  const eff = displayedEffort(f)
  const idx = f.options.findIndex((o) => o.effort === eff)
  return idx >= 0 ? idx : 0
}

const defaultLabel = computed(() => {
  const slug = props.followDefault || ''
  const fam = familyOf(slug)
  if (!fam) return slug
  const eff = effortOf(slug)
  return eff ? `${fam.label} · ${effortLabel(eff)}` : fam.label
})

function preferredOption(f: ModelFamily) {
  return (
    (activeEffort.value && f.options.find((o) => o.effort === activeEffort.value)) ||
    f.options.find((o) => o.effort === f.defaultEffort) ||
    f.options[0]
  )
}

function pickFollowDefault() {
  emit('select', '', false)
}

function pickEffort(slug: string, keepOpen = false) {
  hoveredDot.value = null
  emit('select', slug, keepOpen)
}

function pickFamily(f: ModelFamily, closeAfter = false) {
  if (isCurrent(f)) {
    emit('close')
    return
  }
  if (f.options.length <= 1) {
    emit('select', f.options[0]?.slug ?? f.key, false)
    return
  }
  const opt = preferredOption(f)
  if (opt) emit('select', opt.slug, !closeAfter)
}

// ---- Keyboard navigation (when picker is mounted/open) ---------------------
function onKeydown(e: KeyboardEvent) {
  if (e.isComposing) return
  if (e.ctrlKey || e.altKey || e.metaKey) return

  const list = visibleFamilies.value

  if (e.key === 'Tab') {
    if (tabs.value.length > 1) {
      e.preventDefault()
      e.stopImmediatePropagation()
      const idx = tabs.value.findIndex((t) => t.id === tab.value?.id)
      const delta = e.shiftKey ? -1 : 1
      const next = tabs.value[(idx + delta + tabs.value.length) % tabs.value.length]
      if (next) tabId.value = next.id
    }
    return
  }

  if (e.key === 'ArrowDown' || e.key === 'ArrowUp') {
    if (!list.length) return
    e.preventDefault()
    e.stopImmediatePropagation()
    const idx = list.findIndex((f) => f.key === highlightedKey.value)
    const delta = e.key === 'ArrowDown' ? 1 : -1
    const nextIdx = idx < 0 ? 0 : (idx + delta + list.length) % list.length
    highlightedKey.value = list[nextIdx].key
    hoveredDot.value = null
    nextTick(scrollHighlightedIntoView)
    return
  }

  if (e.key === 'ArrowLeft' || e.key === 'ArrowRight') {
    const fam = list.find((f) => f.key === highlightedKey.value)
    if (!fam || fam.options.length <= 1) return
    e.preventDefault()
    e.stopImmediatePropagation()
    const cur = effortIndex(fam)
    const nextIdx = Math.max(0, Math.min(fam.options.length - 1, cur + (e.key === 'ArrowRight' ? 1 : -1)))
    const opt = fam.options[nextIdx]
    if (opt) {
      pickEffort(opt.slug, true)
    }
    return
  }

  if (e.key === 'Enter') {
    const fam = list.find((f) => f.key === highlightedKey.value)
    if (!fam) return
    e.preventDefault()
    e.stopImmediatePropagation()
    if (isCurrent(fam)) {
      emit('close')
    } else {
      pickFamily(fam, true)
    }
    return
  }

  if (!e.shiftKey && /^[1-9]$/.test(e.key)) {
    const idx = parseInt(e.key, 10) - 1
    const fam = list[idx]
    if (!fam) return
    e.preventDefault()
    e.stopImmediatePropagation()
    highlightedKey.value = fam.key
    hoveredDot.value = null
    nextTick(scrollHighlightedIntoView)
    pickFamily(fam)
    return
  }

  if (e.key.toLowerCase() === 'q' && !e.shiftKey) {
    e.preventDefault()
    e.stopImmediatePropagation()
    quotaExpanded.value = !quotaExpanded.value
  }
}

onMounted(() => {
  window.addEventListener('keydown', onKeydown, true)
  nextTick(scrollHighlightedIntoView)
})

onUnmounted(() => {
  window.removeEventListener('keydown', onKeydown, true)
})
</script>

<template>
  <div class="mp" @click.stop>
    <!-- Compact Header: Brand-Logo Engine Tabs + Refresh & Quota Toggle -->
    <div class="mp-header">
      <div class="mp-tabs" role="tablist">
        <button
          v-for="t in tabs"
          :key="t.id"
          type="button"
          role="tab"
          class="mp-tab"
          :class="{ active: tab?.id === t.id }"
          :aria-selected="tab?.id === t.id"
          @click="tabId = t.id"
        >
          <!-- Official installed system app icon for Antigravity / Claude / Codex; Key icon for API -->
          <img
            v-if="t.id !== 'api' && engineIcons?.[t.id]"
            :src="engineIcons[t.id]"
            class="mp-sys-icon"
            alt=""
            aria-hidden="true"
          />
          <KeyRound v-else-if="t.id === 'api'" :size="12" class="mp-brand-logo" />

          <span>{{ t.label }}</span>
          <span v-if="tabOff(t)" class="mp-dot" title="未連接" />
        </button>
      </div>

      <div class="mp-header-right">
        <button
          v-if="!quotaExpanded"
          type="button"
          class="mp-quota-mini"
          :class="{ off: tabQuotaSummary.disconnected }"
          title="展開使用額度 (Q)"
          @click="quotaExpanded = true"
        >
          <span :style="{ color: tabQuotaSummary.color }">{{ tabQuotaSummary.text }}</span>
        </button>
        <button
          v-if="refreshable"
          type="button"
          class="mp-icon-btn"
          :disabled="refreshing"
          title="重新整理模型與額度"
          @click.stop="emit('refresh')"
        >
          <RefreshCw :size="11.5" :class="{ spin: refreshing }" />
        </button>
        <button
          type="button"
          class="mp-icon-btn mp-toggle-btn"
          :class="{ open: quotaExpanded }"
          :aria-expanded="quotaExpanded"
          :title="quotaExpanded ? '收合使用額度 (Q)' : '展開使用額度 (Q)'"
          @click="quotaExpanded = !quotaExpanded"
        >
          <ChevronDown :size="12.5" />
        </button>
      </div>
    </div>

    <!-- Default-Visible Compact Quota Panel -->
    <div v-if="quotaExpanded" class="mp-quota-panel">
      <div v-for="s in quotaSections" :key="s.key" class="mp-sec">
        <div class="mp-sec-head">
          <span class="mp-sec-title">{{ s.title }}</span>
          <span v-if="sectionBadge(s)" class="mp-badge" :class="sectionBadge(s)!.tone">
            {{ sectionBadge(s)!.text }}
          </span>
        </div>
        <template v-if="s.group && s.group.status !== 'disconnected'">
          <div v-for="b in sortedBuckets(s.group)" :key="b.id" class="mp-bar-row">
            <span class="mp-bar-label">{{ bucketLabel(b) }}</span>
            <span class="mp-track">
              <span
                class="mp-fill"
                :style="{ width: `${b.percent ?? 0}%`, background: quotaTone(b.percent) }"
              />
            </span>
            <span class="mp-bar-pct" :style="{ color: pctColor(b.percent) }">
              {{ b.percent ?? '--' }}%
            </span>
            <span class="mp-bar-reset">
              {{ b.resetTime ? shortReset(b.resetTime) : '未使用' }}
            </span>
          </div>
        </template>
        <div v-if="sectionNote(s)" class="mp-note">{{ sectionNote(s) }}</div>
      </div>
    </div>

    <!-- Optional Follow-Default Row (Settings Preset Editor) -->
    <div v-if="followDefault !== undefined" class="mp-follow-wrap">
      <button
        type="button"
        class="mp-follow"
        :class="{ selected: following }"
        @click="pickFollowDefault"
      >
        <RotateCcw :size="11.5" class="mp-follow-icon" />
        <span class="mp-follow-label">跟隨預設</span>
        <span class="mp-follow-target">{{ defaultLabel }}</span>
        <Check v-if="following" :size="13" class="mp-check" />
      </button>
    </div>

    <!-- Compact Icon-Free Single-Line Model List with Inline Effort Dots -->
    <div ref="listRef" class="mp-list qc-edge-fade" role="listbox">
      <span
        class="qc-glide mp-glide"
        :class="{ off: !glide.on }"
        :style="glideStyle(glide)"
        aria-hidden="true"
      />
      <template v-if="visibleFamilies.length">
        <template v-for="g in listGroups" :key="g.key">
          <div v-if="showSubheads" class="mp-subhead">{{ g.name }}</div>
          <div
            v-for="f in g.families"
            :key="f.key"
            :ref="(el) => setRowEl(f.key, el)"
            class="mp-row qc-row-in"
            :class="{
              selected: isCurrent(f),
              highlighted: isHighlighted(f) && !isCurrent(f),
            }"
            :style="{ '--i': (familyIndexMap.get(f.key) ?? 1) - 1 }"
            role="option"
            :aria-selected="isCurrent(f)"
            :title="f.description || f.label"
            @mousemove="handleRowMouseMove(f.key, $event)"
            @click="pickFamily(f)"
          >
            <span
              v-if="(familyIndexMap.get(f.key) ?? 0) >= 1 && (familyIndexMap.get(f.key) ?? 0) <= 9"
              class="mp-idx"
            >
              {{ familyIndexMap.get(f.key) }}
            </span>
            <span class="mp-row-name">{{ f.label }}</span>

            <!-- Inline Effort Strength Dots (fixed-width label prevents any horizontal shift) -->
            <div
              v-if="showEffortDots(f)"
              class="mp-effort-inline"
              @click.stop
              @mouseleave="hoveredDot = null"
            >
              <span class="mp-effort-text" :class="{ muted: !isCurrent(f) }">
                {{ effortLabel(displayedEffort(f)) }}
              </span>
              <div
                class="mp-dots"
                role="radiogroup"
                :aria-label="`${f.label} 思考強度`"
              >
                <button
                  v-for="(o, idx) in f.options"
                  :key="o.slug"
                  type="button"
                  role="radio"
                  class="mp-dot-btn"
                  :class="{
                    filled: idx <= effortIndex(f),
                    current: idx === effortIndex(f),
                    preview: !isCurrent(f),
                  }"
                  :aria-checked="isCurrent(f) && activeEffort === o.effort"
                  :title="`${f.label} · ${effortLabel(o.effort)}`"
                  @mouseenter="hoveredDot = { key: f.key, effort: o.effort }"
                  @click.stop="pickEffort(o.slug, false)"
                />
              </div>
            </div>

            <!-- Single-effort active model gets a clean check -->
            <Check v-else-if="isCurrent(f)" :size="13.5" class="mp-check" />
          </div>
        </template>
      </template>
      <div v-else class="mp-empty">
        {{ tab?.id === 'api' ? '到「設定 → 模型與金鑰」填入金鑰，就會列出可用的模型' : '尚無可用模型' }}
      </div>
    </div>

    <!-- Ultra-Slim Keyboard Shortcut Whisper Footer -->
    <div class="mp-footer">
      <span>1-9 / ↑↓ 選模型 · ←→ 調思考</span>
      <span class="mp-footer-mono">Tab 切引擎 · ↵ 確認</span>
    </div>
  </div>
</template>

<style scoped>
.mp {
  position: relative;
  width: var(--mp-width, 374px);
  max-height: var(--mp-max-height, 505px);
  display: flex;
  flex-direction: column;
  border-radius: 11px;
  background: var(--bg-popover);
  background-image: var(--grain);
  box-shadow: var(--shadow-popover), var(--specular);
  color: var(--text-secondary);
  font-family: var(--font-sans);
  font-size: 12.5px;
  line-height: 1.35;
  text-align: left;
  overflow: hidden;
  user-select: none;
  container-type: inline-size;
}

/* ---- Compact Header with Brand Logos ---- */
.mp-header {
  flex: none;
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 4px;
  padding: 7px 7px 7px 8px;
  border-bottom: 1px solid var(--border-subtle);
}

.mp-tabs {
  display: flex;
  align-items: center;
  gap: 2px;
  min-width: 0;
  overflow-x: auto;
  scrollbar-width: none;
}

.mp-tabs::-webkit-scrollbar {
  display: none;
}

.mp-tab {
  height: 26px;
  display: inline-flex;
  align-items: center;
  gap: 4px;
  padding: 0 7px;
  border: none;
  border-radius: 7px;
  background: transparent;
  color: var(--text-muted);
  font-size: 11.5px;
  font-weight: 500;
  white-space: nowrap;
  flex-shrink: 0;
  cursor: pointer;
  transition: background var(--dur-fast) ease, color var(--dur-fast) ease;
}

.mp-tab:hover {
  background: var(--bg-hover);
  color: var(--text-primary);
}

.mp-tab.active {
  background: var(--bg-active);
  color: var(--text-primary);
  font-weight: 600;
}

.mp-sys-icon {
  width: 14px;
  height: 14px;
  border-radius: 3px;
  object-fit: contain;
  flex-shrink: 0;
  opacity: 0.78;
  transition: opacity var(--dur-fast) ease;
}

.mp-tab:hover .mp-sys-icon,
.mp-tab.active .mp-sys-icon {
  opacity: 1;
}

.mp-brand-logo {
  flex-shrink: 0;
  opacity: 0.72;
  transition: opacity var(--dur-fast) ease, color var(--dur-fast) ease;
}

.mp-tab.active .mp-brand-logo {
  opacity: 1;
  color: var(--skin-accent);
}

.mp-dot {
  width: 4.5px;
  height: 4.5px;
  border-radius: 50%;
  background: var(--danger);
  flex-shrink: 0;
}

.mp-header-right {
  display: inline-flex;
  align-items: center;
  gap: 1px;
  flex-shrink: 0;
}

.mp-quota-mini {
  height: 22px;
  padding: 0 5px;
  border: none;
  border-radius: 6px;
  background: transparent;
  font-family: var(--font-mono);
  font-size: 10.5px;
  font-weight: 600;
  font-variant-numeric: tabular-nums;
  white-space: nowrap;
  flex-shrink: 0;
  cursor: pointer;
}

.mp-quota-mini.off {
  font-family: var(--font-sans);
}

.mp-quota-mini:hover {
  background: var(--bg-hover);
}

.mp-icon-btn {
  width: 22px;
  height: 22px;
  border: none;
  border-radius: 6px;
  background: transparent;
  color: var(--text-muted);
  display: inline-flex;
  align-items: center;
  justify-content: center;
  flex-shrink: 0;
  cursor: pointer;
  transition: background var(--dur-fast) ease, color var(--dur-fast) ease;
}

.mp-icon-btn:hover {
  background: var(--bg-hover);
  color: var(--text-primary);
}

.mp-toggle-btn svg {
  transition: transform var(--dur-fast) ease;
}

.mp-toggle-btn.open svg {
  transform: rotate(180deg);
}

/* ---- Default-Visible Compact Quota Panel ---- */
.mp-quota-panel {
  flex: none;
  padding: 6px 11px 7px;
  border-bottom: 1px solid var(--border-subtle);
  background: color-mix(in srgb, var(--bg-elevated) 55%, var(--bg-popover));
}

.mp-sec + .mp-sec {
  margin-top: 5px;
  padding-top: 5px;
  border-top: 1px solid var(--border-subtle);
}

.mp-sec-head {
  display: flex;
  align-items: center;
  gap: 6px;
  min-height: 15px;
  margin-bottom: 2px;
}

.mp-sec-title {
  font-family: var(--font-display);
  font-size: 11px;
  font-weight: 600;
  color: var(--text-primary);
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}

.mp-badge {
  margin-left: auto;
  padding: 0 6px;
  border-radius: 999px;
  font-size: 9.5px;
  font-weight: 600;
  line-height: 15px;
  white-space: nowrap;
  flex-shrink: 0;
  background: var(--bg-hover);
  color: var(--text-secondary);
}

.mp-badge.ok {
  background: var(--skin-accent-soft);
  color: var(--skin-accent);
}

.mp-badge.off {
  background: var(--danger-soft);
  color: var(--danger);
}

.mp-bar-row {
  display: grid;
  grid-template-columns: 36px 1fr 36px minmax(50px, auto);
  align-items: center;
  gap: 8px;
  height: 17px;
}

.mp-bar-label {
  font-size: 10.5px;
  color: var(--text-secondary);
  white-space: nowrap;
}

.mp-track {
  display: block;
  height: 4px;
  border-radius: 999px;
  background: var(--bg-active);
  overflow: hidden;
}

.mp-fill {
  display: block;
  height: 100%;
  border-radius: inherit;
  transition: width 0.25s ease;
}

.mp-bar-pct {
  text-align: right;
  font-family: var(--font-mono);
  font-size: 10.5px;
  font-weight: 600;
  font-variant-numeric: tabular-nums;
  white-space: nowrap;
}

.mp-bar-reset {
  text-align: right;
  font-family: var(--font-mono);
  font-size: 10px;
  color: var(--text-muted);
  white-space: nowrap;
  font-variant-numeric: tabular-nums;
}

.mp-note {
  margin-top: 2px;
  font-size: 10.5px;
  line-height: 1.4;
  color: var(--text-muted);
}

/* ---- Optional Follow-Default Row ---- */
.mp-follow-wrap {
  flex: none;
  padding: 5px 6px 1px;
}

.mp-follow {
  width: 100%;
  min-height: 28px;
  flex-shrink: 0;
  display: flex;
  align-items: center;
  gap: 6px;
  padding: 0 9px;
  border-radius: 7px;
  border: 1px dashed var(--border-strong);
  background: transparent;
  color: var(--text-secondary);
  font-size: 11.5px;
  text-align: left;
  cursor: pointer;
  transition: background var(--dur-fast) ease, color var(--dur-fast) ease, border-color var(--dur-fast) ease;
}

.mp-follow:hover {
  background: var(--bg-hover);
  color: var(--text-primary);
}

.mp-follow.selected {
  border-style: solid;
  border-color: var(--skin-accent);
  background: var(--skin-accent-soft);
  color: var(--text-primary);
  font-weight: 600;
}

.mp-follow-icon {
  color: var(--text-muted);
  flex-shrink: 0;
}

.mp-follow.selected .mp-follow-icon {
  color: var(--skin-accent);
}

.mp-follow-label {
  white-space: nowrap;
  flex-shrink: 0;
}

.mp-follow-target {
  min-width: 0;
  flex: 1;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  font-size: 10.5px;
  font-weight: 400;
  color: var(--text-muted);
}

.mp-follow:hover .mp-follow-target,
.mp-follow.selected .mp-follow-target {
  color: var(--text-secondary);
}

/* ---- Compact Single-Line Model List ---- */
.mp-list {
  position: relative;
  isolation: isolate;
  flex: 1 1 auto;
  min-height: 0;
  overflow-y: auto;
  padding: 4px 6px 5px;
  display: flex;
  flex-direction: column;
  gap: 1px;
  scrollbar-gutter: stable;
  scrollbar-width: thin;
  scrollbar-color: var(--border-subtle) transparent;
}

.mp-list::-webkit-scrollbar {
  width: 6px;
}

.mp-list::-webkit-scrollbar-track {
  background: transparent;
  margin: 4px 0;
}

.mp-list::-webkit-scrollbar-thumb {
  border: 1.5px solid transparent;
  border-radius: 999px;
  background: var(--border-strong) padding-box;
}

.mp-list::-webkit-scrollbar-thumb:hover {
  background: var(--text-muted) padding-box;
}

.mp-subhead {
  flex-shrink: 0;
  padding: 5px 9px 2px;
  font-size: 10px;
  font-weight: 600;
  letter-spacing: 0.04em;
  color: var(--text-muted);
}

.mp-subhead:first-child {
  padding-top: 2px;
}

.mp-row {
  position: relative;
  flex-shrink: 0;
  width: 100%;
  min-height: 30px;
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  padding: 0 8px 0 10px;
  border-radius: 7px;
  background: transparent;
  color: var(--text-secondary);
  font-size: 12.5px;
  font-weight: 500;
  cursor: pointer;
  transition: background var(--dur-fast) ease, color var(--dur-fast) ease;
}

.mp-row.highlighted {
  background: var(--bg-hover);
  color: var(--text-primary);
}

/* Full motion: the highlighted background is one gliding .qc-glide; it stays under
   the current model too, whose accent tint sits on top of it. */
.mp-glide {
  background: var(--bg-hover);
}

html[data-motion='full'] .mp-row.highlighted {
  background: transparent;
}

.mp-row.selected {
  background: var(--skin-accent-soft);
  color: var(--text-primary);
  font-weight: 600;
}

.mp-idx {
  width: 17px;
  height: 17px;
  border-radius: 5px;
  background: var(--bg-elevated);
  color: var(--text-muted);
  font-family: var(--font-mono);
  font-size: 10px;
  font-weight: 600;
  line-height: 1;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  flex-shrink: 0;
  transition: background var(--dur-fast) ease, color var(--dur-fast) ease;
}

.mp-row.highlighted .mp-idx {
  color: var(--text-secondary);
}

.mp-row.selected .mp-idx {
  background: var(--bg-popover);
  color: var(--skin-accent);
}

.mp-row-name {
  min-width: 0;
  flex: 1;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

/* ---- Inline Effort Strength Dots (fixed width label = zero shift) ---- */
.mp-effort-inline {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  flex-shrink: 0;
}

.mp-effort-text {
  width: 46px;
  text-align: right;
  font-size: 10.5px;
  font-weight: 600;
  color: var(--skin-accent);
  white-space: nowrap;
  flex-shrink: 0;
}

.mp-effort-text.muted {
  color: var(--text-muted);
  font-weight: 500;
}

.mp-row.highlighted .mp-effort-text.muted,
.mp-row.selected .mp-effort-text.muted {
  color: var(--text-secondary);
}

.mp-dots {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  padding: 4px 7px;
  border-radius: 999px;
  background: var(--bg-popover);
  border: 1px solid var(--border-strong);
  box-shadow: var(--specular);
  flex-shrink: 0;
}

.mp-dot-btn {
  width: 7px;
  height: 7px;
  padding: 0;
  border: none;
  border-radius: 50%;
  background: var(--bg-active);
  cursor: pointer;
  flex-shrink: 0;
  transition: transform var(--dur-fast) ease, background var(--dur-fast) ease;
}

.mp-dot-btn:hover {
  transform: scale(1.3);
}

.mp-dot-btn.filled {
  background: var(--skin-accent);
}

.mp-dot-btn.filled.preview {
  background: var(--text-secondary);
}

.mp-dot-btn.current {
  transform: scale(1.22);
}

.mp-check {
  color: var(--skin-accent);
  flex-shrink: 0;
}

.mp-empty {
  padding: 18px 12px;
  text-align: center;
  font-size: 12px;
  color: var(--text-muted);
}

/* ---- Ultra-Slim Keyboard Shortcut Whisper Footer ---- */
.mp-footer {
  flex: none;
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  padding: 4px 10px 5px;
  border-top: 1px solid var(--border-subtle);
  font-size: 10px;
  color: var(--text-muted);
  white-space: nowrap;
}

.mp-footer-mono {
  font-family: var(--font-mono);
  font-size: 9.5px;
}

/* Narrow viewport protection */
@container (max-width: 335px) {
  .mp-tab {
    padding: 0 5px;
    font-size: 11px;
    gap: 3px;
  }

  .mp-footer-mono {
    display: none;
  }
}

</style>
