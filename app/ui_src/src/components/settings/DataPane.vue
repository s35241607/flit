<script setup lang="ts">
import { onUnmounted, ref } from 'vue'
import CustomSelect, { type SelectOption } from '../CustomSelect.vue'
import SetSwitch from './SetSwitch.vue'
import { useSettingsContext } from './context'
import { callApi } from '../../utils/bridge'

const { draft, previewTheme, previewMotion, previewAmbience, previewGlass, previewZoom, historyCleared } =
  useSettingsContext()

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
</script>

<template>
  <div class="pane-body">
    <div class="set-group">
      <div class="set-title">對話紀錄</div>
      <div class="set-card">
        <SetSwitch v-model="draft.saveHistory" data-set="saveHistory" label="保存對話" note="只存在這台電腦" />
        <div class="set-row" data-set="retention">
          <div class="set-text"><div class="toggle-title">保留期間</div></div>
          <div class="set-control"><CustomSelect :model-value="draft.historyRetentionDays" :options="retentionOptions" @update:model-value="(v) => (draft.historyRetentionDays = Number(v))" /></div>
        </div>
        <SetSwitch v-model="draft.autoCleanConversations" data-set="autoClean" label="清除 Antigravity 暫存對話" note="清空或結束對話時" />
        <div class="set-row" data-set="clearHistory">
          <div class="set-text"><div class="toggle-title">刪除全部對話紀錄</div><div v-if="clearNote" class="toggle-desc">{{ clearNote }}</div></div>
          <button type="button" class="btn-secondary api-clear-btn history-clear-btn set-btn" :class="{ armed: clearArmed }" @click="clearAllHistory">{{ clearArmed ? '確認刪除' : '刪除' }}</button>
        </div>
      </div>
    </div>
    <div class="set-group">
      <div class="set-title">備份</div>
      <div class="set-card">
        <div class="set-row" data-set="export">
          <div class="set-text"><div class="toggle-title">設定檔</div><div class="toggle-desc">{{ transferNote || '不含 API 金鑰與外掛信任' }}</div></div>
          <button type="button" class="btn-secondary api-clear-btn set-btn" @click="exportSettings">匯出</button>
          <button type="button" class="btn-secondary api-clear-btn set-btn" @click="importSettings">匯入</button>
        </div>
      </div>
    </div>
  </div>
</template>
