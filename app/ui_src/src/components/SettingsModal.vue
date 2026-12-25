<script setup lang="ts">
import { ref, computed, watch, onUnmounted } from 'vue'
import { X, Check, Sliders, Layers, Palette, Globe, Puzzle, Sparkles } from 'lucide-vue-next'
import type { SelectOption } from './CustomSelect.vue'
import { LOCAL_SLASH_COMMANDS } from '../utils/localTools'
import { DEFAULT_SELECTION_ACTIONS, DEFAULT_WEB_SHORTCUTS } from '../utils/webShortcuts'
import {
  THEME_SKINS,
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
import ShortcutsPane from './settings/ShortcutsPane.vue'
import ToolsPane from './settings/ToolsPane.vue'
import SelectionPane from './settings/SelectionPane.vue'
import AppearancePane from './settings/AppearancePane.vue'
import GeneralPane from './settings/GeneralPane.vue'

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
  /** Flit's version, shown under the rail. */
  appVersion?: string
  /** Optional starting tab when opened from a specific link (e.g. 'general' or 'presets'). */
  initialTab?: 'presets' | 'shortcuts' | 'tools' | 'selection' | 'appearance' | 'general'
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

type NavSection = 'presets' | 'shortcuts' | 'tools' | 'selection' | 'appearance' | 'general'

const activeTab = ref<NavSection>(props.initialTab || 'presets')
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

const navMeta: Record<NavSection, { title: string; subtitle: string }> = {
  presets: {
    title: '主題與角色',
    subtitle: '為不同工作場景建立獨立對話分頁與專屬 System Prompt',
  },
  shortcuts: {
    title: '快捷網址',
    subtitle: '輸入 /關鍵字 搜尋詞，按 Enter 直接在瀏覽器開啟（零 AI 額度消耗）',
  },
  tools: {
    title: '斜線工具與擴充',
    subtitle: '開關內建轉換工具，並自訂 AI 指令、文字片段或載入 Python / JSON 外掛',
  },
  selection: {
    title: '反白動作',
    subtitle: '在任何視窗反白文字後按熱鍵，快速翻譯、潤飾或除錯，結果可一鍵貼回原視窗',
  },
  appearance: {
    title: '外觀與縮放',
    subtitle: `即時預覽介面縮放、動畫、視窗背景與 ${THEME_SKINS.length} 款風格主題`,
  },
  general: {
    title: '熱鍵與效能',
    subtitle: '設定全域快捷鍵、視窗收合行為、預設模型與預熱加速',
  },
}

const actionPresetOptions = computed<SelectOption[]>(() =>
  draft.value.presets.map((p) => ({ value: p.id, label: p.name || p.id }))
)

const enabledToolCount = computed(() => {
  const dis = new Set((draft.value.disabledLocalTools || []).map((x) => x.toLowerCase()))
  const builtInOn = LOCAL_SLASH_COMMANDS.filter((t) => !dis.has(t.cmd)).length
  const customOn = draft.value.customPlugins.filter((p) => p.enabled).length
  const extOn = (props.externalPlugins || []).filter(
    (e) => !e.error && !dis.has(e.id.toLowerCase())
  ).length
  return builtInOn + customOn + extOn
})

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
    pr.name = (pr.name || '').trim() || '未命名主題'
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
          <div class="nav-brand">設定</div>
          <nav class="nav-list">
            <button
              type="button"
              class="nav-item"
              :class="{ active: activeTab === 'presets' }"
              @click="activeTab = 'presets'"
            >
              <Layers :size="14" />
              <span>主題與角色</span>
            </button>
            <button
              type="button"
              class="nav-item"
              :class="{ active: activeTab === 'shortcuts' }"
              @click="activeTab = 'shortcuts'"
            >
              <Globe :size="14" />
              <span>快捷網址</span>
              <span class="nav-count">{{ draft.webShortcuts.length }}</span>
            </button>
            <button
              type="button"
              class="nav-item"
              :class="{ active: activeTab === 'tools' }"
              @click="activeTab = 'tools'"
            >
              <Puzzle :size="14" />
              <span>工具與擴充</span>
              <span class="nav-count">{{ enabledToolCount }}</span>
            </button>
            <button
              type="button"
              class="nav-item"
              :class="{ active: activeTab === 'selection' }"
              @click="activeTab = 'selection'"
            >
              <Sparkles :size="14" />
              <span>反白動作</span>
              <span class="nav-count">{{ draft.selectionActions.length }}</span>
            </button>
            <button
              type="button"
              class="nav-item"
              :class="{ active: activeTab === 'appearance' }"
              @click="activeTab = 'appearance'"
            >
              <Palette :size="14" />
              <span>外觀與縮放</span>
            </button>
            <button
              type="button"
              class="nav-item"
              :class="{ active: activeTab === 'general' }"
              @click="activeTab = 'general'"
            >
              <Sliders :size="14" />
              <span>熱鍵與效能</span>
            </button>
          </nav>
          <div class="nav-about" :title="appVersion ? `Flit ${appVersion}` : 'Flit'">
            <FlitMark :size="18" />
            <span class="nav-about-name">Flit</span>
            <span v-if="appVersion" class="nav-about-version">{{ appVersion }}</span>
          </div>
        </aside>

        <!-- Right Content Pane -->
        <div class="content-pane">
          <header class="pane-header">
            <div class="pane-heading">
              <h2 class="qc-modal-title">{{ navMeta[activeTab].title }}</h2>
              <p>{{ navMeta[activeTab].subtitle }}</p>
            </div>
            <button type="button" class="qc-close" @click="emit('close')" title="關閉 (Esc)">
              <X :size="15" />
            </button>
          </header>


          <!-- Each tab is its own component (settings/*Pane.vue); KeepAlive keeps a
               pane's selection / scroll state while switching tabs. -->
          <KeepAlive>
            <PresetsPane v-if="activeTab === 'presets'" />
            <ShortcutsPane v-else-if="activeTab === 'shortcuts'" />
            <ToolsPane v-else-if="activeTab === 'tools'" />
            <SelectionPane v-else-if="activeTab === 'selection'" />
            <AppearancePane v-else-if="activeTab === 'appearance'" />
            <GeneralPane v-else />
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
