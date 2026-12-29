export type ThemeSkin =
  | 'midnight'
  | 'sakura-night'
  | 'cyberpunk'
  | 'matcha'
  | 'espresso'
  | 'aurora'
  | 'oled'
  | 'terminal'
  | 'wine'
  | 'sakura-light'
  | 'nordic'
  | 'cream'
  | 'mint-breeze'
  | 'lavender-mist'
  | 'sunset-peach'
  | 'paper'
  | 'contrast'
  | 'morandi'

export interface SkinMeta {
  id: ThemeSkin
  name: string
  subtitle: string
  previewBg: string
  previewAccent: string
  previewAccent2: string
  isLight: boolean
}

export const THEME_SKINS: SkinMeta[] = [
  // 暗色系 (Dark)
  {
    id: 'midnight',
    name: '午夜藍調',
    subtitle: '沉穩冷冽・極簡深色',
    previewBg: '#0E1117',
    previewAccent: '#60A5FA',
    previewAccent2: '#818CF8',
    isLight: false,
  },
  {
    id: 'sakura-night',
    name: '夜櫻微醺',
    subtitle: '暮紫深空・微光粉櫻',
    previewBg: '#140E16',
    previewAccent: '#F472B6',
    previewAccent2: '#FDA4AF',
    isLight: false,
  },
  {
    id: 'cyberpunk',
    name: '賽博龐克',
    subtitle: '霓虹青紫・夜城電馭',
    previewBg: '#090912',
    previewAccent: '#00F0FF',
    previewAccent2: '#FF2A85',
    isLight: false,
  },
  {
    id: 'matcha',
    name: '抹茶靜謐',
    subtitle: '森墨護眼・翡翠柔光',
    previewBg: '#0E1411',
    previewAccent: '#4ADE80',
    previewAccent2: '#2DD4BF',
    isLight: false,
  },
  {
    id: 'espresso',
    name: '焦糖拿鐵',
    subtitle: '暖烘深焙・琥珀微金',
    previewBg: '#14100E',
    previewAccent: '#F59E0B',
    previewAccent2: '#FB923C',
    isLight: false,
  },
  {
    id: 'aurora',
    name: '深海極光',
    subtitle: '極夜靛海・青紫極光',
    previewBg: '#0A0F18',
    previewAccent: '#2DD4BF',
    previewAccent2: '#818CF8',
    isLight: false,
  },
  // 亮色系 (Light)
  {
    id: 'oled',
    name: '純黑極簡',
    subtitle: 'OLED 純黑・黑白單色',
    previewBg: '#000000',
    previewAccent: '#F0F0F0',
    previewAccent2: '#9CA3AF',
    isLight: false,
  },
  {
    id: 'terminal',
    name: '復古終端',
    subtitle: '磷光綠字・等寬字型',
    previewBg: '#040904',
    previewAccent: '#4AF626',
    previewAccent2: '#FFB000',
    isLight: false,
  },
  {
    id: 'wine',
    name: '酒紅絲絨',
    subtitle: '勃艮第紅・金色點綴',
    previewBg: '#13090C',
    previewAccent: '#F43F5E',
    previewAccent2: '#E8B04B',
    isLight: false,
  },
  {
    id: 'sakura-light',
    name: '春櫻粉白',
    subtitle: '柔和花瓣・清透淺粉',
    previewBg: '#FFF7FA',
    previewAccent: '#EC4899',
    previewAccent2: '#F9A8D4',
    isLight: true,
  },
  {
    id: 'nordic',
    name: '北歐純白',
    subtitle: '極淨紙感・俐落鈷藍',
    previewBg: '#F7F8FA',
    previewAccent: '#2563EB',
    previewAccent2: '#60A5FA',
    isLight: true,
  },
  {
    id: 'cream',
    name: '奶霜燕麥',
    subtitle: '溫潤米紙・暖陶閱讀',
    previewBg: '#FAF6F0',
    previewAccent: '#D97706',
    previewAccent2: '#F59E0B',
    isLight: true,
  },
  {
    id: 'mint-breeze',
    name: '晴空薄荷',
    subtitle: '冰川清透・湖水薄荷',
    previewBg: '#F4FBF8',
    previewAccent: '#0D9488',
    previewAccent2: '#34D399',
    isLight: true,
  },
  {
    id: 'lavender-mist',
    name: '薰衣草霧',
    subtitle: '淡紫晨霧・溫柔鳶尾',
    previewBg: '#F8F6FE',
    previewAccent: '#7C3AED',
    previewAccent2: '#A78BFA',
    isLight: true,
  },
  {
    id: 'sunset-peach',
    name: '日落暖橘',
    subtitle: '柔杏暖白・蜜桃珊瑚',
    previewBg: '#FFF8F4',
    previewAccent: '#EA580C',
    previewAccent2: '#FB923C',
    isLight: true,
  },
  {
    id: 'paper',
    name: '紙本墨韻',
    subtitle: '宣紙墨字・朱印襯線',
    previewBg: '#F2EEE6',
    previewAccent: '#B42318',
    previewAccent2: '#1F1C18',
    isLight: true,
  },
  {
    id: 'contrast',
    name: '高對比',
    subtitle: '純白純黑・清晰易讀',
    previewBg: '#FFFFFF',
    previewAccent: '#0039B3',
    previewAccent2: '#000000',
    isLight: true,
  },
  {
    id: 'morandi',
    name: '莫蘭迪',
    subtitle: '低飽和灰・霧感柔和',
    previewBg: '#EEEBE7',
    previewAccent: '#566985',
    previewAccent2: '#B08C8C',
    isLight: true,
  },
]

