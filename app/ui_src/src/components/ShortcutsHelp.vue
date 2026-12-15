<script setup lang="ts">
import { computed } from 'vue'
import { Keyboard, X } from 'lucide-vue-next'

const props = defineProps<{
  hotkey: string
  translateHotkey: string
  /** '' when the switch hotkey is turned off (the /w command still works) */
  switchHotkey: string
  presetCount: number
}>()

const emit = defineEmits<{ (e: 'close'): void }>()

interface Row {
  keys: string[][] // alternatives, each a key combination
  label: string
}

const split = (combo: string) =>
  combo
    .split('+')
    .map((k) => k.trim())
    .filter(Boolean)

const groups = computed<{ title: string; note?: string; rows: Row[] }[]>(() => [
  {
    title: '全域熱鍵',
    note: '在任何程式中都有效，可在設定 → 熱鍵與效能修改',
    rows: [
      { keys: [split(props.hotkey || 'Alt+Space')], label: '喚出 / 隱藏 Flit' },
      { keys: [split(props.translateHotkey || 'Alt+E')], label: '翻譯目前反白的文字' },
      ...(props.switchHotkey
        ? [{ keys: [split(props.switchHotkey)], label: '打字切換視窗（再按一次往下選）' }]
        : []),
    ],
  },
  {
    title: '切換視窗',
    note: props.switchHotkey ? `按 ${props.switchHotkey}，或在輸入框打 /w` : '在輸入框打 /w',
    rows: [
      { keys: [['Enter']], label: '切換到選取的視窗' },
      { keys: [['Ctrl', 'Enter']], label: '切過去並貼上最新回覆' },
      { keys: [['Shift', 'Enter']], label: '把視窗拉到這個螢幕' },
      { keys: [['Alt', '1–9']], label: '直接切到第 N 個視窗' },
      { keys: [['Esc']], label: '回到聊天，輸入框內容會還原' },
    ],
  },
  {
    title: '回覆',
    rows: [
      { keys: [['Ctrl', 'Shift', 'C']], label: '複製最新回覆' },
      { keys: [['Ctrl', 'Shift', 'V']], label: '貼回上一個視窗' },
      { keys: [['Ctrl', 'Shift', 'R']], label: '朗讀最新回覆' },
      { keys: [['Ctrl', 'L']], label: '清空目前對話' },
    ],
  },
  {
    title: '搜尋與操作電腦',
    note: '允許 / 拒絕回答最早一張等待中的確認卡片；Enter 不會允許',
    rows: [
      { keys: [['Ctrl', 'Shift', 'S']], label: '開關網路搜尋' },
      { keys: [['Ctrl', 'Shift', 'D']], label: '開關操作電腦' },
      { keys: [['Ctrl', 'Shift', 'Y']], label: '允許' },
      { keys: [['Ctrl', 'Shift', 'N']], label: '拒絕' },
    ],
  },
  {
    title: '主題與模型',
    rows: [
      {
        keys: [['Ctrl', props.presetCount > 1 ? `1–${Math.min(9, props.presetCount)}` : '1']],
        label: '切換到第 N 個主題分頁',
      },
      { keys: [['Ctrl', 'M']], label: '開啟模型選單' },
      { keys: [['Ctrl', 'Shift', 'E']], label: '切換思考強度' },
    ],
  },
  {
    title: '輸入框',
    rows: [
      { keys: [['Enter']], label: '送出' },
      { keys: [['Shift', 'Enter']], label: '換行' },
      { keys: [['↑'], ['↓']], label: '叫回之前的輸入' },
      { keys: [['/']], label: '快捷網址與擴充工具（Tab 補完）' },
      { keys: [['1–9']], label: '對反白文字執行第 N 個動作' },
    ],
  },
  {
    title: '視窗',
    rows: [
      { keys: [['Ctrl', '+'], ['Ctrl', '−']], label: '放大 / 縮小（或 Ctrl + 滾輪）' },
      { keys: [['Ctrl', '0']], label: '重設縮放' },
      { keys: [['F11']], label: '全螢幕' },
      { keys: [['Esc']], label: '關閉選單，或隱藏視窗' },
      { keys: [['F1'], ['Ctrl', '/']], label: '快捷鍵說明' },
    ],
  },
])
</script>

