<script setup lang="ts">
import { computed, onMounted, onUnmounted, ref } from 'vue'
import {
  AppWindow,
  Crop,
  ArchiveRestore,
  History,
  KeyRound,
  Keyboard,
  ScanText,
  Zap,
} from 'lucide-vue-next'
import CustomSelect, { type SelectOption } from '../CustomSelect.vue'
import HotkeyRecorder from '../HotkeyRecorder.vue'
import ModelSelect from '../ModelSelect.vue'
import { useSettingsContext } from './context'
import { callApi } from '../../utils/bridge'
import type { FineTextStatus } from '../../types'

const {
  draft,
  models,
  quotaGroups,
  engineIcons,
  refreshingQuota,
  refreshModels,
  hotkeyError,
  translateHotkeyError,
  switchHotkeyError,
  captureHotkeyError,
  previewTheme,
  previewMotion,
  previewAmbience,
  previewGlass,
  previewZoom,
  historyCleared,
} = useSettingsContext()

// Alt+Q reads text with Windows' own recognition, one engine per language: say which of
// the languages is not installed. Asked each time the pane opens (it may just have been).
const missingLanguages = ref<string[] | null>(null)
const captureHint = computed(() =>
  missingLanguages.value?.length && !fineText.value?.installed
    ? `文字辨識缺少${missingLanguages.value.join('、')}：到 Windows 設定的「語言與地區」新增該語言即可`
    : '框一塊畫面或點選視窗，翻譯、朗讀、提問或編輯；清空即停用'
)
onMounted(async () => {
  missingLanguages.value = await callApi('missing_text_languages')
})

// 加強文字辨識: applied at once, not with 儲存. Asked again only while something is going on
// (a download goes on when the pane is closed).
const fineText = ref<FineTextStatus | null>(null)
let fineTextTimer: number | undefined
function showFineText(status: FineTextStatus | null) {
  window.clearTimeout(fineTextTimer)
  if (status) fineText.value = status
  if (fineText.value?.step && !paneClosed) {
    fineTextTimer = window.setTimeout(async () => showFineText(await callApi('fine_text_status')), 400)
  }
}
let paneClosed = false
onMounted(async () => showFineText(await callApi('fine_text_status')))
onUnmounted(() => {
  paneClosed = true
  window.clearTimeout(fineTextTimer)
})
const megabytes = (bytes: number) => Math.round(bytes / 1e6)
const fineTextNote = computed(() => {
  const s = fineText.value
  if (!s) return ''
  if (s.error) return s.error
  if (s.step === 'download') return `下載中：${megabytes(s.done)} / ${megabytes(s.total)} MB`
  if (s.step === 'install') return '檢查與安裝中…'
  if (!s.supported) return '這台電腦不支援'
  if (s.installed) return '已安裝。先顯示 Windows 的結果，再換成更準的；文字很多的大範圍仍用 Windows'
  return `藝術字和小字更準，在本機辨識。從 PyPI、Hugging Face 下載 ${megabytes(s.total)} MB，占 105 MB`
})
const fineTextButton = computed(() => {
  const s = fineText.value
  return s?.step ? '取消' : s?.installed ? '移除' : s?.error ? '重試' : '下載'
})
async function pressFineText() {
  const s = fineText.value
  if (!s) return
  showFineText(await callApi(s.step ? 'cancel_fine_text' : s.installed ? 'remove_fine_text' : 'install_fine_text'))
}

type SecretKey = 'geminiApiKey' | 'anthropicApiKey'

function keyPlaceholder(key: SecretKey, unsetHint: string): string {
  if (draft.value[`${key}Clear`]) return '儲存後將刪除已保存的金鑰'
  return draft.value[`${key}Set`] ? '已設定（加密保存）；留空不變更，輸入新值即取代' : unsetHint
}

function toggleClear(key: SecretKey) {
  draft.value[`${key}Clear`] = !draft.value[`${key}Clear`]
  if (draft.value[`${key}Clear`]) draft.value[key] = ''
}

const retentionOptions: SelectOption[] = [
  { value: 7, label: '7 天' },
  { value: 30, label: '30 天（推薦）' },
  { value: 90, label: '90 天' },
  { value: 365, label: '1 年' },
  { value: 0, label: '永久保留' },
]

