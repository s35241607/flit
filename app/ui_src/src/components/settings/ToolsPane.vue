<script setup lang="ts">
import { ref, computed, watch } from 'vue'
import {
  Plus,
  Trash2,
  ChevronDown,
  FolderOpen,
  RefreshCw,
  FileCode2,
} from 'lucide-vue-next'
import CustomSelect from '../CustomSelect.vue'
import { LOCAL_SLASH_COMMANDS, STARTER_CUSTOM_PLUGINS } from '../../utils/localTools'
import { type CustomSlashPlugin } from '../../types'
import { useSettingsContext } from './context'
import { callApi } from '../../utils/bridge'
import { part } from './nav'

const { draft, externalPlugins, pluginsDir, actionPresetOptions, menuCloseTick, reloadPlugins } = useSettingsContext()

const selectedPluginId = ref<string>(draft.value.customPlugins[0]?.id || '')

const showPluginTemplateMenu = ref(false)

const selectedPlugin = computed<CustomSlashPlugin | undefined>(() =>
  draft.value.customPlugins.find((p) => p.id === selectedPluginId.value)
)

function isToolEnabled(key: string): boolean {
  return !(draft.value.disabledLocalTools || []).includes(key.toLowerCase())
}

function toggleLocalTool(key: string) {
  const k = key.toLowerCase()
  const idx = draft.value.disabledLocalTools.indexOf(k)
  if (idx === -1) {
    draft.value.disabledLocalTools.push(k)
  } else {
    draft.value.disabledLocalTools.splice(idx, 1)
  }
}

function setBuiltInToolsPreset(mode: 'all' | 'essential' | 'none') {
  const extDisabled = draft.value.disabledLocalTools.filter(
    (k) => !LOCAL_SLASH_COMMANDS.some((t) => t.cmd === k)
  )
  if (mode === 'all') {
    draft.value.disabledLocalTools = extDisabled
  } else if (mode === 'none') {
    draft.value.disabledLocalTools = [...extDisabled, ...LOCAL_SLASH_COMMANDS.map((t) => t.cmd)]
  } else {
    const essential = new Set(['ts', 'jwt', 'json', 'b64', 'b64d', 'url', 'urld', 'calc', 'uuid'])
    draft.value.disabledLocalTools = [
      ...extDisabled,
      ...LOCAL_SLASH_COMMANDS.filter((t) => !essential.has(t.cmd)).map((t) => t.cmd),
    ]
  }
}

function addCustomPlugin(tpl?: Omit<CustomSlashPlugin, 'id'>) {
  const id = `plug-${Date.now()}-${Math.random().toString(36).slice(2, 5)}`
  const item: CustomSlashPlugin = tpl
    ? { id, ...tpl }
    : {
        id,
        cmd: 'mycmd',
        name: '自訂斜線指令',
        description: '自訂 AI 提示詞或文字片段',
        kind: 'prompt',
        enabled: true,
        presetId: draft.value.presets[0]?.id || 'casual',
        template: '請幫我處理以下內容：\n\n{{input}}',
        autoCopy: true,
      }
  draft.value.customPlugins.push(item)
  selectedPluginId.value = id
  showPluginTemplateMenu.value = false
}

function deleteCustomPlugin(id: string) {
  const idx = draft.value.customPlugins.findIndex((p) => p.id === id)
  if (idx === -1) return
  draft.value.customPlugins.splice(idx, 1)
  selectedPluginId.value = draft.value.customPlugins[Math.max(0, idx - 1)]?.id || ''
}

function appendPluginToken(token: string) {
  if (!selectedPlugin.value) return
  selectedPlugin.value.template = `${selectedPlugin.value.template}${token}`
}

async function handleOpenPluginsFolder() {
  await callApi('open_plugins_folder')
}

async function handleTrustPlugin(filePath: string) {
  const res = await callApi('trust_plugin', filePath)
  if (res?.ok) reloadPlugins()
}

async function handleCreateExamplePlugin() {
  const res = await callApi('create_example_plugin')
  if (res?.ok) {
    reloadPlugins()
  }
}

watch(menuCloseTick, () => (showPluginTemplateMenu.value = false))
watch(
  () => draft.value.customPlugins,
  (list) => {
    if (!list.some((p) => p.id === selectedPluginId.value)) {
      selectedPluginId.value = list[0]?.id || ''
    }
  }
)
</script>