<template>
  <div class="shortcuts-backdrop" @click="emit('close')">
    <div
      class="shortcuts-card qc-modal-in"
      role="dialog"
      aria-modal="true"
      aria-label="快捷鍵說明"
      @click.stop
    >
      <header class="sc-head">
        <Keyboard :size="15" />
        <span class="sc-title">快捷鍵</span>
        <button type="button" class="sc-close" title="關閉 (Esc)" aria-label="關閉" @click="emit('close')">
          <X :size="14" />
        </button>
      </header>
      <div class="sc-body">
        <section v-for="g in groups" :key="g.title" class="sc-group">
          <div class="sc-group-title">
            <span>{{ g.title }}</span>
            <small v-if="g.note">{{ g.note }}</small>
          </div>
          <div v-for="row in g.rows" :key="row.label" class="sc-row">
            <span class="sc-label">{{ row.label }}</span>
            <span class="sc-keys">
              <template v-for="(combo, ci) in row.keys" :key="ci">
                <span v-if="ci > 0" class="sc-or">/</span>
                <span v-for="k in combo" :key="k" class="kbd">{{ k }}</span>
              </template>
            </span>
          </div>
        </section>
      </div>
    </div>
  </div>
</template>

<style scoped>
.shortcuts-backdrop {
  position: fixed;
  inset: 0;
  z-index: 3000;
  display: flex;
  align-items: center;
  justify-content: center;
  padding: 16px;
  background: rgba(0, 0, 0, 0.45);
}

.shortcuts-card {
  width: min(560px, 100%);
  max-height: 100%;
  display: flex;
  flex-direction: column;
  border-radius: 14px;
  background: var(--bg-popover);
  background-image: var(--grain);
  border: 1px solid var(--border-subtle);
  box-shadow: var(--shadow-modal), var(--specular);
  overflow: hidden;
}

.sc-head {
  display: flex;
  align-items: center;
  gap: 8px;
  padding: 12px 14px;
  border-bottom: 1px solid var(--border-subtle);
  color: var(--skin-accent);
  flex-shrink: 0;
}

.sc-title {
  flex: 1;
  font-size: 14px;
  font-weight: 600;
  color: var(--text-primary);
}

.sc-close {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 26px;
  height: 26px;
  border: none;
  border-radius: 7px;
  background: transparent;
  color: var(--text-muted);
  cursor: pointer;
}

.sc-close:hover {
  background: var(--bg-hover);
  color: var(--text-primary);
}

.sc-body {
  overflow-y: auto;
  padding: 6px 14px 14px;
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(240px, 1fr));
  gap: 4px 20px;
}

.sc-group {
  min-width: 0;
}

.sc-group-title {
  display: flex;
  flex-direction: column;
  gap: 1px;
  padding: 10px 0 4px;
  font-size: 11px;
  font-weight: 600;
  color: var(--text-muted);
}

.sc-group-title small {
  font-weight: 400;
  font-size: 10.5px;
}

.sc-row {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
  padding: 5px 0;
  border-bottom: 1px solid var(--border-subtle);
}

.sc-row:last-child {
  border-bottom: none;
}

.sc-label {
  min-width: 0;
  font-size: 12.5px;
  color: var(--text-secondary);
}

.sc-keys {
  display: inline-flex;
  align-items: center;
  gap: 3px;
  white-space: nowrap;
  flex-shrink: 0;
}

.sc-or {
  margin: 0 2px;
  font-size: 11px;
  color: var(--text-muted);
}
</style>
