<script setup lang="ts">
import { ref, computed, watch, onUnmounted, type Component } from 'vue'
import { X, Check, Search, AppWindow, Palette, Keyboard, MessagesSquare, Cpu, Crop, Slash, Database } from 'lucide-vue-next'
import type { SelectOption } from './CustomSelect.vue'
import { DEFAULT_SELECTION_ACTIONS, DEFAULT_WEB_SHORTCUTS } from '../utils/webShortcuts'
import {
  type AppSettings,
  type ExternalPluginMeta,
  type ModelOption,
  type MotionLevel,
  type QuotaGroup,
  type ThemeSkin,
} from '../types'
import { provideSettingsContext } from './settings/context'
import FlitMark from './FlitMark.vue'
import PresetsPane from './settings/PresetsPane.vue'
import SlashPane from './settings/SlashPane.vue'
import WindowPane from './settings/WindowPane.vue'
import HotkeysPane from './settings/HotkeysPane.vue'
import { ENTRIES, part, pointAt, resetParts, type Entry, type NavSection } from './settings/nav'
import SelectionPane from './settings/SelectionPane.vue'
import AppearancePane from './settings/AppearancePane.vue'
import ModelPane from './settings/ModelPane.vue'
import DataPane from './settings/DataPane.vue'

const props = defineProps<{
  settings: AppSettings
  models: ModelOption[]
  quotaGroups?: QuotaGroup[]
  engineIcons?: Record<string, string>
  refreshingQuota?: boolean
  externalPlugins?: ExternalPluginMeta[]
  pluginsDir?: string
  hotkeyError: string | null
  translateHotkeyError: string | null
  switchHotkeyError: string | null
  captureHotkeyError: string | null
  glassSupported?: boolean
  /** The page to open on: 視窗 when none is asked for. */
  initialPage?: NavSection
  /** Flit's version, shown under the rail. */
  appVersion?: string
}>()

const emit = defineEmits<{
  (e: 'close'): void
  (e: 'save', nextSettings: AppSettings): void
  (e: 'preview-theme', skin: ThemeSkin): void
  (e: 'preview-motion', level: MotionLevel): void
  (e: 'preview-ambience', on: boolean): void
  (e: 'preview-glass', on: boolean): void
  (e: 'preview-zoom', zoom: number, scaleWindow: boolean): void
  (e: 'reload-plugins'): void
  (e: 'refresh-models', reason?: 'opened'): void
  (e: 'work-folder-picked', presetId: string, folder: string): void
  (e: 'history-cleared'): void
}>()

const NAV = [
  { label: '一般', items: [{ id: 'window', title: '視窗', icon: AppWindow }, { id: 'appearance', title: '外觀', icon: Palette }, { id: 'hotkeys', title: '快捷鍵', icon: Keyboard }] },
  { label: 'AI', items: [{ id: 'presets', title: '對話分頁', icon: MessagesSquare }, { id: 'model', title: '模型與金鑰', icon: Cpu }] },
  { label: '工具', items: [{ id: 'selection', title: '反白與框選', icon: Crop }, { id: 'slash', title: '斜線指令', icon: Slash }] },
  { label: '資料', items: [{ id: 'data', title: '紀錄與備份', icon: Database }] },
] as { label: string; items: { id: NavSection; title: string; icon: Component }[] }[]
const TITLES = Object.fromEntries(NAV.flatMap((g) => g.items.map((i) => [i.id, i.title]))) as Record<NavSection, string>
const activeTab = ref<NavSection>(props.initialPage || 'window')
resetParts()

