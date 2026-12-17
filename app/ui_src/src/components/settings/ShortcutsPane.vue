<script setup lang="ts">
import { ref, computed, watch } from 'vue'
import {
  Plus,
  Trash2,
  ChevronDown,
  ExternalLink,
} from 'lucide-vue-next'
import { COMPANY_SHORTCUT_TEMPLATES, resolveShortcutUrl } from '../../utils/webShortcuts'
import { type WebShortcut } from '../../types'
import { useSettingsContext } from './context'
import { callApi, hasBridge } from '../../utils/bridge'

const { draft, menuCloseTick } = useSettingsContext()

const selectedShortcutId = ref<string>(draft.value.webShortcuts[0]?.id || '')

const showTemplateMenu = ref(false)

const showShortcutAdvanced = ref(false)
const testQuery = ref('Vue 3')

const selectedShortcut = computed<WebShortcut | undefined>(() =>
  draft.value.webShortcuts.find((s) => s.id === selectedShortcutId.value)
)

const selectedShortcutPreview = computed(() => {
  if (!selectedShortcut.value) return ''
  return resolveShortcutUrl(selectedShortcut.value, testQuery.value)
})

watch(selectedShortcut, (sc) => {
  if (!sc) return
  showShortcutAdvanced.value = Boolean(sc.autoPattern?.trim())
  testQuery.value = sc.autoPattern?.includes('-') ? 'PROJ-123' : sc.autoPattern?.includes('#') ? '#12345' : 'Vue 3'
})

function addWebShortcut(template?: Omit<WebShortcut, 'id'>) {
  const id = `ws-${Date.now()}-${Math.random().toString(36).slice(2, 5)}`
  const item: WebShortcut = template
    ? { id, ...template }
    : {
        id,
        keyword: 'my',
        name: '自訂網址',
        urlTemplate: 'https://example.com/search?q={q}',
        homeUrl: '',
        autoPattern: '',
      }
  draft.value.webShortcuts.push(item)
  selectedShortcutId.value = id
  showTemplateMenu.value = false
}

function deleteWebShortcut(id: string) {
  const idx = draft.value.webShortcuts.findIndex((s) => s.id === id)
  if (idx === -1) return
  draft.value.webShortcuts.splice(idx, 1)
  selectedShortcutId.value = draft.value.webShortcuts[Math.max(0, idx - 1)]?.id || ''
}

function appendUrlToken(token: '{q}' | '{raw}') {
  if (!selectedShortcut.value) return
  selectedShortcut.value.urlTemplate = `${selectedShortcut.value.urlTemplate}${token}`
}

function testOpenShortcut() {
  const url = selectedShortcutPreview.value
  if (!url) return
  if (hasBridge()) {
    void callApi('open_url', url)
  } else {
    window.open(url, '_blank', 'noopener')
  }
}

// Any click inside the modal closes the template menu (its toggle uses @click.stop).
watch(menuCloseTick, () => (showTemplateMenu.value = false))
watch(
  () => draft.value.webShortcuts,
  (list) => {
    if (!list.some((s) => s.id === selectedShortcutId.value)) {
      selectedShortcutId.value = list[0]?.id || ''
    }
  }
)
</script>

