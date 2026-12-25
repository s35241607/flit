<script setup lang="ts">
import { ref, computed, watch } from 'vue'
import {
  Plus,
  Trash2,
} from 'lucide-vue-next'
import PresetIcon from '../PresetIcon.vue'
import PromptComponents from './PromptComponents.vue'
import ModelSelect from '../ModelSelect.vue'
import { type Preset } from '../../types'
import { callApi, hasBridge } from '../../utils/bridge'
import { computerAvailability, computerInertReason } from '../../utils/toolCalls'
import { webSearchAvailability, webSearchInertReason } from '../../utils/webSearch'
import { useSettingsContext } from './context'

const {
  draft,
  models,
  quotaGroups,
  engineIcons,
  refreshingQuota,
  refreshModels,
  savedPresetIds,
  workFolderPicked,
} = useSettingsContext()

const accentPalette = ['#60A5FA', '#F472B6', '#00F0FF', '#4ADE80', '#A78BFA', '#F59E0B', '#FB7185']
const iconOptions = [
  'languages',
  'message-circle',
  'terminal',
  'pen-line',
  'book-open',
  'brain',
  'zap',
  'target',
  'search',
  'sparkles',
  'code-2',
  'compass',
  'file-text',
  'feather',
  'globe',
  'wand-2',
]

const selectedPresetId = ref<string>(draft.value.presets[0]?.id || '')

const selectedPreset = computed<Preset | undefined>(() =>
  draft.value.presets.find((p) => p.id === selectedPresetId.value)
)

// Web search applies to the preset's own model, or the default one it follows.
const webSearchReason = computed(() => {
  const slug = selectedPreset.value?.model || draft.value.defaultModel
  return webSearchInertReason(webSearchAvailability(slug, models.value))
})

// 操作電腦: the switch is in the draft; the folder is picked in the native dialog and
// saved by the host at once (the page never sends a path).
const computerReason = computed(() => {
  const slug = selectedPreset.value?.model || draft.value.defaultModel
  return computerInertReason(computerAvailability(slug, models.value))
})
const presetSaved = computed(() => Boolean(selectedPreset.value && savedPresetIds.value.has(selectedPreset.value.id)))
const computerDesc = computed(() => {
  if (computerReason.value) return computerReason.value
  if (!presetSaved.value) return '先儲存這個主題，再選擇工作資料夾'
  if (!selectedPreset.value?.workFolder) return '讓 Claude 在你選的資料夾裡執行指令、建立和修改檔案；可能有影響的動作都先問你。開啟時會先選資料夾'
  return '讓 Claude 在工作資料夾裡執行指令、建立和修改檔案；可能有影響的指令、寫入檔案、連網前都先問你'
})
const pickingFolder = ref(false)
const folderError = ref('')

async function chooseWorkFolder(): Promise<boolean> {
  const preset = selectedPreset.value
  if (!preset || pickingFolder.value || !presetSaved.value) return false
  let folder = 'C:\\Users\\you\\Projects\\demo' // dev preview
  if (hasBridge()) {
    pickingFolder.value = true
    const res = await callApi('pick_work_folder', preset.id)
    pickingFolder.value = false
    if (!res) return false
    if (!res.ok) {
      folderError.value = res.cancelled ? '' : res.error || '無法使用這個資料夾'
      return false
    }
    folder = res.workFolder || ''
  }
  folderError.value = ''
  preset.workFolder = folder
  workFolderPicked(preset.id, folder)
  return Boolean(folder)
}

async function toggleComputer() {
  const preset = selectedPreset.value
  if (!preset) return
  if (preset.computerAccess) {
    preset.computerAccess = false
    return
  }
  if (computerReason.value || !presetSaved.value) return
  if (!preset.workFolder && !(await chooseWorkFolder())) return
  preset.computerAccess = true
}

