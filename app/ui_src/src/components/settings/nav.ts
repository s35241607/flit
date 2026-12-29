import { nextTick, reactive } from 'vue'
export type NavSection = 'window' | 'appearance' | 'hotkeys' | 'presets' | 'model' | 'selection' | 'slash' | 'data'
/** Which part of a page with parts is shown. */
const FIRST_PARTS: Record<string, string> = { appearance: 'theme', selection: 'text', slash: 'builtin' }
export const part = reactive<Record<string, string>>({ ...FIRST_PARTS })
export const resetParts = () => Object.assign(part, FIRST_PARTS)

/** What the search finds: a setting's name, other words for it and where it is. `key` is
 *  the `data-set` of its row. */
export interface Entry { key: string; label: string; words?: string; page: NavSection; part?: string }
export const ENTRIES: Entry[] = [
  { key: 'alwaysOnTop', label: '永遠置頂', words: '最上層', page: 'window' },
  { key: 'hideOnBlur', label: '點到視窗外時收起', words: '自動隱藏', page: 'window' },
  { key: 'hideAfterCopy', label: '複製回覆後收起', words: '自動隱藏', page: 'window' },
  { key: 'notifyWhenDone', label: '回覆完成時通知', words: '提示', page: 'window' },
  { key: 'launchAtLogin', label: '開機時啟動', words: 'windows 自動啟動', page: 'window' },
  { key: 'dark', label: '暗色主題', words: '外觀 顏色 深色 theme', page: 'appearance', part: 'theme' },
  { key: 'light', label: '亮色主題', words: '外觀 顏色 淺色 theme', page: 'appearance', part: 'theme' },
  { key: 'motion', label: '動畫', words: '效果', page: 'appearance', part: 'effects' },
  { key: 'fx', label: '氛圍特效', words: '櫻花 星空 極光 背景', page: 'appearance', part: 'effects' },
  { key: 'fx', label: '毛玻璃', words: '透明 背景', page: 'appearance', part: 'effects' },
  { key: 'zoom', label: '介面縮放', words: '大小 字體 字級', page: 'appearance', part: 'zoom' },
  { key: 'scaleWindow', label: '視窗跟著縮放', words: '大小', page: 'appearance', part: 'zoom' },
  { key: 'hotkey', label: '顯示或隱藏 Flit', words: '快捷鍵 熱鍵 喚出', page: 'hotkeys' },
  { key: 'translateHotkey', label: '反白動作', words: '快捷鍵 熱鍵 翻譯', page: 'hotkeys' },
  { key: 'captureHotkey', label: '框選畫面', words: '快捷鍵 熱鍵 截圖', page: 'hotkeys' },
  { key: 'switchHotkey', label: '切換視窗', words: '快捷鍵 熱鍵', page: 'hotkeys' },
  { key: 'presetName', label: '分頁名稱與簡介', words: '主題 角色', page: 'presets' },
  { key: 'presetModel', label: '分頁使用的模型', words: 'ai', page: 'presets' },
  { key: 'prompt', label: 'System Prompt', words: '角色 規則 提示詞 回覆元件', page: 'presets' },
  { key: 'webSearch', label: '網路搜尋', words: '上網 claude', page: 'presets' },
  { key: 'computer', label: '操作電腦', words: '工作資料夾 指令 claude', page: 'presets' },
  { key: 'starters', label: '範例問題', words: '快速範例 起始', page: 'presets' },
  { key: 'look', label: '圖示與顏色', words: '徽章', page: 'presets' },
  { key: 'defaultModel', label: '預設模型', words: 'ai 引擎', page: 'model' },
  { key: 'prewarm', label: '提前啟動 AI', words: '預熱 速度', page: 'model' },
  { key: 'idle', label: '閒置後關閉 AI', words: '回收 記憶體', page: 'model' },
  { key: 'gemini', label: 'Gemini 金鑰', words: 'api key google', page: 'model' },
  { key: 'anthropic', label: 'Anthropic 金鑰', words: 'api key claude', page: 'model' },
  { key: 'selMode', label: '反白後的顯示方式', words: '浮動工具列 動作列 自動翻譯', page: 'selection', part: 'text' },
  { key: 'actions', label: '反白動作清單', words: '新增 排序 潤飾 整理', page: 'selection', part: 'text' },
  { key: 'review', label: '先看修改再取代', words: '改寫對照 潤飾 比對 差異 原文', page: 'selection', part: 'text' },
  { key: 'quickAnswers', label: '時間戳記、算式、色碼直接給答案', words: '計算 計算機 顏色 timestamp unix 本地零額度', page: 'selection', part: 'text' },
  { key: 'autoSpeak', label: '單字自動發音', words: '朗讀 語音', page: 'selection', part: 'text' },
  { key: 'fineText', label: '文字辨識模型', words: 'ocr 加強文字辨識 windows 截圖 框選 下載', page: 'selection', part: 'capture' },
  { key: 'languages', label: '文字辨識語言', words: 'ocr 繁體 簡體 英文 日文', page: 'selection', part: 'capture' },
  { key: 'builtin', label: '內建工具', words: '斜線 json base64 jwt 時間 calc', page: 'slash', part: 'builtin' },
  { key: 'custom', label: '自訂指令', words: '斜線 prompt 文字片段 範本', page: 'slash', part: 'custom' },
  { key: 'urls', label: '快捷網址', words: '斜線 google jira 搜尋', page: 'slash', part: 'urls' },
  { key: 'ext', label: '外掛', words: 'python json 擴充 資料夾', page: 'slash', part: 'ext' },
  { key: 'saveHistory', label: '保存對話', words: '紀錄 history', page: 'data' },
  { key: 'retention', label: '保留期間', words: '紀錄 天', page: 'data' },
  { key: 'autoClean', label: '清除 Antigravity 暫存對話', words: 'agy 清理', page: 'data' },
  { key: 'clearHistory', label: '刪除全部對話紀錄', words: '清除', page: 'data' },
  { key: 'export', label: '匯出與匯入設定', words: '備份 還原', page: 'data' },
]
/** Scrolls to a setting a search led to and marks it for a moment. */
export async function pointAt(root: HTMLElement | null, key: string) {
  await nextTick()
  const el = root?.querySelector<HTMLElement>(`[data-set="${key}"]`)
  if (!el) return
  el.scrollIntoView({ block: 'center' })
  el.classList.add('found')
  window.setTimeout(() => el.classList.remove('found'), 1400)
}
