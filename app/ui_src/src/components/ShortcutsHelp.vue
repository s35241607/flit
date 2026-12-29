<script setup lang="ts">
import { computed } from 'vue'
import { Keyboard } from 'lucide-vue-next'
import OverlayModal from './OverlayModal.vue'

const props = defineProps<{
  hotkey: string
  translateHotkey: string
  /** '' when the switch hotkey is turned off (the /w command still works) */
  switchHotkey: string
  /** '' when the capture hotkey is turned off */
  captureHotkey: string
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
    note: '在任何程式中都有效，可在設定 → 快捷鍵修改',
    rows: [
      { keys: [split(props.hotkey || 'Alt+Space')], label: '喚出 / 隱藏 Flit' },
      ...(props.translateHotkey
        ? [{ keys: [split(props.translateHotkey)], label: '反白文字快選動作（工具列出現後再按一次：執行第一個動作）' },
            { keys: [['S']], label: '工具列出現後：朗讀反白的文字' },
            { keys: [['Enter']], label: '改寫對照：取代原文；直接給的答案：複製' },
            { keys: [['Tab']], label: '直接給的答案：改用動作列' }]
        : []),
      ...(props.switchHotkey
        ? [{ keys: [split(props.switchHotkey)], label: '打字切換視窗（再按一次往下選）' }]
        : []),
      ...(props.captureHotkey
        ? [{ keys: [split(props.captureHotkey)], label: '框選畫面：標出文字、編輯圖片、翻譯或提問' }]
        : []),
    ],
  },
  ...(props.captureHotkey
    ? [
        {
          title: '框選畫面',
          note: `按 ${props.captureHotkey} 框選之後`,
          rows: [
            { keys: [['Enter']], label: '翻譯' },
            { keys: [['1–4']], label: '翻譯、朗讀、複製文字、提問' },
            { keys: [['R'], ['A'], ['P'], ['L']], label: '方框、箭頭、畫筆、螢光筆' },
            { keys: [['N'], ['T'], ['M'], ['S']], label: '步驟編號、文字、馬賽克、聚光燈' },
            { keys: [['V']], label: '選取：放下工具，點標註來調整' },
            { keys: [['C'], ['['], [']'], ['B']], label: '下一個顏色、變小、變大（或滾輪）、文字樣式' },
            { keys: [['Ctrl', 'D'], ['Delete']], label: '再放一個一樣的 / 刪除點選的標註' },
            { keys: [['Shift'], ['Alt']], label: '畫的時候按住：對齊形狀 / 不貼齊文字' },
            { keys: [['H']], label: '遮住找到的個資' },
            { keys: [['方向鍵']], label: '微調框的位置（加 Shift 調大小），或移動點選的標註' },
            { keys: [['Ctrl', 'Z'], ['Ctrl', 'Y']], label: '復原 / 重做' },
            { keys: [['Ctrl', 'C'], ['Ctrl', 'S']], label: '複製 / 儲存圖片' },
          ],
        },
      ]
    : []),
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
      { keys: [['Ctrl', 'Shift', 'Q']], label: '引用選取的回覆文字來追問' },
      { keys: [['Ctrl', 'Shift', 'C']], label: '複製最新回覆' },
      { keys: [['Ctrl', 'Shift', 'V']], label: '貼回上一個視窗' },
      { keys: [['Ctrl', 'Shift', 'R']], label: '朗讀最新回覆' },
      { keys: [['Ctrl', 'L']], label: '清空目前對話' },
      { keys: [['Ctrl', 'Z']], label: '復原剛清空的對話（10 秒內）' },
      { keys: [['Ctrl', 'H']], label: '開關對話紀錄' },
      { keys: [['Alt', '←'], ['Alt', '→']], label: '移動表格欄位（表頭聚焦時）' },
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
        label: '切換到第 N 個分頁',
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
      { keys: [['=']], label: '本地計算機（例：= 1280 * 1.05）' },
      { keys: [['1–9']], label: '對反白文字執行第 N 個動作（輸入框為空時）' },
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
  <OverlayModal title="快捷鍵" label="快捷鍵說明" :width="560" @close="emit('close')">
    <template #icon><Keyboard :size="15" /></template>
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
  </OverlayModal>
</template>

<style scoped>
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