export interface QuotaBucket {
  id: string
  name: string
  window: string
  percent: number | null
  resetTime: string
  description: string
}

export interface QuotaGroup {
  name: string
  description: string
  buckets: QuotaBucket[]
  /** Which engine this quota belongs to (absent = Antigravity). */
  engine?: ModelEngine
  /** ok = connected; disconnected = not logged in / no key; payg = pay-as-you-go. */
  status?: 'ok' | 'disconnected' | 'payg'
}

export interface Preset {
  id: string
  name: string
  icon: string
  accent: string
  description: string
  systemPrompt: string
  model: string
  starters: string[]
  /** Claude Code may search the web when an answer needs current information (opt-in). */
  webSearch?: boolean
  /** Claude Code may run commands and change files in workFolder, each change approved
   *  by the user (opt-in; never imported or exported). */
  computerAccess?: boolean
  /** Host-owned: set only through the native folder dialog (pick_work_folder). */
  workFolder?: string
}

/** File types the agy CLI's view_file can read (Office binaries are not supported). */
export type AttachmentKind = 'image' | 'pdf' | 'audio' | 'video' | 'text'

/** A pasted / dropped / picked file (historically images only, hence the name). */
export interface ImageAttachment {
  id: string
  dataUrl: string
  name: string
  kind?: AttachmentKind
  size?: number
}

export interface WebShortcut {
  id: string
  keyword: string
  name: string
  urlTemplate: string
  homeUrl: string
  autoPattern: string
}

export interface SelectionAction {
  id: string
  name: string
  description: string
  icon: string
  presetId: string
  outputMode?: 'replace' | 'chat'
  /** 取代原文前先顯示改了哪些字（只在浮動工具列） */
  review?: boolean
  prompt: string
}

export interface CustomSlashPlugin {
  id: string
  cmd: string
  name: string
  description: string
  kind: 'prompt' | 'snippet'
  enabled: boolean
  presetId: string
  template: string
  autoCopy: boolean
}

export interface ExternalPluginMeta {
  id: string
  cmd: string
  name: string
  description: string
  usage: string
  runtime: 'python' | 'json'
  kind?: 'prompt' | 'snippet'
  presetId?: string
  template?: string
  autoCopy?: boolean
  fileName: string
  filePath: string
  error: string | null
  /** Python plugin whose current contents the user has not trusted yet (not executed). */
  untrusted?: boolean
  sha256?: string
}

export interface LocalToolItem {
  label: string
  value: string
  mono?: boolean
  codeLang?: string
  badge?: string
  badgeTone?: 'success' | 'danger' | 'warning' | 'accent'
  swatch?: string
  copyable?: boolean
}

export interface LocalToolResult {
  title: string
  subtitle?: string
  kind: string
  items: LocalToolItem[]
  primaryCopy?: string
}