// Search: every setting by its name and other words for it; a result opens its page.
const query = ref('')
const paneEl = ref<HTMLElement | null>(null)
const results = computed(() => {
  const words = query.value.trim().toLowerCase().split(/\s+/).filter(Boolean)
  return words.length ? ENTRIES.filter((e) => words.every((w) => `${e.label} ${e.words || ''} ${TITLES[e.page]}`.toLowerCase().includes(w))) : []
})
function openPage(id: NavSection) {
  query.value = ''
  activeTab.value = id
}
function openEntry(e: Entry) {
  openPage(e.page)
  if (e.part) part[e.page] = e.part
  void pointAt(paneEl.value, e.key)
}
function onSearchKey(e: KeyboardEvent) {
  // An Enter or Esc that belongs to the input method is not for the list.
  if (e.isComposing) return
  if (e.key === 'Enter' && results.value[0]) {
    e.preventDefault()
    openEntry(results.value[0])
  } else if (e.key === 'Escape' && query.value) {
    e.stopPropagation()
    query.value = ''
  }
}
const draft = ref<AppSettings>(JSON.parse(JSON.stringify(props.settings)))
if (typeof draft.value.uiZoom !== 'number') draft.value.uiZoom = 100
if (typeof draft.value.scaleWindowWithZoom !== 'boolean') draft.value.scaleWindowWithZoom = true
if (!draft.value.selectionActionMode) draft.value.selectionActionMode = 'tooltip'
if (typeof draft.value.switchHotkey !== 'string') draft.value.switchHotkey = 'Alt+W'
if (typeof draft.value.captureHotkey !== 'string') draft.value.captureHotkey = 'Alt+Q'
if (typeof draft.value.ambientEffects !== 'boolean') draft.value.ambientEffects = false
if (typeof draft.value.glassBackdrop !== 'boolean') draft.value.glassBackdrop = false
if (!Array.isArray(draft.value.webShortcuts)) {
  draft.value.webShortcuts = JSON.parse(JSON.stringify(DEFAULT_WEB_SHORTCUTS))
}
if (!Array.isArray(draft.value.selectionActions) || draft.value.selectionActions.length === 0) {
  draft.value.selectionActions = JSON.parse(JSON.stringify(DEFAULT_SELECTION_ACTIONS))
}
if (!Array.isArray(draft.value.disabledLocalTools)) {
  draft.value.disabledLocalTools = []
}
if (!Array.isArray(draft.value.customPlugins)) {
  draft.value.customPlugins = []
}

const initialSnapshot = JSON.stringify(draft.value)
const hasChanges = ref(false)
let dirtyTimer = 0
watch(
  draft,
  () => {
    window.clearTimeout(dirtyTimer)
    dirtyTimer = window.setTimeout(() => {
      hasChanges.value = JSON.stringify(draft.value) !== initialSnapshot
    }, 120)
  },
  { deep: true }
)
onUnmounted(() => window.clearTimeout(dirtyTimer))

const actionPresetOptions = computed<SelectOption[]>(() =>
  draft.value.presets.map((p) => ({ value: p.id, label: p.name || p.id }))
)

const menuCloseTick = ref(0)

provideSettingsContext({
  draft,
  models: computed(() => props.models),
  quotaGroups: computed(() => props.quotaGroups || []),
  engineIcons: computed(() => props.engineIcons || {}),
  refreshingQuota: computed(() => Boolean(props.refreshingQuota)),
  externalPlugins: computed(() => props.externalPlugins || []),
  pluginsDir: computed(() => props.pluginsDir || ''),
  hotkeyError: computed(() => props.hotkeyError),
  translateHotkeyError: computed(() => props.translateHotkeyError),
  switchHotkeyError: computed(() => props.switchHotkeyError),
  captureHotkeyError: computed(() => props.captureHotkeyError),
  glassSupported: computed(() => props.glassSupported === true),
  actionPresetOptions,
  menuCloseTick,
  previewTheme: (skin: ThemeSkin) => emit('preview-theme', skin),
  previewMotion: (level: MotionLevel) => emit('preview-motion', level),
  previewAmbience: (on: boolean) => emit('preview-ambience', on),
  previewGlass: (on: boolean) => emit('preview-glass', on),
  previewZoom: (zoom: number, scaleWindow: boolean) => emit('preview-zoom', zoom, scaleWindow),
  reloadPlugins: () => emit('reload-plugins'),
  refreshModels: (reason) => emit('refresh-models', reason),
  savedPresetIds: computed(() => new Set(props.settings.presets.map((p) => p.id))),
  workFolderPicked: (presetId: string, folder: string) => emit('work-folder-picked', presetId, folder),
  historyCleared: () => emit('history-cleared'),
})