// Keep a local textarea buffer so typing newlines / spaces between starter lines is never
// stripped mid-keystroke; sync cleaned lines back to selectedPreset.starters.
// flush: 'sync' so the watcher runs inside onStartersInput, while syncingStarters is
// still set: run later (the default), it put the cleaned lines back into the box and
// the space or line break just typed was gone.
const startersDraft = ref('')
let syncingStarters = false
watch(
  [selectedPresetId, () => selectedPreset.value?.starters],
  () => {
    if (syncingStarters) return
    startersDraft.value = (selectedPreset.value?.starters || []).join('\n')
  },
  { immediate: true, flush: 'sync' }
)

function onStartersInput(val: string) {
  startersDraft.value = val
  if (!selectedPreset.value) return
  syncingStarters = true
  selectedPreset.value.starters = val
    .split('\n')
    .map((s) => s.trim())
    .filter(Boolean)
    .slice(0, 4)
  syncingStarters = false
}

function onStartersBlur() {
  startersDraft.value = (selectedPreset.value?.starters || []).join('\n')
}

watch(
  () => draft.value.presets,
  (list) => {
    if (!list.some((p) => p.id === selectedPresetId.value)) {
      selectedPresetId.value = list[0]?.id || ''
    }
  }
)

function addPreset() {
  const id = `preset-${Date.now()}`
  draft.value.presets.push({
    id,
    name: '新主題',
    icon: 'sparkles',
    accent: accentPalette[draft.value.presets.length % accentPalette.length],
    description: '自訂快速提問主題',
    systemPrompt: '你是一位簡潔、專業且樂於助人的繁體中文助手。請直接針對重點回答。',
    model: '',
    starters: ['幫我整理這段重點', '用簡單的方式解釋這個概念'],
    webSearch: false,
    computerAccess: false,
    workFolder: '',
  })
  selectedPresetId.value = id
}

function deletePreset(id: string) {
  if (draft.value.presets.length <= 1) return
  const idx = draft.value.presets.findIndex((p) => p.id === id)
  if (idx === -1) return
  draft.value.presets.splice(idx, 1)
  const fallbackId = draft.value.presets[0].id
  if (draft.value.activePresetId === id) {
    draft.value.activePresetId = fallbackId
  }
  for (const act of draft.value.selectionActions || []) {
    if (act.presetId === id) act.presetId = fallbackId
  }
  for (const plug of draft.value.customPlugins || []) {
    if (plug.presetId === id) plug.presetId = fallbackId
  }
  selectedPresetId.value = draft.value.presets[Math.max(0, idx - 1)].id
}
</script>