export interface InstantSuggestion {
  id: string
  kind: 'web' | 'tool'
  badge: string
  title: string
  preview: string
  copyValue?: string
  url?: string
  toolResult?: LocalToolResult
  swatch?: string
}

/** One finished turn as saved in <data>/history (attachments: file names only). */
export interface HistoryRecord {
  conv: string
  preset: string
  presetName: string
  model: string
  ts: number
  user: string
  assistant: string
  attachments?: string[]
  /** The reply this record saves: the host attaches its tool calls (never the page). */
  messageId?: string
  incomplete?: IncompleteKind
  /** Read back from history: what the turn did with computer access. */
  tools?: { kind: ToolKind; tool: string; summary: string; status: ToolCallStatus }[]
}

/** Why an API cut a reply short (cut_short.py CUT_KINDS). */
export type IncompleteKind = 'length' | 'context' | 'safety' | 'recitation' | 'ended' | 'other'

export type HistoryTurn = HistoryRecord

/** save_text_file / export_settings: the user picks the path in a native save dialog. */
export interface FileExportResult {
  ok: boolean
  cancelled?: boolean
  error?: string
  /** File name written (no folder). */
  name?: string
}

/** search_history result: one row per conversation, its latest matching turn. */
export interface HistoryRow {
  conv: string
  preset: string
  presetName: string
  model: string
  ts: number
  title: string
  snippet: string
}

/** `lang` is set for a Chinese word: it lists translations instead of an entry. */
export interface QuickTerm {
  word: string
  term: string
  lang: string
}

export interface ChatMessage {
  id: string
  role: 'user' | 'assistant'
  content: string
  actionLabel?: string
  toolResult?: LocalToolResult
  images?: ImageAttachment[]
  streaming?: boolean
  /** A word's translation that came before the rest of its entry. */
  quick?: QuickTerm
  error?: boolean
  durationSeconds?: number
  totalTokens?: number
  /** Stopped by the user: the engine never kept this reply as context. */
  stopped?: boolean
  /** The API ended this reply before it was complete, and why (utils/incomplete.ts). */
  incomplete?: IncompleteKind
  timestamp: number
  /** User messages: what was actually sent, so the reply can be regenerated. */
  request?: { prompt: string; images?: ImageAttachment[] }
  /** The reply's current web search step, until its text continues. */
  activity?: SearchActivity
  /** The reply's web searches in order, each in its latest state. */
  searchSteps?: SearchActivity[]
  /** Where the reply's searches and tool calls happened (utils/replySteps.ts). */
  steps?: ReplyStep[]
  /** Computer access: what the reply did (or tried), in order. */
  tools?: ToolCall[]
  /** Computer access: actions waiting for the user, oldest first. */
  approvals?: PendingApproval[]
}

export type ToolKind = 'command' | 'read' | 'find' | 'grep' | 'write' | 'edit' | 'search' | 'other'
export type ToolCallStatus =
  | 'running'
  | 'asking'
  | 'done'
  | 'failed'
  | 'denied'
  | 'blocked'
  | 'expired'
  | 'cancelled'

/** One tool call of a reply, from the host's `tool_call` snapshots (shaped like AG-UI's
 *  ToolCallStart / ToolCallResult; each event replaces the state of the same id). */
export interface ToolCall {
  id: string
  name: string
  kind: ToolKind
  /** One line: the command, a path relative to the work folder, or the search query. */
  summary: string
  status: ToolCallStatus
  /** Risk labels: network, outside, delete, install, config. */
  labels: string[]
  /** Why it was blocked: a tool_policy category, 'cli' or 'unapproved'. */
  block: string
  /** Allowed by an earlier "don't ask again in this conversation". */
  remembered: boolean
}

/** What an approval card shows (tool_policy.describe): plain text only. */
export interface ApprovalCardData {
  kind: ToolKind
  tool: string
  command?: string
  /** The model's own description of the command. */
  note?: string
  query?: string
  pattern?: string
  path?: string
  preview?: string
  truncated?: boolean
  lines?: number
  exists?: boolean
  before?: string
  after?: string
  all?: boolean
}