// Deleting every saved conversation is irreversible: the first click arms, the second deletes.
const clearArmed = ref(false)
const clearNote = ref('')
let disarmTimer: number | undefined
async function clearAllHistory() {
  if (!clearArmed.value) {
    clearArmed.value = true
    clearNote.value = ''
    window.clearTimeout(disarmTimer)
    disarmTimer = window.setTimeout(() => (clearArmed.value = false), 4000)
    return
  }
  window.clearTimeout(disarmTimer)
  clearArmed.value = false
  const res = await callApi('delete_history', 'all')
  if (res?.ok) {
    clearNote.value = `已刪除 ${res.removed ?? 0} 筆紀錄`
    historyCleared()
  }
}
onUnmounted(() => window.clearTimeout(disarmTimer))

// Import fills the draft (applied on 儲存 like any edit); export writes the saved settings.
// Neither carries API keys, plugin trust, launch at login or the window size.
const transferNote = ref('')
async function exportSettings() {
  const res = await callApi('export_settings')
  if (!res || res.cancelled) return
  transferNote.value = res.ok ? `已匯出「${res.name}」` : res.error || '匯出失敗'
}
async function importSettings() {
  const res = await callApi('import_settings')
  if (!res || res.cancelled) return
  if (!res.ok || !res.settings) {
    transferNote.value = res.error || '匯入失敗'
    return
  }
  Object.assign(draft.value, res.settings)
  // Live-preview imported appearance / zoom settings so the user sees what they are about to save.
  if (res.settings.theme) previewTheme(draft.value.theme)
  if (res.settings.motionLevel) previewMotion(draft.value.motionLevel)
  if (typeof res.settings.ambientEffects === 'boolean') previewAmbience(draft.value.ambientEffects)
  if (typeof res.settings.glassBackdrop === 'boolean') previewGlass(draft.value.glassBackdrop)
  if (typeof res.settings.uiZoom === 'number' || typeof res.settings.scaleWindowWithZoom === 'boolean') {
    previewZoom(draft.value.uiZoom, draft.value.scaleWindowWithZoom)
  }
  transferNote.value = `已載入 ${Object.keys(res.settings).length} 項設定，按「儲存」後套用`
}

const idleOptions: SelectOption[] = [
  { value: 15, label: '15 分鐘' },
  { value: 30, label: '30 分鐘（推薦）' },
  { value: 60, label: '60 分鐘' },
  { value: 0, label: '停用自動回收' },
]
</script>