<template>
  <div class="pane-body">
    <div class="chip-bar">
      <button
        v-for="p in draft.presets"
        :key="p.id"
        type="button"
        class="entity-chip"
        :class="{ active: p.id === selectedPresetId }"
        @click="selectedPresetId = p.id"
      >
        <span
          class="mini-badge"
          :style="{ color: p.accent, background: p.accent + '1e', borderColor: p.accent + '40' }"
        >
          <PresetIcon :name="p.icon" :size="11" />
        </span>
        <span>{{ p.name || '未命名' }}</span>
      </button>
      <button type="button" class="entity-chip add" @click="addPreset">
        <Plus :size="12" />
        <span>新增主題</span>
      </button>
    </div>

    <div v-if="selectedPreset" class="editor-stack">
      <div class="two-col">
        <label class="field">
          <span>主題名稱</span>
          <input v-model="selectedPreset.name" type="text" placeholder="例如：翻譯、閒聊" />
        </label>
        <label class="field">
          <span>一句話簡介</span>
          <input v-model="selectedPreset.description" type="text" placeholder="顯示於空白起始頁" />
        </label>
      </div>

      <div class="field">
        <span>圖示</span>
        <div class="icon-grid">
          <button
            v-for="ic in iconOptions"
            :key="ic"
            type="button"
            class="icon-choice"
            :class="{ selected: selectedPreset.icon === ic }"
            :aria-label="ic"
            :aria-pressed="selectedPreset.icon === ic"
            :style="
              selectedPreset.icon === ic
                ? {
                    color: selectedPreset.accent,
                    borderColor: selectedPreset.accent + '80',
                    background: selectedPreset.accent + '1a',
                  }
                : {}
            "
            @click="selectedPreset.icon = ic"
          >
            <PresetIcon :name="ic" :size="14" />
          </button>
        </div>
      </div>

      <div class="two-col">
        <div class="field">
          <span>徽章色</span>
          <div class="swatch-row">
            <button
              v-for="color in accentPalette"
              :key="color"
              type="button"
              class="swatch"
              :class="{ selected: selectedPreset.accent === color }"
              :style="{ background: color }"
              @click="selectedPreset.accent = color"
            />
          </div>
        </div>
        <div class="field">
          <span>專屬模型</span>
          <ModelSelect
            :model-value="selectedPreset.model || ''"
            :models="models"
            :quota-groups="quotaGroups"
            :engine-icons="engineIcons"
            :follow-default="draft.defaultModel"
            refreshable
            :refreshing="refreshingQuota"
            @update:model-value="(v) => (selectedPreset!.model = v)"
            @refresh="refreshModels"
          />
        </div>
      </div>

      <div class="toggle-list">
        <div
          class="toggle-row"
          :class="{ muted: webSearchReason }"
          @click="selectedPreset.webSearch = !selectedPreset.webSearch"
        >
          <div>
            <div class="toggle-title">網路搜尋</div>
            <div class="toggle-desc">
              {{ webSearchReason || '需要最新資訊時，Claude 會先上網查再回答，回覆最後附來源' }}
            </div>
          </div>
          <button
            type="button"
            class="switch"
            :class="{ on: selectedPreset.webSearch }"
            role="switch"
            aria-label="網路搜尋"
            :aria-checked="!!selectedPreset.webSearch"
          >
            <span class="switch-thumb" />
          </button>
        </div>
        <div
          class="toggle-row"
          :class="{ muted: computerReason || !presetSaved }"
          @click="toggleComputer"
        >
          <div>
            <div class="toggle-title">操作電腦</div>
            <div class="toggle-desc">{{ computerDesc }}</div>
          </div>
          <button
            type="button"
            class="switch"
            :class="{ on: selectedPreset.computerAccess }"
            role="switch"
            aria-label="操作電腦"
            :aria-checked="!!selectedPreset.computerAccess"
          >
            <span class="switch-thumb" />
          </button>
        </div>
        <div v-if="presetSaved" class="folder-row">
          <span class="folder-label">工作資料夾</span>
          <span class="ext-path folder-path" :title="selectedPreset.workFolder || undefined">
            {{ selectedPreset.workFolder || '尚未選擇' }}
          </span>
          <button type="button" class="ext-btn" :disabled="pickingFolder" @click="chooseWorkFolder">
            {{ selectedPreset.workFolder ? '更換' : '選擇資料夾' }}
          </button>
        </div>
        <div v-if="folderError" class="hint-error">{{ folderError }}</div>
      </div>

      <div class="field">
        <span id="preset-prompt-label">System Prompt（角色與回覆規則）</span>
        <textarea
          aria-labelledby="preset-prompt-label"
          v-model="selectedPreset.systemPrompt"
          rows="4"
          placeholder="設定這個主題的回答風格與規則…"
        />
        <PromptComponents v-model="selectedPreset.systemPrompt" />
      </div>

      <label class="field">
        <span>快速範例指令（每行一則，最多 4 則）</span>
        <textarea
          :value="startersDraft"
          rows="2"
          placeholder="翻成自然英文：…&#10;幫我潤飾這句話：…"
          @input="onStartersInput(($event.target as HTMLTextAreaElement).value)"
          @blur="onStartersBlur"
        />
      </label>

      <div v-if="draft.presets.length > 1" class="editor-footer">
        <button type="button" class="delete-btn" @click="deletePreset(selectedPreset.id)">
          <Trash2 :size="12" />
          <span>刪除此主題</span>
        </button>
      </div>
    </div>
  </div>
</template>