/** An action waiting for the user (the host's `interrupt`, shaped like AG-UI's). */
export interface PendingApproval {
  interruptId: string
  toolCallId: string
  card: ApprovalCardData
  labels: string[]
  /** What "don't ask again in this conversation" would cover; '' when not offered. */
  remember: '' | 'command' | 'edits' | 'search'
  /** Epoch ms after which the host declines it by itself. */
  expiresAt: number
  /** The card's "don't ask again" box is ticked (Ctrl+Shift+Y reads it too). */
  rememberChecked?: boolean
  /** The answer is on its way to the host. */
  sending?: boolean
}

/** One web search of a reply, from the host's `activity` events (shaped like AG-UI's
 *  ActivitySnapshot: each event replaces the state of the same activity id). */
export interface SearchActivity {
  id: string
  status: 'searching' | 'done' | 'failed'
  /** The query the model searched for ('' until its input has streamed in). */
  query: string
  /** Links found; absent when unknown. */
  resultCount?: number
  /** The first links found, as the search service returned them (untrusted text). */
  results?: SearchResultLink[]
}

/** One link a web search found. */
export interface SearchResultLink {
  title: string
  /** http(s) only; opened through open_url. */
  url: string
}

/** Where a search or a tool call happened in a reply: its id and the length of the
 *  reply's text at that moment (the host starts the text after a step on a new
 *  paragraph, so this is always a block boundary). */
export interface ReplyStep {
  kind: 'search' | 'tool'
  id: string
  at: number
}

/** Which backend runs a model; picked by the slug prefix (cc: / capi: / codex:). */
export type ModelEngine = 'agy' | 'claude-code' | 'claude-api' | 'codex' | 'gemini-api'

export const ENGINE_LABELS: Record<ModelEngine, string> = {
  agy: 'Antigravity',
  'claude-code': 'Claude',
  'claude-api': 'Claude API',
  codex: 'Codex',
  'gemini-api': 'Gemini API',
}

export function engineOfModel(slug: string): ModelEngine {
  if (slug.startsWith('cc:')) return 'claude-code'
  if (slug.startsWith('capi:')) return 'claude-api'
  if (slug.startsWith('codex:')) return 'codex'
  if (slug.startsWith('gapi:')) return 'gemini-api'
  return 'agy'
}

export interface ModelOption {
  slug: string
  label: string
  engine?: ModelEngine
  description?: string
  /** Thinking-effort levels selectable as "<slug>@<effort>" (non-Antigravity engines). */
  efforts?: string[]
  defaultEffort?: string
  /** Claude Code models: the installed CLI can search the web (new enough). */
  webSearch?: boolean
  /** Claude Code models: the installed CLI can ask Flit before each action (new enough). */
  computerAccess?: boolean
}

/**
 * full: every effect; reduced: fades only; off: no transitions. Progress indicators
 * (spinners, the stop ring, the streaming cursor) run at every level.
 */
export type MotionLevel = 'full' | 'reduced' | 'off'

export interface AppSettings {
  hotkey: string
  translateHotkey: string
  /** Opens the window switcher; '' turns the hotkey off (the /w command still works). */
  switchHotkey: string
  /** boxes a part of the screen; '' turns it off */
  captureHotkey: string
  selectionActionMode: 'tooltip' | 'menu' | 'direct-translate'
  theme: ThemeSkin
  uiZoom: number
  scaleWindowWithZoom: boolean
  motionLevel: MotionLevel
  /** Per-theme background effects (ThemeAmbience.vue); they run only at full motion. */
  ambientEffects: boolean
  /** Windows 11 acrylic behind the window background (App.vue asks the host via set_glass). */
  glassBackdrop: boolean
  /** The one-time explanation of 操作電腦 has been read (host-kept, never imported). */
  computerIntroSeen?: boolean
  alwaysOnTop: boolean
  /** 對話紀錄 sidebar open beside the chat. */
  historySidebar: boolean
  /** Set by choose_text_model at once, never by a save. */
  textModel: TextModel
  /** A card at the bottom right when a reply ends while Flit is not in front. */
  notifyWhenDone: boolean
  hideOnBlur: boolean
  hideAfterCopy: boolean
  autoSpeakWord: boolean
  quickAnswers: boolean
  idleReclaimMinutes: number
  saveHistory: boolean
  /** Days to keep saved conversations; 0 keeps them forever. */
  historyRetentionDays: number
  launchAtLogin: boolean
  defaultModel: string
  autoCleanConversations: boolean
  prewarmEnabled: boolean
  /** Only what the user typed in this Settings session; stored keys never reach the UI. */
  geminiApiKey: string
  anthropicApiKey: string
  /** Host-provided: a key is stored (encrypted). */
  geminiApiKeySet?: boolean
  anthropicApiKeySet?: boolean
  /** Sent on save to delete the stored key. */
  geminiApiKeyClear?: boolean
  anthropicApiKeyClear?: boolean
  activePresetId: string
  webShortcuts: WebShortcut[]
  selectionActions: SelectionAction[]
  disabledLocalTools: string[]
  customPlugins: CustomSlashPlugin[]
  presets: Preset[]
}