function handleSave() {
  const clean: AppSettings = JSON.parse(JSON.stringify(draft.value))
  for (const sc of clean.webShortcuts || []) {
    sc.keyword = (sc.keyword || '').trim().replace(/^\/+/, '')
    sc.name = (sc.name || '').trim() || sc.keyword || '自訂網址'
    sc.urlTemplate = (sc.urlTemplate || '').trim()
    sc.homeUrl = (sc.homeUrl || '').trim()
    sc.autoPattern = (sc.autoPattern || '').trim()
  }
  for (const p of clean.customPlugins || []) {
    p.cmd = (p.cmd || '').trim().replace(/^\/+/, '')
    p.name = (p.name || '').trim() || p.cmd || '自訂指令'
  }
  for (const pr of clean.presets || []) {
    pr.name = (pr.name || '').trim() || '未命名分頁'
  }
  emit('save', clean)
}
</script>

<template>
  <div
    class="qc-settings qc-scrim"
    @mousedown.self="emit('close')"
    @click="menuCloseTick++"
  >
    <div class="modal-card qc-modal qc-modal-in">
      <div class="modal-shell">
        <!-- Left Navigation Rail -->
        <aside class="nav-rail">
          <label class="nav-search">
            <Search :size="13" />
            <input v-model="query" type="text" placeholder="搜尋設定" aria-label="搜尋設定" @keydown="onSearchKey" />
          </label>
          <nav class="nav-list">
            <template v-for="g in NAV" :key="g.label">
              <div class="nav-group">{{ g.label }}</div>
              <button v-for="i in g.items" :key="i.id" type="button" class="nav-item" :class="{ active: !query.trim() && activeTab === i.id }" @click="openPage(i.id)">
                <component :is="i.icon" :size="14" />
                <span>{{ i.title }}</span>
              </button>
            </template>
          </nav>
          <div class="nav-about" :title="appVersion ? `Flit ${appVersion}` : 'Flit'">
            <FlitMark :size="18" />
            <span class="nav-about-name">Flit</span>
            <span v-if="appVersion" class="nav-about-version">{{ appVersion }}</span>
          </div>
        </aside>

        <!-- Right Content Pane -->
        <div ref="paneEl" class="content-pane">
          <header class="pane-header">
            <div class="pane-heading">
              <h2 class="qc-modal-title">{{ query.trim() ? '搜尋結果' : TITLES[activeTab] }}</h2>
            </div>
            <button type="button" class="qc-close" @click="emit('close')" title="關閉 (Esc)">
              <X :size="15" />
            </button>
          </header>


          <!-- Each tab is its own component (settings/*Pane.vue); KeepAlive keeps a
               pane's selection / scroll state while switching tabs. -->
          <div v-if="query.trim()" class="pane-body">
            <div v-if="results.length" class="set-card">
              <button v-for="e in results" :key="e.label" type="button" class="set-row press result" @click="openEntry(e)">
                <span class="toggle-title">{{ e.label }}</span><span class="set-value">{{ TITLES[e.page] }}</span>
              </button>
            </div>
            <div v-else class="empty-editor">找不到「{{ query.trim() }}」</div>
          </div>
          <KeepAlive v-else>
            <WindowPane v-if="activeTab === 'window'" />
            <AppearancePane v-else-if="activeTab === 'appearance'" />
            <HotkeysPane v-else-if="activeTab === 'hotkeys'" />
            <PresetsPane v-else-if="activeTab === 'presets'" />
            <SelectionPane v-else-if="activeTab === 'selection'" />
            <SlashPane v-else-if="activeTab === 'slash'" />
            <ModelPane v-else-if="activeTab === 'model'" />
            <DataPane v-else />
          </KeepAlive>

          <footer class="modal-footer">
            <span v-if="hasChanges" class="dirty-hint">
              <span class="dirty-dot" />
              <span>尚有未儲存變更</span>
            </span>
            <span v-else />
            <div class="footer-btns">
              <button type="button" class="btn-secondary" @click="emit('close')">取消</button>
              <button type="button" class="btn-primary" @click="handleSave">
                <Check :size="13" />
                <span>儲存套用</span>
              </button>
            </div>
          </footer>
        </div>
      </div>
    </div>
  </div>
</template>

<style src="./settings/settings.css"></style>
