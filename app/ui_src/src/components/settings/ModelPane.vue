<script setup lang="ts">
import CustomSelect, { type SelectOption } from '../CustomSelect.vue'
import ModelSelect from '../ModelSelect.vue'
import SetSwitch from './SetSwitch.vue'
import { useSettingsContext } from './context'

const { draft, models, quotaGroups, engineIcons, refreshingQuota, refreshModels } = useSettingsContext()

type SecretKey = 'geminiApiKey' | 'anthropicApiKey'

function keyPlaceholder(key: SecretKey, unsetHint: string): string {
  if (draft.value[`${key}Clear`]) return '儲存後刪除'
  return draft.value[`${key}Set`] ? '已設定，輸入新值即取代' : unsetHint
}

function toggleClear(key: SecretKey) {
  draft.value[`${key}Clear`] = !draft.value[`${key}Clear`]
  if (draft.value[`${key}Clear`]) draft.value[key] = ''
}

const idleOptions: SelectOption[] = [
  { value: 15, label: '15 分鐘' },
  { value: 30, label: '30 分鐘（推薦）' },
  { value: 60, label: '60 分鐘' },
  { value: 0, label: '不關閉' },
]
</script>

<template>
  <div class="pane-body">
    <div class="set-group">
      <div class="set-title">模型</div>
      <div class="set-card">
        <div class="set-row" data-set="defaultModel">
          <div class="set-text"><div class="toggle-title">預設模型</div></div>
          <div class="set-control wide">
            <ModelSelect v-model="draft.defaultModel" :models="models" :quota-groups="quotaGroups" :engine-icons="engineIcons" refreshable :refreshing="refreshingQuota" @refresh="refreshModels" />
          </div>
        </div>
        <SetSwitch v-model="draft.prewarmEnabled" data-set="prewarm" label="提前啟動 AI" note="第一則回覆更快，不耗額度" />
        <div class="set-row" data-set="idle">
          <div class="set-text"><div class="toggle-title">閒置後關閉 AI</div></div>
          <div class="set-control"><CustomSelect :model-value="draft.idleReclaimMinutes" :options="idleOptions" @update:model-value="(v) => (draft.idleReclaimMinutes = Number(v))" /></div>
        </div>
      </div>
    </div>
    <div class="set-group">
      <div class="set-title">API 金鑰（選填）</div>
      <div class="set-card">
        <label class="set-row" data-set="gemini">
          <div class="set-text"><div class="toggle-title">Gemini</div></div>
          <span class="api-input-row field set-control wide">
            <input v-model="draft.geminiApiKey" type="password" autocomplete="off" :disabled="draft.geminiApiKeyClear" :placeholder="keyPlaceholder('geminiApiKey', '從 aistudio.google.com 取得')" />
            <button v-if="draft.geminiApiKeySet" type="button" class="btn-secondary api-clear-btn" @click.prevent="toggleClear('geminiApiKey')">{{ draft.geminiApiKeyClear ? '復原' : '清除' }}</button>
          </span>
        </label>
        <label class="set-row" data-set="anthropic">
          <div class="set-text"><div class="toggle-title">Anthropic</div></div>
          <span class="api-input-row field set-control wide">
            <input v-model="draft.anthropicApiKey" type="password" autocomplete="off" :disabled="draft.anthropicApiKeyClear" :placeholder="keyPlaceholder('anthropicApiKey', '留空沿用電腦上的登入')" />
            <button v-if="draft.anthropicApiKeySet" type="button" class="btn-secondary api-clear-btn" @click.prevent="toggleClear('anthropicApiKey')">{{ draft.anthropicApiKeyClear ? '復原' : '清除' }}</button>
          </span>
        </label>
      </div>
    </div>
  </div>
</template>