<template>
  <div class="part-body">
    <div v-if="part.slash === 'builtin'" class="subtab-bar" data-set="builtin">
      <span class="set-value">已開啟 {{ LOCAL_SLASH_COMMANDS.filter((t) => isToolEnabled(t.cmd)).length }} / {{ LOCAL_SLASH_COMMANDS.length }}</span>
      <div class="bulk-btns">
        <button type="button" class="token-pill" @click="setBuiltInToolsPreset('all')">全部開啟</button>
        <button type="button" class="token-pill" @click="setBuiltInToolsPreset('essential')">只開常用</button>
        <button type="button" class="token-pill" @click="setBuiltInToolsPreset('none')">全部關閉</button>
      </div>
    </div>

    <!-- Built-in 15 Local Tools Switch Grid -->
    <div v-if="part.slash === 'builtin'" class="tools-grid">
      <div
        v-for="tool in LOCAL_SLASH_COMMANDS"
        :key="tool.cmd"
        class="tool-switch-card"
        :class="{ disabled: !isToolEnabled(tool.cmd) }"
        @click="toggleLocalTool(tool.cmd)"
      >
        <div class="tool-sw-top">
          <span class="kw-badge">/{{ tool.cmd }}</span>
          <button
            type="button"
            class="switch sm"
            :class="{ on: isToolEnabled(tool.cmd) }"
            role="switch"
            :aria-label="`/${tool.cmd}`"
            :aria-checked="isToolEnabled(tool.cmd)"
          >
            <span class="switch-thumb" />
          </button>
        </div>
        <div class="tool-sw-desc">{{ tool.description }}</div>
      </div>
    </div>

    <!-- Custom Plugins & External Plugins Folder -->
    <div v-else class="plugins-section">
      <template v-if="part.slash === 'custom'">
        <div class="chip-bar" data-set="custom">
          <button
            v-for="plug in draft.customPlugins"
            :key="plug.id"
            type="button"
            class="entity-chip"
            :class="{ active: plug.id === selectedPluginId, muted: !plug.enabled }"
            @click="selectedPluginId = plug.id"
          >
            <span class="kw-badge">/{{ plug.cmd || '?' }}</span>
            <span>{{ plug.name || '未命名' }}</span>
          </button>

          <button type="button" class="entity-chip add" @click="addCustomPlugin()">
            <Plus :size="12" />
            <span>新增指令</span>
          </button>

          <div class="tpl-anchor" @click.stop>
            <button
              type="button"
              class="entity-chip tpl-trigger"
              :class="{ active: showPluginTemplateMenu }"
              @click="showPluginTemplateMenu = !showPluginTemplateMenu"
            >
              <span>範本</span>
              <ChevronDown :size="12" />
            </button>
            <Transition name="qc-pop">
              <div v-if="showPluginTemplateMenu" class="tpl-dropdown">
                <button
                  v-for="tpl in STARTER_CUSTOM_PLUGINS"
                  :key="tpl.cmd"
                  type="button"
                  class="tpl-item"
                  @click="addCustomPlugin(tpl)"
                >
                  <span class="kw-badge">/{{ tpl.cmd }}</span>
                  <span class="tpl-name">{{ tpl.name }}</span>
                </button>
              </div>
            </Transition>
          </div>
        </div>

        <div v-if="selectedPlugin" class="editor-stack">
          <div class="plugin-meta-bar">
            <div class="kind-switch">
              <button
                type="button"
                class="kind-pill"
                :class="{ active: selectedPlugin.kind === 'prompt' }"
                @click="selectedPlugin.kind = 'prompt'"
              >
                交給 AI
              </button>
              <button
                type="button"
                class="kind-pill"
                :class="{ active: selectedPlugin.kind === 'snippet' }"
                @click="selectedPlugin.kind = 'snippet'"
              >
                貼上固定文字
              </button>
            </div>

            <div class="inline-switch" @click="selectedPlugin.enabled = !selectedPlugin.enabled">
              <span>啟用</span>
              <button
                type="button"
                class="switch sm"
                :class="{ on: selectedPlugin.enabled }"
                role="switch"
                aria-label="啟用"
                :aria-checked="selectedPlugin.enabled"
              >
                <span class="switch-thumb" />
              </button>
            </div>
          </div>

          <div class="two-col">
            <label class="field">
              <span>名稱</span>
              <input v-model="selectedPlugin.name" type="text" placeholder="例如：週報模板、商務英文信" />
            </label>
            <label class="field">
              <span>指令</span>
              <div class="prefix-input">
                <span class="input-prefix">/</span>
                <input v-model="selectedPlugin.cmd" type="text" placeholder="weekly、mail、pr" />
              </div>
            </label>
          </div>

          <div class="two-col">
            <label class="field">
              <span>說明</span>
              <input v-model="selectedPlugin.description" type="text" placeholder="顯示於斜線選單右側" />
            </label>

            <div v-if="selectedPlugin.kind === 'prompt'" class="field">
              <span>使用的分頁</span>
              <CustomSelect
                :model-value="selectedPlugin.presetId"
                :options="actionPresetOptions"
                @update:model-value="(v) => (selectedPlugin!.presetId = String(v))"
              />
            </div>
            <div v-else class="field">
              <span>執行後自動複製</span>
              <div
                class="toggle-row compact"
                @click="selectedPlugin.autoCopy = !selectedPlugin.autoCopy"
              >
                <span class="toggle-desc">複製到剪貼簿</span>
                <button
                  type="button"
                  class="switch sm"
                  :class="{ on: selectedPlugin.autoCopy }"
                  role="switch"
                  aria-label="執行後自動複製"
                  :aria-checked="selectedPlugin.autoCopy"
                >
                  <span class="switch-thumb" />
                </button>
              </div>
            </div>
          </div>

          <div class="field">
            <div class="field-head-row">
              <span>{{ selectedPlugin.kind === 'prompt' ? 'Prompt' : '內容' }}</span>
              <div class="token-helpers">
                <button type="button" class="token-pill" @click="appendPluginToken('{{input}}')">
                  + &#123;&#123;input&#125;&#125;
                </button>
                <button type="button" class="token-pill" @click="appendPluginToken('{{date}}')">
                  + &#123;&#123;date&#125;&#125;
                </button>
                <button type="button" class="token-pill" @click="appendPluginToken('{{datetime}}')">
                  + &#123;&#123;datetime&#125;&#125;
                </button>
              </div>
            </div>
            <textarea
              v-model="selectedPlugin.template"
              rows="3"
              placeholder="輸入內容"
            />
          </div>

          <div class="editor-footer">
            <button
              type="button"
              class="delete-btn"
              @click="deleteCustomPlugin(selectedPlugin.id)"
            >
              <Trash2 :size="12" />
              <span>刪除指令</span>
            </button>
          </div>
        </div>

        <div v-else class="empty-editor">還沒有自訂指令，按「新增指令」或從範本加入。</div>
      </template>
      <div v-else class="ext-plugins-box" data-set="ext">
        <div class="ext-head">
          <div class="ext-title-row">
            <FileCode2 :size="13" />
            <span>外掛資料夾</span>
          </div>
          <div class="ext-actions">
            <button
              type="button"
              class="ext-btn"
              title="建立範例外掛"
              @click="handleCreateExamplePlugin"
            >
              <Plus :size="11" />
              <span>範例外掛</span>
            </button>
            <button type="button" class="ext-btn" @click="handleOpenPluginsFolder">
              <FolderOpen :size="11" />
              <span>開啟資料夾</span>
            </button>
            <button type="button" class="ext-btn" @click="reloadPlugins()">
              <RefreshCw :size="11" />
              <span>重新載入</span>
            </button>
          </div>
        </div>

        <div v-if="pluginsDir" class="ext-path">{{ pluginsDir }}</div>

        <div v-if="externalPlugins && externalPlugins.length" class="ext-list">
          <div
            v-for="ext in externalPlugins"
            :key="ext.id"
            class="ext-row"
            :class="{ hasError: Boolean(ext.error) && !ext.untrusted, untrusted: ext.untrusted }"
          >
            <div class="ext-row-left">
              <span class="kw-badge">/{{ ext.cmd }}</span>
              <span class="ext-runtime">{{ ext.runtime === 'python' ? 'Python' : 'JSON' }}</span>
              <div class="ext-info">
                <span class="ext-name">{{ ext.name }}</span>
                <span class="ext-desc">{{ ext.error ? ext.error : ext.description || ext.fileName }}</span>
                <span v-if="ext.untrusted && ext.sha256" class="ext-sha" :title="ext.filePath">
                  SHA-256 {{ ext.sha256.slice(0, 16) }}…
                </span>
              </div>
            </div>
            <button
              v-if="ext.untrusted"
              type="button"
              class="ext-btn"
              title="外掛有你的完整權限，請確認來源"
              @click="handleTrustPlugin(ext.filePath)"
            >
              <span>信任並啟用</span>
            </button>
            <button
              v-if="!ext.error"
              type="button"
              class="switch sm"
              :class="{ on: isToolEnabled(ext.id) }"
              role="switch"
              :aria-label="ext.name"
              :aria-checked="isToolEnabled(ext.id)"
              @click="toggleLocalTool(ext.id)"
            >
              <span class="switch-thumb" />
            </button>
          </div>
        </div>
        <div v-else class="ext-empty">
          還沒有外掛。把 <code>.py</code> 或 <code>.json</code> 放進資料夾，再按「重新載入」。
        </div>
      </div>
    </div>
  </div>
</template>