<template>
  <div class="pane-body general-layout">
    <div class="settings-group">
      <div class="group-label">全域快捷鍵</div>
      <div class="two-col">
        <div class="field">
          <span class="label-inline">
            <Keyboard :size="12" />
            喚出 / 隱藏視窗
          </span>
          <HotkeyRecorder v-model="draft.hotkey" />
          <small v-if="hotkeyError" class="hint-error">{{ hotkeyError }}</small>
        </div>
        <div class="field">
          <span class="label-inline">
            <Keyboard :size="12" />
            反白文字快選動作
          </span>
          <HotkeyRecorder v-model="draft.translateHotkey" :allow-empty="true" />
          <small v-if="translateHotkeyError" class="hint-error">{{ translateHotkeyError }}</small>
        </div>
        <div class="field">
          <span class="label-inline">
            <AppWindow :size="12" />
            打字切換視窗
          </span>
          <HotkeyRecorder v-model="draft.switchHotkey" :allow-empty="true" />
          <small v-if="switchHotkeyError" class="hint-error">{{ switchHotkeyError }}</small>
          <small v-else class="toggle-desc">也可在輸入框打 /w；清空即停用熱鍵</small>
        </div>
        <div class="field">
          <span class="label-inline">
            <Crop :size="12" />
            框選畫面
          </span>
          <HotkeyRecorder v-model="draft.captureHotkey" :allow-empty="true" />
          <small v-if="captureHotkeyError" class="hint-error">{{ captureHotkeyError }}</small>
          <small v-else class="toggle-desc">{{ captureHint }}</small>
        </div>
      </div>
      <div v-if="fineText" class="fine-text-row">
        <div>
          <div class="toggle-title label-inline">
            <ScanText :size="12" />
            框選畫面：加強文字辨識（選填）
          </div>
          <div class="toggle-desc" :class="{ 'hint-error': fineText.error }" role="status">{{ fineTextNote }}</div>
        </div>
        <button
          type="button"
          class="btn-secondary api-clear-btn"
          :disabled="!fineText.supported || fineText.step === 'install'"
          @click="pressFineText"
        >
          {{ fineTextButton }}
        </button>
      </div>
    </div>

    <div class="settings-group">
      <div class="group-label">視窗與操作行為</div>
      <div class="toggle-list">
        <div class="toggle-row" @click="draft.alwaysOnTop = !draft.alwaysOnTop">
          <div>
            <div class="toggle-title">視窗永遠置頂</div>
            <div class="toggle-desc">懸浮於最上層，方便對照翻譯或文件</div>
          </div>
          <button type="button" class="switch" :class="{ on: draft.alwaysOnTop }" role="switch" aria-label="視窗永遠置頂" :aria-checked="draft.alwaysOnTop">
            <span class="switch-thumb" />
          </button>
        </div>

        <div class="toggle-row" @click="draft.hideOnBlur = !draft.hideOnBlur">
          <div>
            <div class="toggle-title">未置頂時點視窗外自動收起</div>
            <div class="toggle-desc">切回工作視窗即自動隱藏（回覆串流中會自動保護不誤收）</div>
          </div>
          <button type="button" class="switch" :class="{ on: draft.hideOnBlur }" role="switch" aria-label="未置頂時點視窗外自動收起" :aria-checked="draft.hideOnBlur">
            <span class="switch-thumb" />
          </button>
        </div>

        <div class="toggle-row" @click="draft.notifyWhenDone = !draft.notifyWhenDone">
          <div>
            <div class="toggle-title">回覆完成時通知</div>
            <div class="toggle-desc">Flit 不在前景時，回覆好了、失敗或等待你允許，會在右下角提示一下，不含回覆內容</div>
          </div>
          <button type="button" class="switch" :class="{ on: draft.notifyWhenDone }" role="switch" aria-label="回覆完成時通知" :aria-checked="draft.notifyWhenDone">
            <span class="switch-thumb" />
          </button>
        </div>

        <div class="toggle-row" @click="draft.autoSpeakWord = !draft.autoSpeakWord">
          <div>
            <div class="toggle-title">單字翻譯自動發音</div>
            <div class="toggle-desc">查單字 / 短片語時自動朗讀第一個譯詞</div>
          </div>
          <button type="button" class="switch" :class="{ on: draft.autoSpeakWord }" role="switch" aria-label="單字翻譯自動發音" :aria-checked="draft.autoSpeakWord">
            <span class="switch-thumb" />
          </button>
        </div>

        <div class="toggle-row" @click="draft.hideAfterCopy = !draft.hideAfterCopy">
          <div>
            <div class="toggle-title">快捷複製後自動隱藏視窗</div>
            <div class="toggle-desc">按 Ctrl + Shift + C 複製後自動收起</div>
          </div>
          <button type="button" class="switch" :class="{ on: draft.hideAfterCopy }" role="switch" aria-label="快捷複製後自動隱藏視窗" :aria-checked="draft.hideAfterCopy">
            <span class="switch-thumb" />
          </button>
        </div>

        <div class="toggle-row" @click="draft.launchAtLogin = !draft.launchAtLogin">
          <div>
            <div class="toggle-title">Windows 開機自動啟動</div>
            <div class="toggle-desc">開機即常駐背景，隨時可按熱鍵喚出</div>
          </div>
          <button type="button" class="switch" :class="{ on: draft.launchAtLogin }" role="switch" aria-label="Windows 開機自動啟動" :aria-checked="draft.launchAtLogin">
            <span class="switch-thumb" />
          </button>
        </div>
      </div>
    </div>

    <div class="settings-group">
      <div class="group-label">AI 模型與預熱效能</div>
      <div class="two-col">
        <div class="field">
          <span>預設模型（決定使用的引擎）</span>
          <ModelSelect
            v-model="draft.defaultModel"
            :models="models"
            :quota-groups="quotaGroups"
            :engine-icons="engineIcons"
            refreshable
            :refreshing="refreshingQuota"
            @refresh="refreshModels"
          />
        </div>
        <div class="field">
          <span>閒置自動回收背景 AI 程序</span>
          <CustomSelect
            :model-value="draft.idleReclaimMinutes"
            :options="idleOptions"
            @update:model-value="(v) => (draft.idleReclaimMinutes = Number(v))"
          />
        </div>
      </div>

      <div class="toggle-list">
        <div class="toggle-row" @click="draft.prewarmEnabled = !draft.prewarmEnabled">
          <div>
            <div class="toggle-title">背景預熱啟動（零額外額度消耗）</div>
            <div class="toggle-desc">喚出視窗或切換分頁時先在背景啟動 agy / Claude Code，縮短冷啟動等待</div>
          </div>
          <button type="button" class="switch" :class="{ on: draft.prewarmEnabled }" role="switch" aria-label="背景預熱啟動" :aria-checked="draft.prewarmEnabled">
            <span class="switch-thumb" />
          </button>
        </div>

        <div class="toggle-row" @click="draft.autoCleanConversations = !draft.autoCleanConversations">
          <div>
            <div class="toggle-title">清空或結束時自動刪除暫存紀錄</div>
            <div class="toggle-desc">自動清理 Antigravity（agy）留下的暫存對話</div>
          </div>
          <button type="button" class="switch" :class="{ on: draft.autoCleanConversations }" role="switch" aria-label="清空或結束時自動刪除暫存紀錄" :aria-checked="draft.autoCleanConversations">
            <span class="switch-thumb" />
          </button>
        </div>

        <div class="toggle-row" @click="draft.saveHistory = !draft.saveHistory">
          <div>
            <div class="toggle-title">保存對話紀錄（可在左側「對話紀錄」搜尋）</div>
            <div class="toggle-desc">只存在本機資料夾的 history，不含附件內容；關閉後不再新增</div>
          </div>
          <button type="button" class="switch" :class="{ on: draft.saveHistory }" role="switch" aria-label="保存對話紀錄" :aria-checked="draft.saveHistory">
            <span class="switch-thumb" />
          </button>
        </div>
      </div>

      <div class="two-col history-row">
        <div class="field">
          <span class="label-inline">
            <History :size="12" />
            對話紀錄保留期間
          </span>
          <CustomSelect
            :model-value="draft.historyRetentionDays"
            :options="retentionOptions"
            @update:model-value="(v) => (draft.historyRetentionDays = Number(v))"
          />
        </div>
        <div class="field">
          <span>清除紀錄</span>
          <button type="button" class="btn-secondary api-clear-btn history-clear-btn" :class="{ armed: clearArmed }" @click="clearAllHistory">
            {{ clearArmed ? '再按一次確認刪除全部' : '清除全部對話紀錄' }}
          </button>
          <small v-if="clearNote" class="history-note">{{ clearNote }}</small>
        </div>
      </div>

      <div class="field transfer-row">
        <span class="label-inline">
          <ArchiveRestore :size="12" />
          備份與還原（不含 API 金鑰與外掛信任）
        </span>
        <span class="api-input-row">
          <button type="button" class="btn-secondary api-clear-btn" @click="exportSettings">匯出已儲存的設定</button>
          <button type="button" class="btn-secondary api-clear-btn" @click="importSettings">從檔案匯入…</button>
        </span>
        <small v-if="transferNote" class="history-note">{{ transferNote }}</small>
      </div>

      <label class="field api-box">
        <span class="label-inline">
          <Zap :size="12" />
          Gemini API Key（選填：啟用「API」分頁的 Gemini 模型）
        </span>
        <span class="api-input-row">
          <input
            v-model="draft.geminiApiKey"
            type="password"
            autocomplete="off"
            :disabled="draft.geminiApiKeyClear"
            :placeholder="keyPlaceholder('geminiApiKey', '到 aistudio.google.com 取得；留空則 API 分頁的 Gemini 顯示未連接')"
          />
          <button
            v-if="draft.geminiApiKeySet"
            type="button"
            class="btn-secondary api-clear-btn"
            @click.prevent="toggleClear('geminiApiKey')"
          >
            {{ draft.geminiApiKeyClear ? '復原' : '清除' }}
          </button>
        </span>
      </label>

      <label class="field api-box">
        <span class="label-inline">
          <KeyRound :size="12" />
          Anthropic API Key（選填：啟用「API」分頁的 Claude 模型）
        </span>
        <span class="api-input-row">
          <input
            v-model="draft.anthropicApiKey"
            type="password"
            autocomplete="off"
            :disabled="draft.anthropicApiKeyClear"
            :placeholder="keyPlaceholder('anthropicApiKey', '留空＝沿用 ANTHROPIC_API_KEY 環境變數或 ant auth login')"
          />
          <button
            v-if="draft.anthropicApiKeySet"
            type="button"
            class="btn-secondary api-clear-btn"
            @click.prevent="toggleClear('anthropicApiKey')"
          >
            {{ draft.anthropicApiKeyClear ? '復原' : '清除' }}
          </button>
        </span>
      </label>
    </div>
  </div>
</template>