export type WindowMode = 'normal' | 'maximized' | 'fullscreen'

export interface StreamEventPayload {
  type:
    | 'delta'
    /** The translation of a word, there before its entry (`word`, `text`, `lang`). */
    | 'word'
    | 'done'
    | 'error'
    | 'status'
    | 'cleared'
    | 'quota'
    | 'models'
    | 'plugins'
    | 'activity'
    | 'tool_call'
    | 'interrupt'
    | 'interrupt_resolved'
    | 'hotkeys'
  presetId: string
  messageId?: string
  text?: string
  word?: string
  lang?: string
  error?: string
  durationSeconds?: number
  totalTokens?: number
  /** done: why the reply is not whole; '' or absent when it is. */
  incomplete?: IncompleteKind | ''
  statusText?: string
  quota?: QuotaGroup[]
  models?: ModelOption[]
  /** With `models`: the saved default, picked by the host on a fresh install. */
  defaultModel?: string
  plugins?: ExternalPluginMeta[]
  /** activity: 'SEARCH' for a web search step */
  activityType?: string
  activityId?: string
  content?: { status?: string; query?: string; resultCount?: number; results?: unknown }
  /** tool_call / interrupt / interrupt_resolved */
  toolCallId?: string
  toolCallName?: string
  kind?: string
  summary?: string
  status?: string
  labels?: string[]
  block?: string
  remembered?: boolean
  interruptId?: string
  reason?: string
  card?: Partial<ApprovalCardData>
  remember?: string
  expiresAt?: number
  /** interrupt_resolved: approved, denied, expired or cancelled */
  outcome?: string
  /** hotkeys: pushed once global hotkeys finish registering after startup */
  hotkeyActive?: boolean
  hotkeyError?: string | null
  translateHotkeyActive?: boolean
  translateHotkeyError?: string | null
  switchHotkeyActive?: boolean
  switchHotkeyError?: string | null
  captureHotkeyActive?: boolean
  captureHotkeyError?: string | null
}

export interface HostActionPayload {
  type:
    | 'translateSelection'
    | 'selectionAction'
    | 'runSelectionAction'
    | 'continueSelectionResult'
    | 'askAboutPicture'
    | 'openWindowSwitcher'
    | 'openSettings'
    | 'openPreset'
  /** askAboutPicture: a ready question to send with the picture, '' to wait for the user's */
  text?: string
  /** askAboutPicture, continueSelectionResult: the boxed part of the screen */
  dataUrl?: string
  /** openPreset: a completion notice was clicked */
  presetId?: string
  actionId?: string
  /** continueSelectionResult: the tooltip result and the action that produced it */
  result?: string
  actionName?: string
  hasPrevWindow?: boolean
  /** openWindowSwitcher: the window was just shown, so list the windows afresh
   *  (otherwise the hotkey was pressed again while the switcher is in front) */
  refresh?: boolean
}

/** A window the switcher can go to. The title is shown only, never stored or logged. */
export interface WindowInfo {
  hwnd: number
  title: string
  /** executable name, e.g. "Code.exe" */
  exe: string
  minimized: boolean
  /** on a different monitor than Flit (only with two or more monitors) */
  otherMonitor: boolean
  /** belongs to an elevated program: Windows blocks pasting into it and moving it */
  elevated: boolean
  /** the window the user came from (listed first, as Alt+Tab does) */
  current: boolean
  /** times this program was picked in the switcher, and when last (epoch seconds) */
  uses: number
  lastUsed: number
  /** PNG data URL when already cached; get_window_icons fills in the rest */
  icon: string
}