<template>
  <div class="pane-body">
    <div class="chip-bar">
      <button
        v-for="sc in draft.webShortcuts"
        :key="sc.id"
        type="button"
        class="entity-chip"
        :class="{ active: sc.id === selectedShortcutId }"
        @click="selectedShortcutId = sc.id"
      >
        <span class="kw-badge">/{{ sc.keyword || '?' }}</span>
        <span>{{ sc.name || '未命名' }}</span>
      </button>

      <button type="button" class="entity-chip add" @click="addWebShortcut()">
        <Plus :size="12" />
        <span>自訂新增</span>
      </button>

      <div class="tpl-anchor" @click.stop>
        <button
          type="button"
          class="entity-chip tpl-trigger"
          :class="{ active: showTemplateMenu }"
          @click="showTemplateMenu = !showTemplateMenu"
        >
          <span>常用範本</span>
          <ChevronDown :size="12" />
        </button>
        <Transition name="qc-pop">
          <div v-if="showTemplateMenu" class="tpl-dropdown">
            <div class="tpl-head">點選即可加入並自訂公司網域</div>
            <button
              v-for="tpl in COMPANY_SHORTCUT_TEMPLATES"
              :key="tpl.keyword"
              type="button"
              class="tpl-item"
              @click="addWebShortcut(tpl)"
            >
              <span class="kw-badge">/{{ tpl.keyword }}</span>
              <span class="tpl-name">{{ tpl.name }}</span>
            </button>
          </div>
        </Transition>
      </div>
    </div>

    <div v-if="selectedShortcut" class="editor-stack">
      <div class="two-col">
        <label class="field">
          <span>顯示名稱</span>
          <input
            v-model="selectedShortcut.name"
            type="text"
            placeholder="例如：Google 搜尋、公司 Jira"
          />
        </label>
        <label class="field">
          <span>觸發指令</span>
          <div class="prefix-input">
            <span class="input-prefix">/</span>
            <input
              v-model="selectedShortcut.keyword"
              type="text"
              placeholder="g、jira、wiki"
            />
          </div>
        </label>
      </div>

      <div class="field">
        <div class="field-head-row">
          <span>搜尋網址模板</span>
          <div class="token-helpers">
            <button
              type="button"
              class="token-pill"
              title="關鍵字（URL 編碼）"
              @click="appendUrlToken('{q}')"
            >
              + {q} 搜尋詞
            </button>
            <button
              type="button"
              class="token-pill"
              title="原文（不編碼）"
              @click="appendUrlToken('{raw}')"
            >
              + {raw} 原文
            </button>
          </div>
        </div>
        <input
          v-model="selectedShortcut.urlTemplate"
          type="text"
          placeholder="https://www.google.com/search?q={q}"
        />
      </div>

      <!-- Interactive Live Preview -->
      <div class="preview-card">
        <div class="preview-top">
          <span class="preview-cmd-label">
            即時預覽：<code>/{{ selectedShortcut.keyword || 'kw' }}</code>
          </span>
          <input
            v-model="testQuery"
            type="text"
            class="preview-test-input"
            placeholder="輸入測試關鍵字"
          />
          <button
            type="button"
            class="preview-open-btn"
            title="開啟測試"
            @click="testOpenShortcut"
          >
            <ExternalLink :size="11" />
            <span>測試開啟</span>
          </button>
        </div>
        <div class="preview-url">{{ selectedShortcutPreview }}</div>
      </div>

      <!-- Collapsible Advanced Options -->
      <div class="adv-box">
        <button
          type="button"
          class="adv-toggle"
          @click="showShortcutAdvanced = !showShortcutAdvanced"
        >
          <span>進階選項（空白首頁・單號自動辨識）</span>
          <ChevronDown :size="13" :class="{ rotated: showShortcutAdvanced }" />
        </button>
        <div v-if="showShortcutAdvanced" class="adv-body">
          <label class="field">
            <span>只打 /{{ selectedShortcut.keyword || '指令' }} 不帶字詞時開啟（選填）</span>
            <input
              v-model="selectedShortcut.homeUrl"
              type="text"
              placeholder="留空會自動開啟該網站首頁"
            />
          </label>
          <div class="field">
            <div class="field-head-row">
              <span>貼上文字自動偵測（正規表示式，選填）</span>
              <div class="token-helpers">
                <button
                  type="button"
                  class="token-pill"
                  @click="selectedShortcut.autoPattern = '^[A-Z]{2,10}-\\d+$'"
                >
                  Jira 單號
                </button>
                <button
                  type="button"
                  class="token-pill"
                  @click="selectedShortcut.autoPattern = '^#\\d{4,7}$'"
                >
                  Redmine #單號
                </button>
              </div>
            </div>
            <input
              v-model="selectedShortcut.autoPattern"
              type="text"
              placeholder="設定後，直接貼上 PROJ-123 免打指令就會出現開啟提示"
            />
          </div>
        </div>
      </div>

      <div class="editor-footer">
        <button
          type="button"
          class="delete-btn"
          @click="deleteWebShortcut(selectedShortcut.id)"
        >
          <Trash2 :size="12" />
          <span>刪除此捷徑</span>
        </button>
      </div>
    </div>
    <div v-else class="empty-editor">
      尚無快捷網址，請點上方「自訂新增」或「常用範本」建立。
    </div>
  </div>
</template>
