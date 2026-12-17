import type { AppSettings, ModelOption } from './types'
import { DEFAULT_SELECTION_ACTIONS, DEFAULT_WEB_SHORTCUTS } from './utils/webShortcuts'

/** Settings used until the Python host sends the saved ones (and in the browser dev preview). */
export const DEFAULT_SETTINGS: AppSettings = {
  hotkey: 'Alt+Space',
  translateHotkey: 'Alt+E',
  switchHotkey: 'Alt+W',
  selectionActionMode: 'tooltip',
  theme: 'midnight',
  uiZoom: 100,
  scaleWindowWithZoom: true,
  motionLevel: 'full',
  ambientEffects: false,
  glassBackdrop: false,
  computerIntroSeen: false,
  alwaysOnTop: true,
  historySidebar: true,
  notifyWhenDone: true,
  hideOnBlur: true,
  hideAfterCopy: false,
  autoSpeakWord: true,
  idleReclaimMinutes: 30,
  saveHistory: true,
  historyRetentionDays: 30,
  launchAtLogin: false,
  defaultModel: 'gemini-4-hydrogen-low',
  autoCleanConversations: true,
  prewarmEnabled: true,
  geminiApiKey: '',
  anthropicApiKey: '',
  activePresetId: 'translate',
  webShortcuts: JSON.parse(JSON.stringify(DEFAULT_WEB_SHORTCUTS)),
  selectionActions: JSON.parse(JSON.stringify(DEFAULT_SELECTION_ACTIONS)),
  disabledLocalTools: [],
  customPlugins: [],
  presets: [
    {
      id: 'translate',
      name: '翻譯',
      icon: 'languages',
      accent: '#60A5FA',
      description: '中英日自然翻譯、語音發音與獨立複製',
      systemPrompt:
        '你是專業的多語翻譯助手。若使用者輸入非繁體中文，請翻譯成自然流暢的繁體中文（台灣用語）；若輸入繁體中文，請翻譯成自然道地的英文。',
      model: 'gemini-4-hydrogen-low',
      starters: [
        '翻成自然英文：這個功能我下午會補上測試',
        '翻成繁體中文：The deployment rolled back due to a failing health check.',
        "潤飾成更專業的英文 Slack 訊息：sorry I'm late, traffic was crazy",
      ],
      webSearch: false,
      computerAccess: false,
      workFolder: '',
    },
    {
      id: 'casual',
      name: '閒聊',
      icon: 'message-circle',
      accent: '#A78BFA',
      description: '日常快問快答、靈感發想',
      systemPrompt:
        '你是輕鬆、聰明且精簡的繁體中文聊天夥伴。請用自然好讀的方式直接回答，重點明確、不囉嗦。',
      model: 'gemini-4-hydrogen-low',
      starters: [
        '今天晚餐不知道吃什麼，給我 5 個點子',
        '用三句話解釋什麼是量子糾纏',
        '推薦三部適合週末放鬆看的高評價電影',
      ],
      webSearch: false,
      computerAccess: false,
      workFolder: '',
    },
    {
      id: 'code',
      name: '程式快問',
      icon: 'terminal',
      accent: '#34D399',
      description: '語法查詢、正規表示式、除錯速解',
      systemPrompt:
        '你是資深全端工程師，偏好 Vue 3 (TypeScript)、Python (FastAPI) 與 PostgreSQL。請用繁體中文簡潔回答，優先提供可直接複製使用的程式碼範例。',
      model: 'gemini-4-hydrogen-medium',
      starters: [
        '寫一個驗證台灣手機號碼的 Regex',
        'PostgreSQL 怎麼查目前鎖住的 query？',
        'Vue 3 watch 跟 watchEffect 什麼時候該用哪個？',
      ],
      webSearch: false,
      computerAccess: false,
      workFolder: '',
    },
  ],
}

/** Model list shown before `agy models` answers. */
export const DEFAULT_MODELS: ModelOption[] = [
  { slug: 'gemini-4-hydrogen-low', label: 'Gemini 4 Hydrogen (Low)' },
  { slug: 'gemini-4-hydrogen-medium', label: 'Gemini 4 Hydrogen (Medium)' },
  { slug: 'gemini-4-neon-medium', label: 'Gemini 4 Neon (Medium)' },
  { slug: 'gemini-4-neon-high', label: 'Gemini 4 Neon (High)' },
]