export type HotkeyStatuses = {
  hotkeyActive: boolean
  hotkeyError: string | null
  translateHotkeyActive: boolean
  translateHotkeyError: string | null
  switchHotkeyActive: boolean
  switchHotkeyError: string | null
  captureHotkeyActive: boolean
  captureHotkeyError: string | null
}

/** What reads the words of a boxed picture (storage.TEXT_MODELS). */
export type TextModel = 'windows' | 'small' | 'medium'

export interface FineTextStatus {
  supported: boolean
  installed: TextModel[]
  /** Bytes to download for a model, with what it needs. */
  sizes: Record<'small' | 'medium', number>
  /** The model `step`, `done`, `total` and `error` are about. */
  target: TextModel | ''
  /** What is going on now; '' when nothing is. */
  step: '' | 'download' | 'install'
  /** Bytes. */
  done: number
  total: number
  error: string
  /** The model picked; one that is not installed leaves the reading to Windows. */
  chosen: TextModel
}

export interface PyWebViewApi {
  get_initial_state: () => Promise<
    {
      settings: AppSettings
      models: ModelOption[]
      quota: QuotaGroup[]
      engineIcons?: Record<string, string>
      externalPlugins: ExternalPluginMeta[]
      pluginsDir: string
      /** Windows offers the acrylic backdrop (Windows 11 22H2 and later) */
      glassSupported?: boolean
      /** Flit's version (brand.APP_VERSION) */
      appVersion?: string
    } & HotkeyStatuses
  >
  send_message: (
    presetId: string,
    messageId: string,
    text: string,
    modelOverride: string,
    images?: ImageAttachment[]
  ) => Promise<{ ok: boolean; error?: string }>
  stop_generation: (presetId: string) => Promise<{ ok: boolean }>
  clear_session: (presetId: string, undoId?: string) => Promise<{ ok: boolean }>
  undo_clear: (presetId: string, undoId: string) => Promise<{ ok: boolean }>
  switch_model: (presetId: string, modelOverride?: string) => Promise<{ ok: boolean }>
  drop_last_turn: (presetId: string) => Promise<{ ok: boolean; dropped?: boolean }>
  save_text_file: (suggestedName: string, text: string) => Promise<FileExportResult>
  export_settings: () => Promise<FileExportResult>
  import_settings: () => Promise<{
    ok: boolean
    cancelled?: boolean
    error?: string
    settings?: Partial<AppSettings>
  }>
  restore_context: (
    presetId: string,
    conv: string
  ) => Promise<{ ok: boolean; turns?: HistoryTurn[]; error?: string }>
  append_history: (record: HistoryRecord) => Promise<boolean>
  search_history: (query: string, limit?: number) => Promise<HistoryRow[]>
  recent_history: (limit?: number) => Promise<HistoryRow[]>
  get_conversation: (conv: string) => Promise<HistoryTurn[]>
  delete_history: (conv: string) => Promise<{ ok: boolean; removed?: number; error?: string }>
  prewarm_preset: (presetId: string, modelOverride?: string) => Promise<void>
  /** Turn the preset's web search on or off (saved by the host). */
  set_web_search: (
    presetId: string,
    on: boolean
  ) => Promise<{ ok: boolean; webSearch?: boolean; error?: string }>
  /** Turn the preset's computer access on (needs a valid work folder) or off. */
  set_computer_access: (
    presetId: string,
    on: boolean
  ) => Promise<{ ok: boolean; computerAccess?: boolean; needsFolder?: boolean; error?: string }>
  /** Choose the preset's work folder in the native folder dialog (saved at once). */
  pick_work_folder: (
    presetId: string
  ) => Promise<{ ok: boolean; workFolder?: string; cancelled?: boolean; error?: string }>
  /** The user's answer on an approval card (each interrupt id works once). */
  resolve_interrupt: (
    presetId: string,
    interruptId: string,
    approved: boolean,
    remember: boolean
  ) => Promise<{ ok: boolean; error?: string }>
  report_graphics: (kind: string, medianMs?: number) => Promise<void>
  save_settings: (settings: AppSettings) => Promise<
    {
      ok: boolean
      geminiApiKeySet: boolean
      anthropicApiKeySet: boolean
      launchAtLogin: boolean
    } & HotkeyStatuses
  >
  preview_theme: (skinId: string) => Promise<void>
  /** Acrylic backdrop on or off; active stays false where Windows cannot show it. */
  set_glass: (on: boolean) => Promise<{ active: boolean }>
  preview_zoom: (zoom: number, scaleWindow?: boolean) => Promise<void>
  set_zoom: (
    zoom: number,
    scaleWindow?: boolean,
    persist?: boolean
  ) => Promise<{ ok: boolean; uiZoom: number; scaleWindowWithZoom: boolean }>
  refresh_quota: () => Promise<QuotaGroup[]>
  /** Lists every engine's models again (sent as a `models` event), then the quota. */
  refresh_models: () => Promise<QuotaGroup[]>
  /** The model picker opened: lists the models again only if a CLI was updated. */
  reload_changed_models: () => Promise<void>
  /** Names of the languages Windows cannot read in a boxed picture; null when unknown. */
  missing_text_languages: () => Promise<string[] | null>
  /** 加強文字辨識 (PP-OCRv6), downloaded on request. */
  fine_text_status: () => Promise<FineTextStatus>
  install_fine_text: (name: TextModel) => Promise<FineTextStatus>
  choose_text_model: (name: TextModel) => Promise<FineTextStatus>
  cancel_fine_text: () => Promise<FineTextStatus>
  remove_fine_text: (name: TextModel) => Promise<FineTextStatus>
  toggle_window_mode: (mode: WindowMode) => Promise<{ mode: WindowMode }>
  set_window_mode: (mode: WindowMode) => Promise<{ mode: WindowMode }>
  start_resize?: (edge: string) => Promise<void>
  start_move?: () => Promise<void>
  hide_window: () => Promise<void>
  set_file_dialog_open: (open: boolean) => Promise<void>
  toggle_always_on_top: (value: boolean) => Promise<boolean>
  set_history_sidebar: (value: boolean) => Promise<void>
  open_login_terminal: () => Promise<void>
  copy_text: (text: string) => Promise<void>
  open_url: (url: string) => Promise<{ ok: boolean; error?: string }>
  paste_to_previous: (text: string) => Promise<{ ok: boolean; error?: string }>
  /** Switchable windows, the one the user came from first. Only listed ones can be targeted. */
  list_windows: () => Promise<{ ok: boolean; windows: WindowInfo[]; error?: string }>
  /** Icons the list is missing, by hwnd (as a string key). */
  get_window_icons: (hwnds: number[]) => Promise<Record<string, string>>
  /** mode 'move-here' first brings the window onto Flit's monitor. Hides Flit on success. */
  switch_window: (
    hwnd: number,
    mode?: '' | 'move-here'
  ) => Promise<{ ok: boolean; error?: string; gone?: boolean }>
  /** gone: the window was closed since the listing */
  paste_to_window: (hwnd: number, text: string) => Promise<{ ok: boolean; error?: string; gone?: boolean }>
  reload_plugins: () => Promise<ExternalPluginMeta[]>
  run_external_plugin: (
    pluginId: string,
    arg?: string
  ) => Promise<{ ok: boolean; result?: LocalToolResult; error?: string }>
  open_plugins_folder: () => Promise<{ ok: boolean; path?: string; error?: string }>
  trust_plugin: (filePath: string) => Promise<{ ok: boolean; error?: string; plugins?: ExternalPluginMeta[] }>
  create_example_plugin: () => Promise<{
    ok: boolean
    path?: string
    plugins?: ExternalPluginMeta[]
    error?: string
  }>
  synthesize_speech: (
    text: string,
    lang?: string,
    slow?: boolean,
    /** Which part of the text; `parts` is what each of them says. */
    index?: number
  ) => Promise<{ ok: boolean; dataUrl?: string; parts?: string[]; error?: string }>
}

declare global {
  interface Window {
    pywebview?: {
      api: PyWebViewApi
    }
    __flitEvent?: (payload: StreamEventPayload) => void
    __flitAction?: (payload: HostActionPayload) => void
    __flitFocus?: () => void
    /** Called by the host right before it hides the window; 1 = the page changed what it shows. */
    __flitWillHide?: () => number
  }
}
