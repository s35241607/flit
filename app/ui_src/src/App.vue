<script setup lang="ts">
import { computed, nextTick, onMounted, onUnmounted, reactive, ref, watch } from 'vue'
import {
  AppWindow,
  ArrowDown,
  ArrowUp,
  Copy,
  CornerDownLeft,
  Eraser,
  ExternalLink,
  Globe,
  History,
  LaptopMinimal,
  ChevronDown,
  FolderSync,
  Power,
  FolderOpen,
  FileAudio,
  FileCode2,
  FileText,
  FileVideo,
  Minus,
  Moon,
  Palette,
  Pin,
  PinOff,
  Plus,
  Puzzle,
  Settings,
  Sun,
  Terminal,
  Wrench,
  X,
} from 'lucide-vue-next'
import MessageBubble from './components/MessageBubble.vue'
import ComputerAccessIntro from './components/ComputerAccessIntro.vue'
import ThemeSkinCard from './components/ThemeSkinCard.vue'
import HistoryPanel from './components/HistoryPanel.vue'
import ShortcutsHelp from './components/ShortcutsHelp.vue'
import PresetIcon from './components/PresetIcon.vue'
import RollingNumber from './components/RollingNumber.vue'
import QuoteButton from './components/QuoteButton.vue'
import SelectionActionBar from './components/SelectionActionBar.vue'
import SettingsModal from './components/SettingsModal.vue'
import type { NavSection } from './components/settings/nav'
import ThemeAmbience from './components/ThemeAmbience.vue'
import WindowSwitcherList from './components/WindowSwitcherList.vue'
import { DEFAULT_SETTINGS, PREVIEW_MODELS } from './defaults'
import {
  ATTACHMENT_ACCEPT,
  ATTACHMENT_KIND_LABEL,
  formatBytes,
  useImageAttachments,
} from './composables/useImageAttachments'
import { joinDrafts, useClearUndo } from './composables/useClearUndo'
import { useQuota } from './composables/useQuota'
import { callApi, hasBridge, onBridgeError } from './utils/bridge'
import { selectedReplyText, splitQuote, withQuote } from './utils/quote'
import { effortLabel, useModelFamilies } from './composables/useModelFamilies'
import ModelSelect from './components/ModelSelect.vue'
import { useSlashCommands } from './composables/useSlashCommands'
import { glideStyle, useGlide } from './composables/useGlide'
import { useWindowSwitcher } from './composables/useWindowSwitcher'
import { MAX_ZOOM, MIN_ZOOM, clampZoom, useZoom } from './composables/useZoom'
import { buildCalcResult, calcExpression } from './utils/localTools'
import {
  REVEAL_INTERVAL_MS,
  ambienceEnabled,
  ambienceKind,
  resolveMotion,
  revealStep,
  takeChars,
} from './utils/motion'
import { typesInField } from './utils/dom'
import { detectSoftwareRendering, graphicsCap, markSlowFrames } from './utils/gpu'
import { FramePacer } from './utils/framePacing'
import { conversationToMarkdown, exportFileName, type ExportTurn } from './utils/conversationMarkdown'
import { composerTextOrigin, planSendFlight } from './utils/sendFlight'
import { parseTranslation, pasteTerm, stripStreamingTags, withTerm } from './utils/translationParser'
import { stopSpeaking, toggleSpeak } from './utils/tts'
import { installTooltips, releaseTooltip } from './utils/tooltip'
import { DEFAULT_SELECTION_ACTIONS, DEFAULT_WEB_SHORTCUTS } from './utils/webShortcuts'
import { searchActivityFrom, webSearchAvailability, webSearchInertReason } from './utils/webSearch'
import { placeStep } from './utils/replySteps'
import { unreadAfterTurn, unreadAfterView } from './utils/unread'
import {
  APPROVAL_ARM_MS,
  anyApprovalSending,
  approvalFrom,
  computerAvailability,
  computerInertReason,
  folderName,
  oldestApproval,
  settleToolCalls,
  toolCallFrom,
  upsertToolCall,
} from './utils/toolCalls'
import {
  THEME_SKINS,
  type AppSettings,
  type ChatMessage,
  type ExternalPluginMeta,
  type HistoryRow,
  type HistoryTurn,
  type HostActionPayload,
  type ImageAttachment,
  type InstantSuggestion,
  type LocalToolResult,
  type ModelOption,
  type MotionLevel,
  type Preset,
  type SelectionAction,
  type StreamEventPayload,
  type ThemeSkin,
  type WindowMode,
  engineOfModel,
} from './types'

const settings = ref<AppSettings>(JSON.parse(JSON.stringify(DEFAULT_SETTINGS)))
const models = ref<ModelOption[]>(import.meta.env.DEV ? [...PREVIEW_MODELS] : [])
const engineIcons = ref<Record<string, string>>({})
const externalPlugins = ref<ExternalPluginMeta[]>([])
const pluginsDir = ref('')

const messagesByPreset = reactive<Record<string, ChatMessage[]>>({})
const streamingByPreset = reactive<Record<string, boolean>>({})
const warmStateByPreset = reactive<Record<string, 'idle' | 'warming' | 'warm'>>({})
const modelOverrideByPreset = reactive<Record<string, string>>({})
// Saved-history conversation id per preset; a new one after 清空對話.
const conversationIdByPreset = reactive<Record<string, string>>({})
function newConversationId(): string {
  return `${Date.now().toString(36)}-${Math.random().toString(36).slice(2, 8)}`
}
// Newest saved conversation per preset, offered as 繼續上次對話 in an empty chat.
const lastConvByPreset = ref<Record<string, HistoryRow>>({})
const historyByPreset = reactive<Record<string, string[]>>({})
const historyCursorByPreset = reactive<Record<string, number>>({})

const inputText = ref('')
const {
  pendingImages,
  isDraggingFile,
  fileInputRef,
  previewImageSrc,
  openImagePreview,
  closeImagePreview,
  openFilePicker,
  handlePaste,
  handleFileInputChange,
  handleDragOver,
  handleDrop,
  addPicture,
  pictureAttachment,
  removePendingImage,
  clearPendingImages,
} = useImageAttachments({ showToast, focusInput })
const clearUndo = useClearUndo(computed(() => activePreset.value.id))
const isMultiline = ref(false)
const showSettings = ref(false)
const settingsPage = ref<NavSection>('window')
function openSettings(page: NavSection = 'window') {
  settingsPage.value = page
  showSettings.value = true
}
const modelSelectRef = ref<InstanceType<typeof ModelSelect> | null>(null)
const showSkinMenu = ref(false)
// 對話紀錄 sidebar: beside the chat when the window is wide enough (remembered in
// settings.historySidebar), else over it as a drawer that closes like a menu. Wide
// enough in layout pixels: at 150% zoom a 740px window lays out 493px, and the title
// bar beside a docked sidebar would no longer fit.
const HISTORY_DOCK_MIN_WIDTH = 700
const viewportWidth = ref(window.innerWidth)
const historyDocked = computed(
  () => viewportWidth.value / ((settings.value.uiZoom || 100) / 100) >= HISTORY_DOCK_MIN_WIDTH
)
const historyOverlay = ref(false)
const showHistory = computed(() =>
  historyDocked.value ? settings.value.historySidebar !== false : historyOverlay.value
)
const activeConversationId = computed(() => conversationIdByPreset[activePreset.value.id] ?? null)

/** The chat on screen named as its 對話紀錄 row is: by its first question, on one line. */
const conversationTitle = computed(() => {
  const first = currentMessages.value.find((m) => m.role === 'user')
  if (!first) return ''
  const text = (first.content || '').replace(/\s+/g, ' ').trim().slice(0, 80)
  return text || (first.images?.length ? '（附件）' : '')
})

/** A cut title shows its whole text as a hint; one that fits has none. Set on hover,
 *  before the hint layer (utils/tooltip.ts, on the document) reads it. */
function hintIfCut(e: PointerEvent) {
  const el = e.currentTarget as HTMLElement
  if (el.scrollWidth > el.clientWidth + 1) el.title = el.textContent?.trim() ?? ''
  else el.removeAttribute('title')
}
function handleViewportResize() {
  viewportWidth.value = window.innerWidth
}
const showShortcuts = ref(false)
const historyPanelRef = ref<InstanceType<typeof HistoryPanel> | null>(null)
const pendingSelection = ref('')
// 引用追問: the passage of a reply the next message is about, per preset like its chat.
const quoteByPreset = reactive<Record<string, string>>({})
const pendingQuote = computed(() => quoteByPreset[activePreset.value.id] ?? '')
const hasPrevWindow = ref(true)
const hotkeyError = ref<string | null>(null)
const translateHotkeyError = ref<string | null>(null)
const switchHotkeyError = ref<string | null>(null)
const captureHotkeyError = ref<string | null>(null)
const needsLogin = ref(false)
const toastText = ref('')
const chatScrollRef = ref<HTMLElement | null>(null)
// True when the user scrolled up away from the latest message (shows 回到最新).
const awayFromBottom = ref(false)
const textareaRef = ref<HTMLTextAreaElement | null>(null)

const activePreset = computed<Preset>(() => {
  return (
    settings.value.presets.find((p) => p.id === settings.value.activePresetId) ||
    settings.value.presets[0]
  )
})

const currentMessages = computed<ChatMessage[]>(() => {
  const pid = activePreset.value?.id || 'default'
  if (!messagesByPreset[pid]) messagesByPreset[pid] = []
  return messagesByPreset[pid]
})

const isStreaming = computed(() => Boolean(streamingByPreset[activePreset.value?.id || '']))
const activeModelSlug = computed(() => {
  const pid = activePreset.value?.id || ''
  return modelOverrideByPreset[pid] || activePreset.value?.model || settings.value.defaultModel
})

const { activeFamily, activeEffort } = useModelFamilies(models, activeModelSlug)

// The composer's globe: the active preset's web search (Claude Code models only).
const webSearchState = computed(() => webSearchAvailability(activeModelSlug.value, models.value))
const webSearchOn = computed(() => activePreset.value?.webSearch === true)
const webSearchTitle = computed(() => {
  if (webSearchState.value === 'outdated') return webSearchInertReason('outdated')
  return webSearchOn.value
    ? '網路搜尋：開 (Ctrl + Shift + S)'
    : '網路搜尋：關 (Ctrl + Shift + S)'
})
let togglingWebSearch = false

async function toggleWebSearch() {
  const preset = activePreset.value
  if (!preset || isStreaming.value || togglingWebSearch) return
  if (webSearchState.value === 'outdated') {
    showToast(webSearchInertReason('outdated'))
    return
  }
  const next = !webSearchOn.value
  if (hasBridge()) {
    togglingWebSearch = true
    const res = await callApi('set_web_search', preset.id, next)
    togglingWebSearch = false
    if (!res) return
    if (!res.ok) {
      showToast(res.error || '無法切換網路搜尋')
      return
    }
  }
  preset.webSearch = next
  showToast(next ? '已開啟網路搜尋' : '已關閉網路搜尋')
  focusInput()
}

// The composer's 操作電腦 switch: the active preset's computer access (Claude Code only),
// with its work folder beside it. The folder is chosen in the native dialog only.
const computerState = computed(() => computerAvailability(activeModelSlug.value, models.value))
const computerOn = computed(
  () => activePreset.value?.computerAccess === true && Boolean(activePreset.value?.workFolder)
)
const computerFolder = computed(() => folderName(activePreset.value?.workFolder))
const computerTitle = computed(() => {
  if (computerState.value === 'outdated') return computerInertReason('outdated')
  return computerOn.value
    ? '操作電腦：開 (Ctrl + Shift + D)'
    : '操作電腦：關 (Ctrl + Shift + D)'
})
const showComputerIntro = ref(false)
const computerMenuOpen = ref(false)
let togglingComputer = false

// The menu belongs to the button it opened from: it closes when that button goes away.
watch([computerOn, () => activePreset.value?.id, isStreaming], () => {
  computerMenuOpen.value = false
})

async function turnComputerOffFromMenu() {
  computerMenuOpen.value = false
  await setComputerAccess(false)
}

async function toggleComputerAccess() {
  if (!activePreset.value || isStreaming.value || togglingComputer) return
  if (computerState.value === 'outdated') {
    showToast(computerInertReason('outdated'))
    return
  }
  if (computerOn.value) {
    await setComputerAccess(false)
  } else if (!settings.value.computerIntroSeen) {
    showComputerIntro.value = true
  } else {
    await turnComputerOn()
  }
}

async function confirmComputerIntro() {
  showComputerIntro.value = false
  await turnComputerOn()
}

/** Ask for a folder first when the preset has none, then turn it on. */
async function turnComputerOn() {
  const preset = activePreset.value
  if (!preset) return
  if (!preset.workFolder && !(await pickWorkFolder(preset.id))) {
    focusInput()
    return
  }
  await setComputerAccess(true)
}

/** The native folder dialog; the host checks and saves the folder. '' when none was set. */
async function pickWorkFolder(presetId: string): Promise<string> {
  if (!hasBridge()) {
    const demo = 'C:\\Users\\you\\Projects\\demo' // dev preview
    applyWorkFolder(presetId, demo)
    return demo
  }
  togglingComputer = true
  const res = await callApi('pick_work_folder', presetId)
  togglingComputer = false
  if (!res) return ''
  if (!res.ok) {
    if (!res.cancelled) showToast(res.error || '無法使用這個資料夾')
    return ''
  }
  applyWorkFolder(presetId, res.workFolder || '')
  return res.workFolder || ''
}

function applyWorkFolder(presetId: string, folder: string) {
  const preset = settings.value.presets.find((p) => p.id === presetId)
  if (preset) preset.workFolder = folder
}

async function setComputerAccess(on: boolean, retried = false): Promise<void> {
  const preset = activePreset.value
  if (!preset) return
  if (hasBridge()) {
    togglingComputer = true
    const res = await callApi('set_computer_access', preset.id, on)
    togglingComputer = false
    if (!res) return
    if (!res.ok) {
      showToast(res.error || '無法切換操作電腦')
      // The saved folder can no longer be used (moved, deleted): choose another.
      if (on && res.needsFolder && !retried && (await pickWorkFolder(preset.id))) {
        await setComputerAccess(true, true)
      }
      return
    }
  }
  preset.computerAccess = on
  if (on) settings.value.computerIntroSeen = true
  showToast(on ? `已開啟操作電腦：${computerFolder.value}` : '已關閉操作電腦')
  focusInput()
}

async function changeWorkFolder() {
  computerMenuOpen.value = false
  const preset = activePreset.value
  if (!preset || isStreaming.value || togglingComputer) return
  const folder = await pickWorkFolder(preset.id)
  if (folder) showToast(`工作資料夾改成：${folderName(folder)}`)
  focusInput()
}

/** The conversation's oldest card still waiting: Ctrl+Shift+Y / N answer it. */
const firstApprovalId = computed(() => oldestApproval(currentMessages.value)?.approval.interruptId || '')
/** When the card those keys answer last changed (they wait APPROVAL_ARM_MS after it). */
let firstApprovalSince = 0
watch(firstApprovalId, () => {
  firstApprovalSince = performance.now()
})

/** Whether a card can be read where it is: all of it inside the chat (or, for a card
 *  taller than the chat, its buttons). One that is not is scrolled into view. */
function approvalInView(interruptId: string): boolean {
  const canvas = chatScrollRef.value
  const el = canvas?.querySelector<HTMLElement>(`[data-interrupt-id="${CSS.escape(interruptId)}"]`)
  if (!canvas || !el) return false
  const r = el.getBoundingClientRect()
  const c = canvas.getBoundingClientRect()
  const fits = r.height <= c.height
  const inView = fits ? r.top >= c.top - 1 && r.bottom <= c.bottom + 1 : r.bottom <= c.bottom + 1 && r.bottom > c.top
  if (!inView) el.scrollIntoView({ block: fits ? 'nearest' : 'end' })
  return inView
}
const waitingForApproval = computed(() =>
  currentMessages.value.some((m) => m.streaming && m.approvals?.length)
)

/** A preset whose reply waits for an approval (its tab shows it from any other tab). */
function presetWaiting(pid: string): boolean {
  return (messagesByPreset[pid] || []).some((m) => m.streaming && m.approvals?.length)
}

function findApproval(interruptId: string) {
  for (const [pid, list] of Object.entries(messagesByPreset)) {
    for (const msg of list) {
      const approval = msg.approvals?.find((a) => a.interruptId === interruptId)
      if (approval) return { pid, msg, approval }
    }
  }
  return null
}

function setApprovalRemember(interruptId: string, checked: boolean) {
  const found = findApproval(interruptId)
  if (found) found.approval.rememberChecked = checked
}

/** The user's answer on a card. The page sends only the card's id and the answer. */
async function resolveApproval(interruptId: string, approved: boolean) {
  const found = findApproval(interruptId)
  if (!found || found.approval.sending) return
  const { pid, msg, approval } = found
  const remember = approved && approval.remember !== '' && approval.rememberChecked === true
  approval.sending = true
  if (!hasBridge()) {
    // Dev preview: answer the way the host does.
    msg.approvals = msg.approvals?.filter((a) => a.interruptId !== interruptId)
    const call = msg.tools?.find((t) => t.id === approval.toolCallId)
    if (call) msg.tools = upsertToolCall(msg.tools, { ...call, status: approved ? 'running' : 'denied' })
    return
  }
  const res = await callApi('resolve_interrupt', pid, interruptId, approved, remember)
  if (!res) {
    approval.sending = false // not delivered: the card stays and can be answered again
    return
  }
  if (!res.ok) {
    // It ended already (expired, or the turn stopped).
    msg.approvals = msg.approvals?.filter((a) => a.interruptId !== interruptId)
    if (res.error) showToast(res.error)
  }
  // Otherwise the host's interrupt_resolved event removes the card.
}


const activeSkin = computed(() => {
  return THEME_SKINS.find((s) => s.id === settings.value.theme) || THEME_SKINS[0]
})

const darkSkins = computed(() => THEME_SKINS.filter((s) => !s.isLight))
const lightSkins = computed(() => THEME_SKINS.filter((s) => s.isLight))

const {
  quotaGroups,
  refreshingQuota,
  handleRefreshQuota,
  handleRefreshModels,
  setQuota,
  quotaAgeMs,
} = useQuota()

const {
  zoomPreviewDirty,
  applyZoom,
  adjustZoom,
  resetZoom,
  previewZoom: handlePreviewZoom,
  revertZoomPreview,
} = useZoom(settings, showToast)

// Theme, motion level, ambient effects and glass (further down) shown while Settings is
// open but not saved (null = the saved one).
const themePreview = ref<ThemeSkin | null>(null)
const motionPreview = ref<MotionLevel | null>(null)
const ambiencePreview = ref<boolean | null>(null)

function handlePreviewTheme(skinId: ThemeSkin) {
  themePreview.value = skinId
  const generation = themeGeneration
  void withThemeReveal(() => {
    // Runs a frame later: a cancel or save in between has the last word.
    if (generation === themeGeneration) document.documentElement.setAttribute('data-theme', skinId)
  })
  void callApi('preview_theme', skinId)
}

// Position of the last press: where a theme change spreads from.
let lastPointer: { x: number; y: number } | null = null
// Bumped by applyTheme(), so a preview still waiting for its frame cannot undo it.
let themeGeneration = 0

interface ViewTransitionLike {
  ready: Promise<void>
  updateCallbackDone: Promise<void>
  finished: Promise<void>
  skipTransition: () => void
}
type ViewTransitionStart = (update: () => Promise<void>) => ViewTransitionLike
let themeTransition: ViewTransitionLike | null = null

/**
 * Run `update` (a theme change) as a circle spreading from the last press, with the
 * View Transitions API; full motion only. The update runs once the old look has been
 * captured (next frame): the promise resolves after it. Percent coordinates keep the
 * centre right under the CSS zoom on <html>.
 */
function withThemeReveal(update: () => void): Promise<void> {
  const start = (document as unknown as { startViewTransition?: ViewTransitionStart })
    .startViewTransition
  // Under glass both snapshots are see-through: stacked inside the circle they would
  // look denser than either theme, then jump when the old one goes; and leaving the
  // contrast theme turns glass on halfway through. With glass enabled, switch at once.
  if (!start || effectiveMotion.value !== 'full' || windowHidden || glassEnabled.value) {
    update()
    return Promise.resolve()
  }
  const vw = window.innerWidth || 1
  const vh = window.innerHeight || 1
  const x = (((lastPointer?.x ?? vw / 2) / vw) * 100).toFixed(2)
  const y = (((lastPointer?.y ?? 0) / vh) * 100).toFixed(2)
  const transition = start.call(document, async () => {
    update()
    await nextTick()
  })
  themeTransition = transition
  transition.finished
    .catch(() => {})
    .then(() => {
      if (themeTransition === transition) themeTransition = null
    })
  transition.ready
    .then(() => {
      document.documentElement.animate(
        // 142% of the reference radius reaches the farthest corner from any centre.
        { clipPath: [`circle(0% at ${x}% ${y}%)`, `circle(142% at ${x}% ${y}%)`] },
        {
          duration: 460,
          easing: 'cubic-bezier(0.22, 1, 0.36, 1)',
          pseudoElement: '::view-transition-new(root)',
        }
      )
    })
    .catch(() => {})
  return transition.updateCallbackDone.catch(() => {})
}

function handlePreviewMotion(level: MotionLevel) {
  motionPreview.value = level
}

// Effective motion level (DESIGN.md "Motion"): the setting, lowered by the system
// "reduce motion" preference and by the contrast theme. Styles read <html data-motion>.
const reducedMotionQuery =
  typeof window.matchMedia === 'function'
    ? window.matchMedia('(prefers-reduced-motion: reduce)')
    : null
const systemReducedMotion = ref(Boolean(reducedMotionQuery?.matches))
function handleReducedMotionChange(e: MediaQueryListEvent) {
  systemReducedMotion.value = e.matches
}
// Graphics that cap full motion (utils/gpu.ts): WebView2 drawing without the GPU (probed
// once, when the page is idle) or frames falling behind while a reply streams
// (utils/framePacing.ts). What was found goes to the host's log once the bridge is up
// (the probe can run before pywebview has injected its API).
const graphicsReports: Array<[string, number]> = []
function reportGraphics(kind?: string, medianMs = 0) {
  if (kind) graphicsReports.push([kind, medianMs])
  if (!hasBridge()) return
  for (const [k, ms] of graphicsReports.splice(0)) void callApi('report_graphics', k, ms)
}
function probeGraphics() {
  reportGraphics(detectSoftwareRendering() ? 'software' : 'gpu')
}
let frameVerdicts = 0
const framePacer = new FramePacer(
  () =>
    isStreaming.value &&
    effectiveMotion.value === 'full' &&
    windowFocused.value &&
    !windowHidden &&
    document.visibilityState === 'visible',
  (slow, medianMs) => {
    if (slow) markSlowFrames()
    // The log keeps the first measurement and a slow one, not every round.
    if (slow || frameVerdicts++ === 0) reportGraphics(slow ? 'slow' : 'frames', medianMs)
  }
)
const effectiveMotion = computed<MotionLevel>(() =>
  resolveMotion(
    motionPreview.value ?? settings.value.motionLevel,
    themePreview.value ?? settings.value.theme,
    systemReducedMotion.value,
    graphicsCap.value !== ''
  )
)
watch(
  effectiveMotion,
  (level) => {
    document.documentElement.dataset.motion = level
  },
  { immediate: true }
)
// The same graphics also drop backdrop blurs (main.css): without the GPU, each one
// blurs everything behind it again on the CPU whenever anything there changes.
watch(
  graphicsCap,
  (cap) => {
    document.documentElement.toggleAttribute('data-graphics-cap', cap !== '')
  },
  { immediate: true }
)

// Optional per-theme background (ThemeAmbience.vue): off by default, full motion only,
// and still whenever Flit is not the foreground window.
const ambienceOn = computed(() =>
  ambienceEnabled(ambiencePreview.value ?? settings.value.ambientEffects, effectiveMotion.value)
)
const ambienceSkin = computed(() => themePreview.value ?? settings.value.theme)
// Cards turn see-through only while the effect is drawn (main.css "Ambience").
watch(
  () => ambienceOn.value && ambienceKind(ambienceSkin.value) !== null,
  (on) => {
    if (on) document.documentElement.dataset.ambience = ''
    else delete document.documentElement.dataset.ambience
  },
  { immediate: true }
)
const windowFocused = ref(typeof document.hasFocus === 'function' ? document.hasFocus() : true)
// Presets with a reply that ended while the user was not looking at it: a still dot on
// the rail until that chat is in view in the focused window (utils/unread.ts).
const unreadPresets = ref<string[]>([])
watch([() => activePreset.value.id, windowFocused], ([id, focused]) => {
  if (unreadPresets.value.length) unreadPresets.value = unreadAfterView(unreadPresets.value, id, focused)
})
function noteTurnEnded(pid: string) {
  unreadPresets.value = unreadAfterTurn(unreadPresets.value, pid, activePreset.value.id, windowFocused.value)
}
function handleWindowFocus() {
  windowFocused.value = true
}
function handleWindowBlur() {
  windowFocused.value = false
}
// Frame pacing is sampled only with the window in front: behind another window (a
// hidden one has no focus either) the frame loop would run for as long as the reply
// streams, measuring nothing.
watch(
  () => isStreaming.value && effectiveMotion.value === 'full' && windowFocused.value,
  (on) => (on ? framePacer.start() : framePacer.stop())
)

function handlePreviewAmbience(on: boolean) {
  ambiencePreview.value = on
}

// Windows 11 acrylic (DESIGN.md "Glass"): the host shows it behind the page, and the
// page turns see-through (html[data-glass]) only once the host reports it on. Off:
// opaque first, then the host call. Never a see-through page over an opaque window.
const glassSupported = ref(false)
const appVersion = ref('')
const glassPreview = ref<boolean | null>(null)
const glassActive = ref(false)
/** The setting (or its preview) is on and Windows can show it; the theme may still veto. */
const glassEnabled = computed(
  () => glassSupported.value && (glassPreview.value ?? settings.value.glassBackdrop) === true
)
const glassWanted = computed(() => glassEnabled.value && ambienceSkin.value !== 'contrast')
let glassRequest = 0
watch(glassWanted, async (on) => {
  const request = ++glassRequest
  if (!on) glassActive.value = false
  const res = await callApi('set_glass', on)
  if (request === glassRequest) glassActive.value = on && res?.active === true
})
watch(
  glassActive,
  (on) => {
    document.documentElement.toggleAttribute('data-glass', on)
  },
  { immediate: true }
)

function handlePreviewGlass(on: boolean) {
  glassPreview.value = on
}

// The host calls this right before it hides the window (app.py _park_page_for_hide).
// WebView2 keeps the page "visible" while hidden, so land buffered text, pause every
// animation, and park the shell transparent so the next show fades in instead of
// flashing the previous frame. Returns 1 when the page changed what it shows.
function handleWillHide(): number {
  windowHidden = true
  themeTransition?.skipTransition() // a hidden page renders no frames to finish it
  releaseTooltip() // no pointer event will close it or give its title back
  flushDeltas()
  // Shown again, Flit opens on the chat with the draft back, not on the switcher.
  const leftSwitcher = windowSwitcher.active.value
  windowSwitcher.exit()
  warmSlashPaletteWhenHidden()
  const root = document.documentElement
  root.dataset.paused = ''
  if (effectiveMotion.value === 'off') return leftSwitcher ? 1 : 0
  root.dataset.enter = 'pre'
  return 1
}

let enterTimer = 0
let disposeTooltips: (() => void) | null = null
/** Undo handleWillHide: resume animations, and play the summon fade if the shell was parked. */
function revealShell() {
  const wasHidden = windowHidden
  windowHidden = false
  if (wasHidden && pendingDeltas.size) flushDeltas() // what arrived while hidden
  const root = document.documentElement
  if (root.dataset.paused !== undefined) delete root.dataset.paused
  if (root.dataset.enter !== 'pre') return
  root.dataset.enter = 'run'
  window.clearTimeout(enterTimer)
  enterTimer = window.setTimeout(() => {
    if (root.dataset.enter === 'run') delete root.dataset.enter
  }, 400)
}

// Any press means the window is in use: never leave it parked (see handleWillHide).
function handlePointerDownCapture(e: PointerEvent) {
  lastPointer = { x: e.clientX, y: e.clientY }
  windowFocused.value = true
  revealShell()
}

function handleKeyDownCapture() {
  lastPointer = null // a keyboard-chosen theme spreads from the top centre
  revealShell()
}

// Composer border: a light runs round it while the active preset generates; when the
// reply is done the ring fills and fades while a sheen crosses it (.just-done, 900ms).
const justDone = ref(false)
let justDoneTimer = 0
watch(
  () => [activePreset.value?.id, isStreaming.value] as const,
  ([pid, streaming], [prevPid, wasStreaming]) => {
    if (streaming) {
      justDone.value = false
      return
    }
    if (pid !== prevPid || !wasStreaming || effectiveMotion.value !== 'full') return
    const last = currentMessages.value[currentMessages.value.length - 1]
    if (!last || last.error) return
    justDone.value = true
    window.clearTimeout(justDoneTimer)
    justDoneTimer = window.setTimeout(() => (justDone.value = false), 900)
  }
)

watch(showSettings, (open) => {
  if (open) {
    modelSelectRef.value?.close()
    showSkinMenu.value = false
    historyOverlay.value = false
  }
})

function handleCloseSettings() {
  showSettings.value = false
  // Revert previewed theme, motion, ambience, glass and zoom back to saved values if user cancelled
  themePreview.value = null
  motionPreview.value = null
  ambiencePreview.value = null
  glassPreview.value = null
  applyTheme()
  void callApi('preview_theme', settings.value.theme)
  revertZoomPreview()
  focusInput()
}

const statusLabel = computed(() => {
  if (isStreaming.value) return '回覆中…'
  const st = warmStateByPreset[activePreset.value?.id || '']
  if (st === 'warming') return '預熱快取中…'
  if (st === 'warm') return '快取就緒'
  return 'Flit'
})

const hotkeyParts = computed(() =>
  (settings.value.hotkey || 'Alt+Space').split('+').map((s) => s.trim())
)

const {
  slashActiveIdx,
  slashPaletteRef,
  slashPaletteItems,
  slashWarm,
  windowSwitcherCommand,
  windowSwitcherQuery,
  instantSuggestions,
  handleSlashMouseMove,
  executeSlashPaletteItem,
  tryRunSlashInput,
} = useSlashCommands({
  settings,
  externalPlugins,
  inputText,
  activePreset,
  handleClear,
  handleExport,
  handleSend,
  handleCopy,
  openExternalUrl,
  appendLocalToolCard,
  selectPreset,
  showToast,
  resizeTextarea,
  focusInput,
})

const windowSwitcher = useWindowSwitcher({
  query: windowSwitcherQuery,
  command: windowSwitcherCommand,
  inputText,
  resizeTextarea,
  focusInput,
  showToast,
  latestReplyText: () => getLatestAssistantReply()?.primaryText ?? '',
})
// Template refs unwrap only at the top level of the setup scope.
const switcherActive = windowSwitcher.active
const switcherEntries = windowSwitcher.entries
const switcherIdx = windowSwitcher.activeIdx
const switcherLoading = windowSwitcher.loading

// Ctrl+Enter in the switcher pastes the latest reply: dim its hint when there is none.
const hasReplyToPaste = computed(() =>
  currentMessages.value.some((m) => m.role === 'assistant' && !m.streaming && !m.error && Boolean(m.content))
)

const canSend = computed(() =>
  Boolean(inputText.value.trim() || pendingImages.value.length > 0)
)

function selectModel(slug: string, toastMsg = '已切換模型') {
  const pid = activePreset.value?.id || ''
  modelOverrideByPreset[pid] = slug
  warmStateByPreset[pid] = 'idle'
  // The conversation stays: the host ends the idle process and the next turn replays
  // the transcript into the new model (clear_session here made the engine forget a
  // chat that was still on screen).
  void callApi('switch_model', pid, slug)
  showToast(toastMsg)
}

function cycleModelEffort() {
  const fam = activeFamily.value
  if (!fam || fam.options.length <= 1) {
    showToast('目前模型沒有思考強度選項')
    return
  }
  const curIdx = fam.options.findIndex((o) => o.effort === activeEffort.value)
  const next = fam.options[(curIdx + 1) % fam.options.length]
  if (!next) return
  selectModel(next.slug, `${fam.label} · ${effortLabel(next.effort)}`)
}

async function selectSkin(skinId: ThemeSkin) {
  await withThemeReveal(() => {
    settings.value.theme = skinId
    showSkinMenu.value = false
    applyTheme()
  })
  await callApi('save_settings', settings.value)
  const meta = THEME_SKINS.find((s) => s.id === skinId)
  if (meta) showToast(`已切換「${meta.name}」`)
  focusInput()
}

function showToast(msg: string) {
  toastText.value = msg
  window.setTimeout(() => {
    if (toastText.value === msg) toastText.value = ''
  }, 1700)
}

function applyTheme() {
  themeGeneration++
  document.documentElement.setAttribute('data-theme', settings.value.theme || 'midnight')
}

watch(
  () => settings.value.theme,
  () => applyTheme(),
  { immediate: true }
)

function handleChatScroll() {
  const el = chatScrollRef.value
  if (!el) return
  awayFromBottom.value = el.scrollHeight - el.scrollTop - el.clientHeight > 140
}

// Content can shrink or change without a scroll event (regenerate, clear,
// switching preset), so re-check whether the jump button is still needed.
watch(
  () => [activePreset.value.id, currentMessages.value.length],
  () => nextTick(handleChatScroll)
)

function jumpToLatest() {
  const el = chatScrollRef.value
  if (!el) return
  el.scrollTo({ top: el.scrollHeight, behavior: 'smooth' })
}

// Room left above the latest question when it is pinned at the top: clears the top edge
// fade (.qc-edge-fade) so its first line is read in full.
const REPLY_TOP_GAP = 28

/** Layout-pixel offset of `child` from the top of the canvas content: offsets, not
 *  client rects, so neither the UI zoom nor a bubble's arrival transform skews it. */
function offsetInCanvas(el: HTMLElement, child: HTMLElement): number {
  let y = 0
  let node: HTMLElement | null = child
  while (node && node !== el) {
    y += node.offsetTop
    node = node.offsetParent as HTMLElement | null
  }
  return y
}

/** The latest question: the last user message of the conversation. */
function latestQuestion(el: HTMLElement): HTMLElement | null {
  const asked = el.querySelectorAll<HTMLElement>('.messages-list > .msg-block.user')
  return asked[asked.length - 1] ?? null
}

// The latest question can always be scrolled to the top of the canvas, the reply then
// growing down from under it (like Claude; DESIGN.md "Chat Scrolling"): the last message
// gets a min-height that makes the room a short reply leaves. A floor, not a spacer, so
// the canvas does not shrink when a reply's steps fold or its bars go, and the question
// stays put. Set on the element itself (MessageBubble binds no style).
let floorEl: HTMLElement | null = null

function fitTurnFloor(el: HTMLElement) {
  const last = el.querySelector('.messages-list')?.lastElementChild as HTMLElement | null
  if (floorEl && floorEl !== last) floorEl.style.minHeight = ''
  floorEl = null
  const question = latestQuestion(el)
  if (!last || !question) return
  const below = parseFloat(getComputedStyle(el).paddingBottom) + parseFloat(getComputedStyle(last).marginBottom)
  const floor = el.clientHeight - REPLY_TOP_GAP - (below || 0) - (last.offsetTop - question.offsetTop)
  last.style.minHeight = floor > 0 ? `${Math.floor(floor)}px` : ''
  floorEl = last
}

let canvasObserver: ResizeObserver | null = null
watch(chatScrollRef, (el) => {
  canvasObserver?.disconnect()
  if (!el || typeof ResizeObserver === 'undefined') return
  canvasObserver ??= new ResizeObserver(() => {
    if (chatScrollRef.value) fitTurnFloor(chatScrollRef.value)
  })
  canvasObserver.observe(el)
})
onUnmounted(() => canvasObserver?.disconnect())

/** The scrollTop that keeps the latest question at the top of the canvas while its
 *  reply streams; Infinity when nothing streams. */
function followLimit(el: HTMLElement): number {
  const reply = el.querySelector<HTMLElement>('.msg-block[data-streaming]')
  if (!reply) return Infinity
  const anchor = latestQuestion(el) ?? reply
  return Math.max(0, offsetInCanvas(el, anchor) - REPLY_TOP_GAP)
}

/** Keep the newest text in view. `force` (a sent message, a switched preset) goes to the
 *  bottom, which puts the latest question at the top (fitTurnFloor). Otherwise only a
 *  canvas already near the bottom follows, and only while the question stays at the top:
 *  past that the reply grows below the fold, so a long answer can be read from its first
 *  line while it streams (the jump button appears). A user who scrolls down past that
 *  point keeps following the newest text. */
function scrollToBottom(force = false) {
  nextTick(() => {
    const el = chatScrollRef.value
    if (!el) return
    fitTurnFloor(el)
    if (force) {
      el.scrollTop = el.scrollHeight
      awayFromBottom.value = false
      return
    }
    const nearBottom = el.scrollHeight - el.scrollTop - el.clientHeight < 140
    if (nearBottom) {
      const limit = followLimit(el)
      const target = el.scrollTop > limit + 1 ? el.scrollHeight : Math.min(el.scrollHeight, limit)
      if (target > el.scrollTop) el.scrollTop = target
    }
    handleChatScroll()
  })
}

function resizeTextarea() {
  nextTick(() => {
    const el = textareaRef.value
    if (!el) return
    el.style.height = '22px'
    const nextH = Math.min(Math.max(el.scrollHeight, 22), 136)
    el.style.height = `${nextH}px`
    isMultiline.value = nextH > 26
  })
}

function focusInput() {
  nextTick(() => {
    textareaRef.value?.focus()
  })
}

function quoteReply(text: string) {
  quoteByPreset[activePreset.value.id] = text
  pendingSelection.value = ''
  focusInput()
}

function dropQuote() {
  delete quoteByPreset[activePreset.value.id]
  focusInput()
}

function selectPreset(id: string) {
  settings.value.activePresetId = id
  modelSelectRef.value?.close()
  showSkinMenu.value = false
  scrollToBottom(true)
  focusInput()
  if (hasBridge() && warmStateByPreset[id] !== 'warm' && warmStateByPreset[id] !== 'warming') {
    void callApi('prewarm_preset', id, modelOverrideByPreset[id] || '')
  }
}


// Sliding highlights (full motion; CSS hides them otherwise): one box stretches between
// the rail's preset buttons, another glides between rows of the / palette.
//
// The preset box is a rubber band: its top and bottom edges spring on their own, and the
// edge on the side it moves toward leaves 70ms before the other (.lead-down / .lead-up).
// It sits in a zero-size track at the list's start, so both offsets count from there
// (bottom = -(button's bottom edge)) and the list's own height, which changes with the
// window, never moves it. offsetTop / offsetHeight are in the same zoomed layout space as
// the box, so it stays right at any UI zoom.
const presetStripRef = ref<HTMLElement | null>(null)
const tabIndicatorRef = ref<HTMLElement | null>(null)
const tabIndicatorReady = ref(false)
let tabObserver: ResizeObserver | null = null
let tabTop = 0

function updateTabIndicator() {
  const box = tabIndicatorRef.value
  const tab = presetStripRef.value?.querySelector<HTMLElement>('.preset-tab.active')
  if (!box || !tab) {
    tabIndicatorReady.value = false
    return
  }
  const top = tab.offsetTop
  const first = !tabIndicatorReady.value
  box.classList.toggle('lead-down', !first && top > tabTop)
  box.classList.toggle('lead-up', !first && top < tabTop)
  box.style.top = `${top}px`
  box.style.bottom = `${-(top + tab.offsetHeight)}px`
  box.style.left = `${tab.offsetLeft}px`
  box.style.width = `${tab.offsetWidth}px`
  tabTop = top
  tabIndicatorReady.value = true
}

// A button moves when the zoom changes, so every one is observed.
function observePresetTabs() {
  const strip = presetStripRef.value
  if (!strip || typeof ResizeObserver === 'undefined') return
  tabObserver ??= new ResizeObserver(() => updateTabIndicator())
  tabObserver.disconnect()
  strip.querySelectorAll('.preset-tab').forEach((el) => tabObserver?.observe(el))
}

// Full motion: after a switch the new preset's content slides in from the side of its
// rail button (a preset further down: from below). Cleared once it has played, and by a
// send, so the first message of a conversation does not slide in with it.
const presetSlide = ref<'' | 'up' | 'down'>('')
let presetSlideTimer = 0

watch(
  () => settings.value.activePresetId,
  (id, old) => {
    if (!old || id === old || effectiveMotion.value !== 'full') return
    const ids = settings.value.presets.map((p) => p.id)
    const from = ids.indexOf(old)
    const to = ids.indexOf(id)
    if (from < 0 || to < 0) return
    presetSlide.value = to > from ? 'down' : 'up'
    window.clearTimeout(presetSlideTimer)
    presetSlideTimer = window.setTimeout(() => (presetSlide.value = ''), 600)
  }
)

watch(
  () => [
    settings.value.activePresetId,
    settings.value.presets.map((p) => `${p.id}\u0000${p.name}\u0000${p.icon}`).join('\u0001'),
  ],
  () => {
    observePresetTabs()
    updateTabIndicator()
  },
  { flush: 'post' }
)

// Full motion: the active row's background glides (it follows the mouse through
// handleSlashMouseMove, so hover needs no background of its own).
const { glide: slashGlide, place: placeSlashGlide } = useGlide(slashPaletteRef)

watch(
  () => [slashActiveIdx.value, slashPaletteItems.value.map((i) => i.id).join('\u0001')],
  () => placeSlashGlide(slashPaletteRef.value?.querySelector<HTMLElement>('.slash-row.active')),
  { flush: 'post' }
)

// The palette's first open shapes some 700 characters in fonts and sizes nothing else on
// the page has used: about 35 ms of layout in WebView2, once per launch (every new glyph
// is measured on first use). Laying it out once, unseen, while the window is hidden fills
// those caches, which outlive the copy and the hiding: the first real open costs ~1 ms.
let slashWarmed = false
function warmSlashPalette() {
  if (slashWarmed || switcherActive.value) return
  if (slashPaletteItems.value.length > 0) {
    slashWarmed = true // open right now, so laid out already
    return
  }
  slashWarm.value = true
  void nextTick(() => {
    // Rendered with every row and invisible (.slash-warm): reading its size lays it out.
    if (slashPaletteRef.value) {
      void slashPaletteRef.value.offsetHeight
      slashWarmed = true
    }
    slashWarm.value = false
  })
}

/** Warms the palette once the window has gone (handleWillHide), if nothing did yet. */
function warmSlashPaletteWhenHidden() {
  if (slashWarmed) return
  window.setTimeout(() => {
    if (windowHidden) warmSlashPalette()
  }, 250)
}

// The keycaps of a bottom-bar hint light up when their shortcut is pressed.
const flashingHint = ref('')
let flashTimer = 0

function flashHint(name: 'copy' | 'speak' | 'clear') {
  if (effectiveMotion.value === 'off') return
  flashingHint.value = ''
  window.clearTimeout(flashTimer)
  // Cleared for one frame so pressing the same shortcut again replays the flash.
  requestAnimationFrame(() => {
    flashingHint.value = name
    flashTimer = window.setTimeout(() => (flashingHint.value = ''), 450)
  })
}

/** A reply that was stopped while it was still being written. */
function settleStopped(reply?: ChatMessage) {
  if (!reply?.streaming) return
  reply.streaming = false
  reply.stopped = true
  reply.activity = undefined
  reply.tools = settleToolCalls(reply.tools)
  reply.approvals = undefined
  if (reply.quick) reply.content = withTerm(reply.content, reply.quick, false)
  if (!reply.content) reply.content = '（已中止生成）'
}

async function handleClear() {
  stopSpeaking()
  flushDeltas() // a reply still typing out finishes (and is saved) before it goes
  windowSwitcher.exit() // puts the draft back in the box, so that 復原 has it
  const pid = activePreset.value.id
  const messages = messagesByPreset[pid] || []
  settleStopped(messages[messages.length - 1])
  const cleared = {
    presetId: pid,
    presetName: activePreset.value.name,
    messages,
    draft: inputText.value,
    files: [...pendingImages.value],
    quote: quoteByPreset[pid] ?? '',
    conversationId: conversationIdByPreset[pid],
  }
  messagesByPreset[pid] = []
  delete quoteByPreset[pid]
  streamingByPreset[pid] = false
  warmStateByPreset[pid] = 'idle'
  delete conversationIdByPreset[pid]
  inputText.value = ''
  clearPendingImages()
  resizeTextarea()
  toastText.value = '' // an earlier message must not cover 復原
  const offered = await clearUndo.clear(cleared, (undoId) => callApi('clear_session', pid, undoId))
  if (!offered) showToast(`已清空「${cleared.presetName}」`)
  focusInput()
  void loadResumeCandidates()
}

// 復原 is offered where it can be seen and acts on the chat on screen.
const undoOffered = computed(
  () =>
    clearUndo.visible.value &&
    !showSettings.value &&
    !showShortcuts.value &&
    !showComputerIntro.value &&
    !previewImageSrc.value
)

/** Put back what 清空 took: the conversation (the engines know it again), the draft and
 *  its files. What was typed or shown since stays, after it. */
async function handleUndoClear() {
  const taken = await clearUndo.take(async (pid, undoId) => {
    if (!hasBridge()) return true
    return (await callApi('undo_clear', pid, undoId))?.ok === true
  })
  if (!taken) return
  const { chat, known } = taken
  const pid = chat.presetId
  // Without the engines' part the chat would show turns they know nothing of.
  if (known && chat.messages.length) {
    messagesByPreset[pid] = [...chat.messages, ...(messagesByPreset[pid] || [])]
    if (chat.conversationId) conversationIdByPreset[pid] = chat.conversationId
  }
  inputText.value = joinDrafts(chat.draft, inputText.value)
  pendingImages.value = [...chat.files, ...pendingImages.value]
  if (chat.quote && !quoteByPreset[pid]) quoteByPreset[pid] = chat.quote
  void nextTick(resizeTextarea)
  scrollToBottom(true)
  focusInput()
  // The chat coming back is answer enough; only a failure needs words.
  if (!known) showToast('對話無法復原，已放回輸入框的內容')
}

async function saveExport(title: string, turns: ExportTurn[], presetName: string) {
  if (!turns.length) {
    showToast('目前沒有可匯出的對話')
    return
  }
  const res = await callApi(
    'save_text_file',
    exportFileName(title),
    conversationToMarkdown(title, turns, presetName)
  )
  if (!res || res.cancelled) return
  showToast(res.ok ? `已匯出「${res.name}」` : res.error || '匯出失敗')
}

/** A reply table as a CSV file (MessageBubble's CSV button), with a BOM: without it
 *  Excel reads UTF-8 as the ANSI code page and garbles Chinese. */
async function saveTableCsv(csv: string) {
  const d = new Date()
  const two = (n: number) => String(n).padStart(2, '0')
  const stamp = `${d.getFullYear()}${two(d.getMonth() + 1)}${two(d.getDate())}-${two(d.getHours())}${two(d.getMinutes())}`
  const res = await callApi('save_text_file', `Flit-表格-${stamp}.csv`, `\ufeff${csv}`)
  if (!res || res.cancelled) return
  showToast(res.ok ? `已存成「${res.name}」` : res.error || '存檔失敗')
}

/** A reply's code block as a file (MessageBubble's 存檔), under its language's extension;
 *  the text comes ready from utils/codeBlock.ts codeFileText. */
async function saveCode(text: string, ext: string) {
  const d = new Date()
  const two = (n: number) => String(n).padStart(2, '0')
  const stamp = `${d.getFullYear()}${two(d.getMonth() + 1)}${two(d.getDate())}-${two(d.getHours())}${two(d.getMinutes())}`
  const res = await callApi('save_text_file', `Flit-程式碼-${stamp}.${ext}`, text)
  if (!res || res.cancelled) return
  showToast(res.ok ? `已存成「${res.name}」` : res.error || '存檔失敗')
}

/** /export: the active chat as Markdown (local tool cards and failed replies left out). */
async function handleExport() {
  flushDeltas()
  const list = messagesByPreset[activePreset.value.id] || []
  const turns: ExportTurn[] = []
  list.forEach((m, i) => {
    const prev = list[i - 1]
    if (m.role !== 'assistant' || m.error || m.toolResult || !m.content.trim() || prev?.role !== 'user') return
    turns.push({
      user: prev.content,
      assistant: m.content,
      incomplete: m.incomplete,
      ts: m.timestamp,
      attachments: prev.images?.map((a) => a.name),
    })
  })
  if (!hasBridge()) {
    showToast('匯出需要在 Flit 主程式中使用')
    return
  }
  await saveExport(turns[0]?.user.split('\n')[0] || activePreset.value.name, turns, activePreset.value.name)
}

function exportHistoryConversation(title: string, turns: HistoryTurn[]) {
  void saveExport(title, turns, turns[turns.length - 1]?.presetName || '')
}

async function loadResumeCandidates() {
  if (!hasBridge() || !settings.value.saveHistory) {
    lastConvByPreset.value = {}
    return
  }
  const rows = (await callApi('recent_history', 50)) ?? []
  const next: Record<string, HistoryRow> = {}
  for (const row of rows) if (row.preset && !next[row.preset]) next[row.preset] = row // newest first
  lastConvByPreset.value = next
}

/** A saved conversation was deleted in the sidebar. A chat from it that is still on
 *  screen starts a new saved conversation with its next turn (it would write the deleted
 *  one back otherwise), and the empty state stops offering it. */
function handleHistoryDeleted(conv: string) {
  for (const pid of Object.keys(conversationIdByPreset)) {
    if (conversationIdByPreset[pid] === conv) delete conversationIdByPreset[pid]
  }
  clearUndo.forgetConversation(conv)
  void loadResumeCandidates()
}

/** 清除全部紀錄 in Settings: nothing saved is left to continue or to list. */
function handleHistoryCleared() {
  for (const pid of Object.keys(conversationIdByPreset)) delete conversationIdByPreset[pid]
  clearUndo.forgetConversation()
  lastConvByPreset.value = {}
  historyPanelRef.value?.refresh()
}

/** Saved conversation offered in the active preset's empty state, if any. */
const resumeCandidate = computed(() => lastConvByPreset.value[activePreset.value.id] ?? null)

function turnsToMessages(turns: HistoryTurn[]): ChatMessage[] {
  const out: ChatMessage[] = []
  turns.forEach((t, i) => {
    const user = t.user || '（附件）'
    out.push({
      id: `h-u-${t.ts}-${i}`,
      role: 'user',
      content: user,
      timestamp: t.ts,
      // Text-only turns can be regenerated; attachments are not kept in history.
      request: t.attachments?.length ? undefined : { prompt: user },
    })
    out.push({
      id: `h-a-${t.ts}-${i}`,
      role: 'assistant',
      content: t.assistant,
      incomplete: t.incomplete,
      timestamp: t.ts,
    })
  })
  return out
}

/** Continue a saved conversation: its turns fill the chat and become the engine's context.
 *  `quiet`: picked in the sidebar, where the chat changing is answer enough (no toast). */
async function continueConversation(conv: string, presetId: string, quiet = false) {
  const pid = settings.value.presets.some((p) => p.id === presetId) ? presetId : activePreset.value.id
  if (streamingByPreset[pid]) {
    showToast('這個分頁仍在回覆中，請稍候或先停止')
    return
  }
  const res = await callApi('restore_context', pid, conv)
  if (!res) return
  if (!res.ok || !res.turns?.length) {
    showToast(res.error || '無法載入這段對話')
    return
  }
  stopSpeaking()
  flushDeltas()
  clearUndo.drop(pid)
  messagesByPreset[pid] = turnsToMessages(res.turns)
  delete quoteByPreset[pid]
  conversationIdByPreset[pid] = conv // new turns join the same saved conversation
  warmStateByPreset[pid] = 'idle'
  historyOverlay.value = false
  if (settings.value.activePresetId !== pid) selectPreset(pid)
  else {
    scrollToBottom(true)
    focusInput()
  }
  if (!quiet) showToast(`已載入 ${res.turns.length} 則問答，可以接著問`)
}

function saveTurnToHistory(pid: string, reply: ChatMessage) {
  if (!settings.value.saveHistory || !reply.content.trim()) return
  const list = messagesByPreset[pid] || []
  const idx = list.findIndex((m) => m.id === reply.id)
  const user = idx > 0 ? list[idx - 1] : undefined
  if (!user || user.role !== 'user') return
  const conv = (conversationIdByPreset[pid] ||= newConversationId())
  const preset = settings.value.presets.find((p) => p.id === pid)
  void callApi('append_history', {
    conv,
    preset: pid,
    presetName: preset?.name || pid,
    model: modelOverrideByPreset[pid] || preset?.model || settings.value.defaultModel,
    ts: Date.now(),
    user: user.content,
    assistant: reply.content,
    incomplete: reply.incomplete,
    attachments: user.images?.map((a) => a.name),
    messageId: reply.id,
  }).then(() => historyPanelRef.value?.refresh())
}

function toggleHistory() {
  showSkinMenu.value = false
  modelSelectRef.value?.close()
  if (!historyDocked.value) {
    historyOverlay.value = !historyOverlay.value
    return
  }
  const open = settings.value.historySidebar === false
  settings.value.historySidebar = open
  void callApi('set_history_sidebar', open)
}

/** A click on a row of the 對話紀錄 sidebar: that conversation takes over the chat. */
function openHistoryConversation(conv: string, presetId: string) {
  if (conv === conversationIdByPreset[presetId] && messagesByPreset[presetId]?.length) {
    if (settings.value.activePresetId !== presetId) selectPreset(presetId)
    historyOverlay.value = false
    return
  }
  void continueConversation(conv, presetId, true)
}

function openMarkdownLink(url: string) {
  let host = '網頁'
  try {
    host = new URL(url).host || host
  } catch {
    return
  }
  void openExternalUrl(url, host)
}

async function openExternalUrl(url: string, label = '網頁') {
  if (!url) return
  if (hasBridge()) {
    const res = await callApi('open_url', url)
    if (!res?.ok) {
      if (res) showToast(res.error || '無法開啟網址')
      return
    }
  } else {
    window.open(url, '_blank', 'noopener')
  }
  showToast(`已開啟「${label}」`)
  if (!settings.value.alwaysOnTop) {
    window.setTimeout(() => handleHide(), 120)
  }
}

/** `presetId` when it is known and still exists, else the preset on screen. */
function targetPresetId(presetId?: string): string {
  return presetId && settings.value.presets.some((p) => p.id === presetId) ? presetId : activePreset.value.id
}

function modelSlugOf(pid: string): string {
  return (
    modelOverrideByPreset[pid] ||
    settings.value.presets.find((p) => p.id === pid)?.model ||
    settings.value.defaultModel
  )
}

// `presetId`: the preset a plugin was started from (it may run for seconds, and the
// user may have moved to another preset by the time its card arrives).
function appendLocalToolCard(userLabel: string, result: LocalToolResult, presetId?: string) {
  const pid = targetPresetId(presetId)
  if (!messagesByPreset[pid]) messagesByPreset[pid] = []
  messagesByPreset[pid].push(
    {
      id: `u-tool-${Date.now()}`,
      role: 'user',
      content: userLabel,
      actionLabel: '本地工具',
      timestamp: Date.now(),
    },
    {
      id: `a-tool-${Date.now()}-${Math.random().toString(36).slice(2, 5)}`,
      role: 'assistant',
      content: result.primaryCopy || '',
      toolResult: result,
      timestamp: Date.now(),
    }
  )
  if (pid === activePreset.value.id) scrollToBottom(true)
}

async function handleInstantOpen(s: InstantSuggestion) {
  if (!s.url) return
  await openExternalUrl(s.url, s.badge)
  inputText.value = ''
  resizeTextarea()
}

async function handleInstantCopy(s: InstantSuggestion) {
  if (!s.copyValue) return
  await handleCopy(s.copyValue)
  showToast(`已複製 ${s.badge}`)
  if (settings.value.hideAfterCopy) {
    window.setTimeout(() => handleHide(), 120)
  }
}

function handleInstantExpand(s: InstantSuggestion) {
  if (!s.toolResult) return
  appendLocalToolCard(inputText.value.trim(), s.toolResult)
  inputText.value = ''
  resizeTextarea()
  focusInput()
}


async function handleReloadPlugins() {
  const list = await callApi('reload_plugins')
  if (Array.isArray(list)) {
    externalPlugins.value = list
    showToast(`已重新載入 ${list.length} 個外掛`)
  }
}


/**
 * Attachments stay in memory as base64 data URLs (up to 5 x 20 MB a message). Only the
 * newest exchange can be sent again, so once another message follows, an earlier one
 * keeps what it shows: an image's thumbnail, and of any other file its name without
 * the data. Like a turn restored from history, it can then no longer be regenerated.
 */
function releaseSentAttachments(list: ChatMessage[]) {
  for (const m of list) {
    if (m.role !== 'user' || !m.images?.length) continue
    if (m.request?.images?.length) m.request = undefined
    if (m.images.some((a) => (a.kind ?? 'image') !== 'image' && a.dataUrl)) {
      m.images = m.images.map((a) => ((a.kind ?? 'image') === 'image' ? a : { ...a, dataUrl: '' }))
    }
  }
}

// The composer's placeholder waits until the sent text has flown off (it would show
// through the departing text) and then fades in.
const composerSent = ref(false)
let composerSentTimer = 0

async function handleSend(
  prefill?: string,
  options?: { displayContent?: string; actionLabel?: string; images?: ImageAttachment[]; presetId?: string }
) {
  // "/w …" is the window switcher's search box, never a message (e.g. the send button).
  if (prefill === undefined && windowSwitcher.active.value) {
    void windowSwitcher.pick(windowSwitcher.activeIdx.value, 'switch')
    return
  }
  const rawInput = (prefill !== undefined ? prefill : inputText.value).trim()
  const attached = prefill !== undefined ? [...(options?.images ?? [])] : [...pendingImages.value]

  if (!rawInput && attached.length === 0) return

  if (prefill === undefined && attached.length === 0) {
    if (rawInput.startsWith('/')) {
      const handled = await tryRunSlashInput(rawInput)
      if (handled) return
    }
    const expr = calcExpression(rawInput)
    if (expr !== null) {
      const calcRes = buildCalcResult(expr)
      if (calcRes && calcRes.primaryCopy) {
        appendLocalToolCard(rawInput, calcRes)
        await handleCopy(calcRes.primaryCopy)
        showToast(`已計算並複製：${calcRes.primaryCopy}`)
        inputText.value = ''
        resizeTextarea()
        focusInput()
        return
      }
    }
  }

  // If user typed a custom instruction while a selection bar is active, combine them cleanly
  let promptToSend = rawInput
  let displayContent = options?.displayContent ?? rawInput
  let actionLabel = options?.actionLabel
  if (prefill === undefined && pendingSelection.value.trim() && rawInput) {
    const sel = pendingSelection.value.trim()
    promptToSend = `${rawInput}\n\n---\n${sel}`
    displayContent = sel
    actionLabel = rawInput
    pendingSelection.value = ''
  } else if (prefill === undefined && pendingQuote.value && rawInput) {
    promptToSend = displayContent = withQuote(pendingQuote.value, rawInput)
  }

  // A prompt plugin names its preset: the turn goes there even when the preset on screen
  // changed before this ran.
  const pid = targetPresetId(options?.presetId)
  if (streamingByPreset[pid] || clearUndo.undoing.value) return
  clearUndo.drop(pid) // a new conversation begins in place of the cleared one
  const quoted = prefill === undefined && displayContent !== rawInput && !actionLabel
  if (quoted) delete quoteByPreset[pid]

  const effectiveText =
    promptToSend ||
    (attached.every((a) => (a.kind ?? 'image') === 'image')
      ? pid === 'translate'
        ? '請辨識並翻譯這張圖片中的所有文字。'
        : '請說明這張圖片的內容。'
      : pid === 'translate'
        ? '請翻譯附加檔案的內容。'
        : '請閱讀附加的檔案並整理重點。')

  // Save to per-preset prompt history for Up-arrow recall
  if (rawInput && prefill === undefined) {
    if (!historyByPreset[pid]) historyByPreset[pid] = []
    const hist = historyByPreset[pid]
    if (hist[hist.length - 1] !== rawInput) {
      hist.push(rawInput)
      if (hist.length > 30) hist.shift()
    }
    historyCursorByPreset[pid] = hist.length
  }

  if (!messagesByPreset[pid]) messagesByPreset[pid] = []

  // Full motion: typed text flies from the composer into its bubble. Measured before the
  // composer is cleared; not for prefilled sends, attachments, a quote or a selection
  // the typed text was an instruction for (the bubble then shows other text).
  const flight =
    prefill === undefined &&
    !attached.length &&
    !actionLabel &&
    !quoted &&
    effectiveMotion.value === 'full' &&
    !windowHidden &&
    textareaRef.value
      ? composerTextOrigin(textareaRef.value)
      : null

  const userMsg: ChatMessage = {
    id: `u-${Date.now()}`,
    role: 'user',
    content: displayContent || effectiveText,
    actionLabel,
    images: attached.length ? attached : undefined,
    timestamp: Date.now(),
    request: { prompt: effectiveText, images: attached.length ? attached : undefined },
  }
  const assistantMsgId = `a-${Date.now()}-${Math.random().toString(36).slice(2, 6)}`
  const assistantMsg: ChatMessage = {
    id: assistantMsgId,
    role: 'assistant',
    content: '',
    streaming: true,
    timestamp: Date.now(),
  }

  presetSlide.value = ''
  if (flight) {
    planSendFlight(userMsg.id, assistantMsgId, flight)
    composerSent.value = true
    window.clearTimeout(composerSentTimer)
    composerSentTimer = window.setTimeout(() => (composerSent.value = false), 320)
  }
  releaseSentAttachments(messagesByPreset[pid])
  messagesByPreset[pid].push(userMsg, assistantMsg)
  streamingByPreset[pid] = true
  needsLogin.value = false
  inputText.value = ''
  clearPendingImages() // (a file still being read no longer joins the next message)
  resizeTextarea()
  scrollToBottom(true)

  if (!window.pywebview?.api) {
    // Dev preview with ?stream: the reply stays open for window.__flitEvent to fill.
    if (new URLSearchParams(window.location.search).has('stream')) return
    assistantMsg.content = '（預覽模式）沒有連上 Flit 主程式，這是示範回覆。'
    assistantMsg.streaming = false
    streamingByPreset[pid] = false
    return
  }

  try {
    const res = await window.pywebview.api.send_message(
      pid,
      assistantMsgId,
      effectiveText,
      modelSlugOf(pid),
      attached
    )
    if (!res.ok) {
      assistantMsg.streaming = false
      assistantMsg.error = true
      assistantMsg.content = res.error || '無法送出訊息'
      streamingByPreset[pid] = false
    }
  } catch (err) {
    assistantMsg.streaming = false
    assistantMsg.error = true
    assistantMsg.content = String(err)
    streamingByPreset[pid] = false
  }
}

async function handleStop() {
  const pid = activePreset.value.id
  if (!streamingByPreset[pid]) return
  await callApi('stop_generation', pid)
  flushDeltas()
  const list = messagesByPreset[pid] || []
  settleStopped(list[list.length - 1])
  streamingByPreset[pid] = false
}

/** `spoken`: what 朗讀 says when that is not the text to copy (a word and its meaning). */
function getLatestAssistantReply(): { msg: ChatMessage; primaryText: string; lang: string; spoken?: string } | null {
  flushDeltas() // copy / speak / paste act on the whole reply, even while it types out
  const list = currentMessages.value
  for (let i = list.length - 1; i >= 0; i--) {
    const m = list[i]
    if (m.role === 'assistant' && !m.error && (m.content || m.quick)) {
      const parsed = parseTranslation(m.streaming && m.quick ? withTerm(m.content, m.quick, true) : m.content)
      // A word's translation can be taken before the rest of its entry is there.
      if (m.streaming && !(parsed.word ? parsed.word.means.length : m.quick && parsed.structured)) continue
      if (parsed.structured) {
        if (parsed.word) {
          return { msg: m, primaryText: pasteTerm(parsed.word), lang: parsed.word.lang, spoken: parsed.word.word }
        }
        if (parsed.main) {
          return { msg: m, primaryText: parsed.main.text, lang: parsed.main.lang }
        }
        if (parsed.items.length > 0) {
          return { msg: m, primaryText: parsed.items[0].text, lang: parsed.items[0].lang }
        }
      }
      return { msg: m, primaryText: m.content, lang: '' }
    }
  }
  return null
}

async function copyLatestReply() {
  const latest = getLatestAssistantReply()
  if (!latest) return
  await handleCopy(latest.primaryText)
  showToast('已複製最新回覆')
  if (settings.value.hideAfterCopy) {
    window.setTimeout(() => handleHide(), 120)
  }
}

function speakLatestReply() {
  const latest = getLatestAssistantReply()
  if (!latest) return
  toggleSpeak(`${latest.msg.id}:shortcut`, latest.spoken ?? latest.primaryText, latest.lang, false)
}

// Streamed deltas queue per message and are shown at most ~30 times a second, so a long
// reply re-parses its markdown once per frame instead of once per token. With full
// motion a frame-paced pump shows a share of each backlog per step (revealStep): a reply
// that arrives in large chunks types out instead of jumping, and a finished turn waits
// until its text has caught up. Otherwise (reduced / off) deltas are simply coalesced;
// while the window is hidden, only about once a second (nobody sees the steps, and
// WebView2 keeps rendering a hidden page), and all at once when it shows again.
const HIDDEN_FLUSH_MS = 1000
const pendingDeltas = new Map<ChatMessage, string>()
const pendingFinish = new Map<ChatMessage, () => void>()

/** Where a step happens in a reply: after all of its text so far, shown or still
 *  buffered (utils/replySteps.ts). */
function noteStep(target: ChatMessage, kind: 'search' | 'tool', id: string) {
  const at = target.content.length + (pendingDeltas.get(target)?.length ?? 0)
  target.steps = placeStep(target.steps, { kind, id, at })
}
let deltaTimer = 0
let revealFrame = 0
let lastRevealAt = 0
// Set by the host's will-hide hook; cleared when the window is shown again.
let windowHidden = false

function smoothReveal(): boolean {
  return effectiveMotion.value === 'full' && !windowHidden
}

/** Show every buffered delta now and end the turns that were waiting on them. */
function flushDeltas() {
  if (deltaTimer) {
    clearTimeout(deltaTimer)
    deltaTimer = 0
  }
  if (revealFrame) {
    cancelAnimationFrame(revealFrame)
    revealFrame = 0
  }
  if (pendingDeltas.size) {
    for (const [msg, text] of pendingDeltas) msg.content += text
    pendingDeltas.clear()
    scrollToBottom()
  }
  if (pendingFinish.size) {
    const finishers = [...pendingFinish.values()]
    pendingFinish.clear()
    for (const finish of finishers) finish()
  }
}

function scheduleReveal() {
  if (revealFrame || !pendingDeltas.size) return
  revealFrame = requestAnimationFrame(revealTick)
  // A hidden or occluded WebView may stop running frames: then land everything.
  if (!deltaTimer) deltaTimer = window.setTimeout(flushDeltas, 300)
}

function revealTick(now: number) {
  revealFrame = 0
  if (deltaTimer) {
    clearTimeout(deltaTimer)
    deltaTimer = 0
  }
  if (!smoothReveal()) {
    flushDeltas()
    return
  }
  if (now - lastRevealAt >= REVEAL_INTERVAL_MS) {
    lastRevealAt = now
    for (const [msg, backlog] of pendingDeltas) {
      const shown = takeChars(backlog, revealStep(backlog.length))
      msg.content += shown
      if (shown.length < backlog.length) {
        pendingDeltas.set(msg, backlog.slice(shown.length))
        continue
      }
      pendingDeltas.delete(msg)
      const finish = pendingFinish.get(msg)
      if (finish) {
        pendingFinish.delete(msg)
        finish()
      }
    }
    scrollToBottom()
  }
  scheduleReveal()
}

function finishTurn(pid: string, target: ChatMessage, payload: StreamEventPayload) {
  if (payload.text && !target.content) {
    target.content = payload.text
  }
  if (target.quick) target.content = withTerm(target.content, target.quick, false)
  target.streaming = false
  target.activity = undefined
  target.tools = settleToolCalls(target.tools)
  target.approvals = undefined
  target.durationSeconds = payload.durationSeconds
  target.totalTokens = payload.totalTokens
  target.incomplete = payload.incomplete || undefined
  // Cut inside a translation's tag, no card can be drawn: keep its words, not the tag.
  if (target.incomplete && !parseTranslation(target.content).structured) {
    target.content = stripStreamingTags(target.content)
  }
  streamingByPreset[pid] = false
  warmStateByPreset[pid] = 'warm'
  scrollToBottom()
  saveTurnToHistory(pid, target)

  if (quotaAgeMs() > 120000) {
    handleRefreshQuota()
  }

  // Auto-speak word translations only (single words / phrases, never long paragraphs)
  if (pid === 'translate' && settings.value.autoSpeakWord && pid === activePreset.value.id) {
    const parsed = parseTranslation(target.content)
    if (parsed.word) {
      toggleSpeak(`${target.id}:word:norm`, parsed.word.word, parsed.word.lang, false)
    } else if (parsed.structured && !parsed.main && parsed.items.length > 0) {
      const first = parsed.items[0]
      toggleSpeak(`${target.id}:item-0:norm`, first.text, first.lang, false)
    }
  }
}

function handleStreamEvent(payload: StreamEventPayload) {
  if (payload.type === 'quota' && payload.quota) {
    setQuota(payload.quota)
    return
  }
  if (payload.type === 'models' && payload.models?.length) {
    models.value = payload.models
    if (!settings.value.defaultModel && payload.defaultModel) settings.value.defaultModel = payload.defaultModel
    return
  }
  if (payload.type === 'plugins') {
    if (Array.isArray(payload.plugins)) externalPlugins.value = payload.plugins
    return
  }
  if (payload.type === 'hotkeys') {
    // The hotkeys finished registering after the page had read its first state (which
    // then said nothing about a key another program holds).
    hotkeyError.value = payload.hotkeyError ?? null
    translateHotkeyError.value = payload.translateHotkeyError ?? null
    switchHotkeyError.value = payload.switchHotkeyError ?? null
    captureHotkeyError.value = payload.captureHotkeyError ?? null
    return
  }
  const pid = payload.presetId
  if (payload.type === 'status') {
    if (payload.statusText === 'warming') warmStateByPreset[pid] = 'warming'
    else if (payload.statusText === 'warm') warmStateByPreset[pid] = 'warm'
    else if (payload.statusText === 'idle') warmStateByPreset[pid] = 'idle'
    return
  }

  const list = messagesByPreset[pid] || []
  const target = payload.messageId
    ? list.find((m) => m.id === payload.messageId)
    : list[list.length - 1]

  if (payload.type === 'activity') {
    // A web search step: shown in the reply until its text goes on.
    const activity = searchActivityFrom(payload)
    if (activity && target?.streaming) {
      noteStep(target, 'search', activity.id)
      const list = target.searchSteps || []
      const i = list.findIndex((s) => s.id === activity.id)
      target.searchSteps = i < 0 ? [...list, activity] : list.map((s, k) => (k === i ? activity : s))
      target.activity = activity
    }
    return
  }
  if (payload.type === 'tool_call') {
    // Computer access: a snapshot of one tool call (replaces its earlier state).
    const call = toolCallFrom(payload)
    if (call && target) {
      if (target.streaming) noteStep(target, 'tool', call.id)
      target.tools = upsertToolCall(target.tools, call)
      if (call.status !== 'asking' && target.approvals?.some((a) => a.toolCallId === call.id)) {
        target.approvals = target.approvals.filter((a) => a.toolCallId !== call.id)
      }
    }
    return
  }
  if (payload.type === 'interrupt') {
    const approval = approvalFrom(payload)
    if (!approval) return
    if (target?.streaming) {
      target.approvals = [
        ...(target.approvals || []).filter((a) => a.interruptId !== approval.interruptId),
        approval,
      ]
      if (pid === activePreset.value.id) scrollToBottom()
    } else {
      // No reply on screen to ask in: decline now rather than leave the turn waiting.
      void callApi('resolve_interrupt', pid, approval.interruptId, false, false)
    }
    return
  }
  if (payload.type === 'interrupt_resolved') {
    if (target?.approvals?.length) {
      target.approvals = target.approvals.filter((a) => a.interruptId !== payload.interruptId)
    }
    return
  }
  if (payload.type === 'word') {
    // Not once the reply shows a translation (it is often as fast): that one stays.
    const late = !target?.streaming || /\[\/(MEAN|ITEM|MAIN)\]/i.test(target.content)
    if (target && !late && payload.word && payload.text && !/[[\]\n]/.test(payload.word + payload.text)) {
      target.quick = { word: payload.word, term: payload.text, lang: payload.lang || '' }
      if (pid === activePreset.value.id) scrollToBottom()
    }
    return
  }
  if (payload.type === 'delta' && target) {
    if (target.activity) target.activity = undefined
    pendingDeltas.set(target, (pendingDeltas.get(target) ?? '') + (payload.text || ''))
    if (smoothReveal()) scheduleReveal()
    else if (!deltaTimer) deltaTimer = window.setTimeout(flushDeltas, windowHidden ? HIDDEN_FLUSH_MS : 32)
    return
  }
  if (payload.type === 'done' && target) {
    noteTurnEnded(pid)
    // The turn must see its full text: it ends once the typed-out text has caught up.
    const finish = () => finishTurn(pid, target, payload)
    if (pendingDeltas.has(target) && smoothReveal()) {
      pendingFinish.set(target, finish)
      scheduleReveal()
    } else {
      flushDeltas()
      finish()
    }
    return
  }
  // An error replaces the text; land buffered deltas first all the same.
  flushDeltas()
  if (payload.type === 'error' && target) {
    noteTurnEnded(pid)
    target.streaming = false
    target.activity = undefined
    target.tools = settleToolCalls(target.tools)
    target.approvals = undefined
    target.error = true
    const errText = payload.error || '發生未知錯誤'
    target.content = errText
    // The login banner is about the agy CLI; API-key errors of other engines also
    // mention "authentication" and must not trigger it.
    const failedModel =
      modelOverrideByPreset[pid] ||
      settings.value.presets.find((p) => p.id === pid)?.model ||
      settings.value.defaultModel
    if (engineOfModel(failedModel) === 'agy' && /auth|login|credential/i.test(errText)) {
      needsLogin.value = true
    }
    streamingByPreset[pid] = false
    scrollToBottom(true)
  }
}

async function handlePasteBack(text: string) {
  const cleaned = (text || '').trim()
  if (!cleaned) return
  if (hasBridge()) {
    const res = await callApi('paste_to_previous', cleaned)
    if (res && !res.ok) {
      showToast(res.error || '已複製到剪貼簿')
    }
  } else {
    await handleCopy(cleaned)
    showToast('已複製回覆')
  }
}

async function pasteLatestReply() {
  const latest = getLatestAssistantReply()
  if (!latest) return
  await handlePasteBack(latest.primaryText)
}

function runSelectionAction(action: SelectionAction) {
  const selected = pendingSelection.value.trim()
  if (!selected) return
  pendingSelection.value = ''

  const targetPreset = settings.value.presets.find((p) => p.id === action.presetId)
  if (targetPreset) {
    selectPreset(targetPreset.id)
  }

  const promptText = action.prompt.trim()
    ? `${action.prompt.trim()}\n\n---\n${selected}`
    : selected

  nextTick(() => {
    handleSend(promptText, {
      displayContent: selected,
      actionLabel: action.name,
    })
  })
}

function handleHostAction(payload: HostActionPayload) {
  if (payload.hasPrevWindow !== undefined) {
    hasPrevWindow.value = Boolean(payload.hasPrevWindow)
  }
  if (payload.type === 'openWindowSwitcher') {
    windowSwitcher.openFromHotkey(Boolean(payload.refresh))
    return
  }
  if (payload.type === 'openSettings') {
    historyOverlay.value = false
    openSettings()
    return
  }
  if (payload.type === 'openPreset') {
    // A completion notice was clicked: its preset's chat, at its newest reply (or the
    // approval card waiting there).
    const id = payload.presetId || ''
    if (settings.value.presets.some((p) => p.id === id)) {
      historyOverlay.value = false
      selectPreset(id)
    }
    return
  }
  if (payload.type === 'runSelectionAction') {
    const text = (payload.text || '').trim()
    const actions = settings.value.selectionActions || []
    const act = actions.find((a) => a.id === payload.actionId) || actions[0]
    if (text && act) {
      pendingSelection.value = text
      runSelectionAction(act)
    } else {
      focusInput()
    }
    return
  }
  if (payload.type === 'continueSelectionResult') {
    // From the floating result card: carry the original text + result into a chat
    // preset so the user can ask a follow-up about it.
    // An answer about a picture brings the picture, which says more than the text read in it.
    const withPicture = !!payload.dataUrl && addPicture(payload.dataUrl, '畫面截圖')
    const text = withPicture ? '' : (payload.text || '').trim()
    const result = (payload.result || '').trim()
    const chatPreset =
      settings.value.presets.find((p) => p.id === 'casual') ||
      settings.value.presets.find((p) => p.id !== 'translate')
    if (chatPreset) selectPreset(chatPreset.id)
    const label = (payload.actionName || '').trim() || '結果'
    pendingSelection.value = [
      text && `【原文】\n${text}`,
      result && `【${label}】\n${result}`,
    ]
      .filter(Boolean)
      .join('\n\n')
    showToast(withPicture ? '已帶入截圖與結果，輸入追問後送出' : '已帶入原文與結果，輸入追問後送出')
    focusInput()
    return
  }
  if (payload.type === 'askAboutPicture') {
    // A boxed part of the screen (capture hotkey): attached, waiting for the question.
    const chatPreset =
      settings.value.presets.find((p) => p.id === 'casual') ||
      settings.value.presets.find((p) => p.id !== 'translate')
    if (chatPreset) selectPreset(chatPreset.id)
    const question = (payload.text || '').trim()
    const picture = question && pictureAttachment(payload.dataUrl || '', '畫面截圖')
    if (picture) {
      // A ready question goes out at once; behind a reply still being written it waits in
      // the composer, unless the user has a draft there.
      if (!isStreaming.value) {
        // Sending empties the composer: what the user was writing there comes back.
        const draft = inputText.value
        const files = [...pendingImages.value]
        void handleSend(question, { images: [picture], displayContent: payload.actionName || question })
        inputText.value = draft
        pendingImages.value.push(...files)
        void nextTick(resizeTextarea)
      } else if (addPicture(picture.dataUrl, '畫面截圖')) {
        if (!inputText.value.trim()) inputText.value = question
        showToast('上一則還在回覆，已附上截圖，完成後再送出')
      }
      focusInput()
      return
    }
    if (addPicture(payload.dataUrl || '', '畫面截圖')) showToast('已附上截圖，輸入問題後送出')
    focusInput()
    return
  }
  if (payload.type === 'selectionAction') {
    const text = (payload.text || '').trim()
    if (text) {
      pendingSelection.value = text
      focusInput()
    } else {
      showToast('未偵測到反白文字，可直接輸入提問')
      focusInput()
    }
    return
  }
  if (payload.type === 'translateSelection') {
    const translatePreset = settings.value.presets.find((p) => p.id === 'translate')
    if (translatePreset) {
      selectPreset(translatePreset.id)
    }
    const text = (payload.text || '').trim()
    if (text) {
      nextTick(() => {
        handleSend(text)
      })
    } else {
      focusInput()
    }
  }
}

async function handleSaveSettings(nextSettings: AppSettings) {
  nextSettings.uiZoom = clampZoom(nextSettings.uiZoom)
  nextSettings.scaleWindowWithZoom = Boolean(nextSettings.scaleWindowWithZoom)
  if (hasBridge()) {
    // Save first: on failure the modal stays open with the draft intact.
    const res = await callApi('save_settings', nextSettings)
    if (!res?.ok) {
      showToast('設定儲存失敗，請再試一次')
      return
    }
    hotkeyError.value = res.hotkeyError
    translateHotkeyError.value = res.translateHotkeyError
    switchHotkeyError.value = res.switchHotkeyError
    captureHotkeyError.value = res.captureHotkeyError
    nextSettings.launchAtLogin = res.launchAtLogin
    // Typed keys are now stored (encrypted) by the host; the UI keeps only the flags.
    nextSettings.geminiApiKeySet = res.geminiApiKeySet
    nextSettings.anthropicApiKeySet = res.anthropicApiKeySet
    showToast(
      res.hotkeyError || res.translateHotkeyError || res.switchHotkeyError || res.captureHotkeyError
        ? '設定已儲存，部分熱鍵被佔用'
        : '設定已儲存'
    )
  }
  nextSettings.geminiApiKey = ''
  nextSettings.anthropicApiKey = ''
  delete nextSettings.geminiApiKeyClear
  delete nextSettings.anthropicApiKeyClear
  // As the host keeps it: the folder it saved, and computer access only with a folder.
  for (const p of nextSettings.presets) {
    p.workFolder = settings.value.presets.find((s) => s.id === p.id)?.workFolder || ''
    p.computerAccess = p.computerAccess === true && Boolean(p.workFolder)
  }
  settings.value = nextSettings
  showSettings.value = false
  themePreview.value = null
  motionPreview.value = null
  ambiencePreview.value = null
  glassPreview.value = null
  zoomPreviewDirty.value = false
  applyTheme()
  applyZoom()
  focusInput()
}

async function handleTogglePin() {
  settings.value.alwaysOnTop = !settings.value.alwaysOnTop
  if (hasBridge() && (await callApi('toggle_always_on_top', settings.value.alwaysOnTop)) === null) {
    settings.value.alwaysOnTop = !settings.value.alwaysOnTop
    return
  }
  showToast(settings.value.alwaysOnTop ? '已置頂' : '已取消置頂（點視窗外自動收起）')
}

const windowMode = ref<WindowMode>('normal')

async function toggleWindowMode(mode: Exclude<WindowMode, 'normal'>) {
  if (!hasBridge()) return
  const res = await callApi('toggle_window_mode', mode)
  windowMode.value = res?.mode ?? 'normal'
  if (windowMode.value === 'fullscreen') showToast('全螢幕 · F11 或 Esc 離開')
  focusInput()
}

async function exitWindowMode() {
  const res = await callApi('set_window_mode', 'normal')
  windowMode.value = res?.mode ?? 'normal'
}

const RESIZE_EDGES = ['n', 's', 'e', 'w', 'nw', 'ne', 'sw', 'se'] as const

function startWindowResize(edge: (typeof RESIZE_EDGES)[number]) {
  showSkinMenu.value = false
  void callApi('start_resize', edge)
}

const TOPBAR_CONTROLS = 'button, a, [role="button"], .zoom-control'
const TOPBAR_FIELDS = 'input, select, textarea, [contenteditable]'
/** How far a press on the title bar moves before it drags the window (CSS px). */
const TITLE_DRAG_PX = 4
let titlePress: { x: number; y: number } | null = null

// The title bar behaves like a native caption: a press anywhere on it (its tabs and
// buttons too, which fill most of it in a narrow window) drags the window once it has
// moved a few pixels, so a click stays a click; a double-click on empty space maximizes
// or restores. The drag is Windows' own move loop (app.py start_move), which keeps the
// window under the cursor across monitors of different scale; its mouseup goes to the
// loop, so the button pressed is not clicked as well. The second press of a double-click
// is told by `detail`.
function handleTopbarMousedown(e: MouseEvent) {
  const target = e.target as HTMLElement
  if (e.button !== 0 || target.closest(TOPBAR_FIELDS)) return
  if (e.detail >= 2 && !target.closest(TOPBAR_CONTROLS)) {
    void toggleWindowMode('maximized')
    return
  }
  titlePress = { x: e.screenX, y: e.screenY }
  window.addEventListener('mousemove', watchTitleDrag)
  window.addEventListener('mouseup', endTitlePress)
}

/** The 對話紀錄 sidebar's header row stands in the title bar's line and moves the window too. */
function handleSidebarMousedown(e: MouseEvent) {
  if ((e.target as HTMLElement).closest('.hp-head')) handleTopbarMousedown(e)
}

function watchTitleDrag(e: MouseEvent) {
  if (!titlePress) return
  if (!(e.buttons & 1)) {
    endTitlePress()
    return
  }
  if (Math.hypot(e.screenX - titlePress.x, e.screenY - titlePress.y) < TITLE_DRAG_PX) return
  endTitlePress()
  void callApi('start_move')
}

function endTitlePress() {
  titlePress = null
  window.removeEventListener('mousemove', watchTitleDrag)
  window.removeEventListener('mouseup', endTitlePress)
}

/**
 * User messages answered by a finished translation card (the same test MessageBubble
 * uses to draw one): their own text gets 朗讀 too. Streaming replies are skipped
 * before their content is read, so a delta does not recompute this.
 */
const translationSourceIds = computed(() => {
  const ids = new Set<string>()
  const list = currentMessages.value
  for (let i = 0; i < list.length - 1; i++) {
    const msg = list[i]
    const reply = list[i + 1]
    if (msg.role !== 'user' || !msg.content || reply.role !== 'assistant') continue
    if (reply.streaming || reply.error || reply.toolResult) continue
    if (parseTranslation(reply.content).structured) ids.add(msg.id)
  }
  return ids
})

/** Latest reply of the active preset, which can be regenerated once finished. */
const regenerableId = computed(() => {
  const list = currentMessages.value
  const last = list[list.length - 1]
  const prev = list[list.length - 2]
  if (!last || last.role !== 'assistant' || last.streaming || last.toolResult) return ''
  return prev?.role === 'user' && prev.request ? last.id : ''
})

async function handleRegenerate(assistantId: string) {
  const pid = activePreset.value.id
  const list = messagesByPreset[pid] || []
  const idx = list.findIndex((m) => m.id === assistantId)
  const user = idx > 0 ? list[idx - 1] : undefined
  if (!user?.request || streamingByPreset[pid]) return
  stopSpeaking()
  const replaced = list[idx]
  // Replace the last exchange with a fresh one carrying the same request.
  list.splice(idx - 1, 2)
  // The engine kept the old answer as context (unless it failed or was stopped): drop it
  // there too, or the next turn would still see the replaced reply.
  if (!replaced.error && !replaced.stopped) await callApi('drop_last_turn', pid)
  await handleSend(user.request.prompt, {
    displayContent: user.content,
    actionLabel: user.actionLabel,
    images: user.request.images,
  })
}

function handleEditMessage(userId: string) {
  const msg = currentMessages.value.find((m) => m.id === userId)
  if (!msg) return
  const { quote, question } = splitQuote(msg.content)
  inputText.value = question
  if (quote) quoteByPreset[activePreset.value.id] = quote
  else delete quoteByPreset[activePreset.value.id]
  const kept = (msg.images ?? []).filter((a) => a.dataUrl)
  if (kept.length) pendingImages.value = kept
  resizeTextarea()
  focusInput()
  showToast(
    kept.length < (msg.images?.length ?? 0)
      ? '已放回輸入框；較早訊息的附加檔案請重新加入'
      : '已放回輸入框，修改後按 Enter 送出'
  )
}

async function handleHide() {
  stopSpeaking()
  modelSelectRef.value?.close()
  showSkinMenu.value = false
  await callApi('hide_window')
}

async function handleCopy(text: string) {
  try {
    if (navigator.clipboard?.writeText) {
      await navigator.clipboard.writeText(text)
    } else {
      await callApi('copy_text', text)
    }
  } catch {
    await callApi('copy_text', text)
  }
}

async function handleOpenLogin() {
  await callApi('open_login_terminal')
}

function handleComposerKeydown(e: KeyboardEvent) {
  if (windowSwitcher.handleKeydown(e)) return
  if (slashPaletteItems.value.length > 0) {
    if (e.key === 'ArrowDown') {
      e.preventDefault()
      slashActiveIdx.value = (slashActiveIdx.value + 1) % slashPaletteItems.value.length
      return
    }
    if (e.key === 'ArrowUp') {
      e.preventDefault()
      slashActiveIdx.value =
        (slashActiveIdx.value - 1 + slashPaletteItems.value.length) %
        slashPaletteItems.value.length
      return
    }
    if (e.key === 'Tab') {
      e.preventDefault()
      const item = slashPaletteItems.value[slashActiveIdx.value] || slashPaletteItems.value[0]
      if (item) {
        inputText.value = item.cmd === 'clear' ? '/clear' : `/${item.cmd} `
        resizeTextarea()
      }
      return
    }
  }

  if (e.key === 'Enter' && !e.shiftKey && !e.isComposing) {
    e.preventDefault()
    handleSend()
    return
  }

  // Up/Down prompt history recall when empty or single-line
  const pid = activePreset.value.id
  const hist = historyByPreset[pid] || []
  if (e.key === 'ArrowUp' && !e.shiftKey && hist.length > 0 && !isMultiline.value) {
    const el = textareaRef.value
    if (!inputText.value || (el && el.selectionStart === 0)) {
      e.preventDefault()
      const cur = historyCursorByPreset[pid] ?? hist.length
      const nextIdx = Math.max(0, cur - 1)
      historyCursorByPreset[pid] = nextIdx
      inputText.value = hist[nextIdx]
      resizeTextarea()
    }
  } else if (e.key === 'ArrowDown' && !e.shiftKey && hist.length > 0 && !isMultiline.value) {
    const cur = historyCursorByPreset[pid] ?? hist.length
    if (cur < hist.length) {
      e.preventDefault()
      const nextIdx = cur + 1
      historyCursorByPreset[pid] = nextIdx
      inputText.value = nextIdx < hist.length ? hist[nextIdx] : ''
      resizeTextarea()
    }
  }
}

function handleGlobalKeydown(e: KeyboardEvent) {
  if (e.key === 'F11') {
    e.preventDefault()
    void toggleWindowMode('fullscreen')
    return
  }

  // F1 / Ctrl + / -> keyboard shortcut help
  if ((e.key === 'F1' || (e.ctrlKey && !e.altKey && e.key === '/')) && !showSettings.value) {
    e.preventDefault()
    showShortcuts.value = !showShortcuts.value
    if (showShortcuts.value) {
      showSkinMenu.value = false
      historyOverlay.value = false
      modelSelectRef.value?.close()
    }
    return
  }

  if (e.key === 'Escape') {
    if (previewImageSrc.value) {
      closeImagePreview()
    } else if (showComputerIntro.value) {
      showComputerIntro.value = false
      focusInput()
    } else if (showShortcuts.value) {
      showShortcuts.value = false
      focusInput()
    } else if (showSkinMenu.value) {
      showSkinMenu.value = false
      focusInput()
    } else if (computerMenuOpen.value) {
      computerMenuOpen.value = false
      focusInput()
    } else if (historyOverlay.value && !historyDocked.value) {
      historyOverlay.value = false
      focusInput()
    } else if (showSettings.value) {
      handleCloseSettings()
    } else if (windowSwitcher.active.value) {
      // Above the selection bar on screen, so it goes first.
      windowSwitcher.exit()
      focusInput()
    } else if (pendingSelection.value) {
      pendingSelection.value = ''
      focusInput()
    } else if (pendingQuote.value) {
      dropQuote()
    } else if (windowMode.value === 'fullscreen') {
      void exitWindowMode()
    } else {
      handleHide()
    }
    return
  }

  // Ctrl + (+) / (=) / (-) / (0) -> UI Zoom controls
  if (e.ctrlKey && !e.altKey) {
    if (e.key === '+' || e.key === '=' || e.code === 'Equal' || e.code === 'NumpadAdd') {
      e.preventDefault()
      if (!showSettings.value) adjustZoom(10)
      return
    }
    if (e.key === '-' || e.key === '_' || e.code === 'Minus' || e.code === 'NumpadSubtract') {
      e.preventDefault()
      if (!showSettings.value) adjustZoom(-10)
      return
    }
    if (!e.shiftKey && (e.key === '0' || e.code === 'Digit0' || e.code === 'Numpad0')) {
      e.preventDefault()
      if (!showSettings.value) resetZoom()
      return
    }
  }

  // The rest acts on the chat: nothing while something covers it, or Ctrl + L typed in
  // Settings empties a conversation nobody sees, and Ctrl + Shift + Y allows a hidden card.
  if (showSettings.value || showShortcuts.value || showComputerIntro.value || previewImageSrc.value) return

  // Number keys 1-9 execute Selection Action immediately when composer is empty
  if (
    pendingSelection.value &&
    !inputText.value &&
    !typesInField(e.target, textareaRef.value) &&
    !e.ctrlKey &&
    !e.altKey &&
    !e.metaKey &&
    !e.isComposing &&
    /^[1-9]$/.test(e.key)
  ) {
    const idx = parseInt(e.key, 10) - 1
    const actions = settings.value.selectionActions || []
    if (idx >= 0 && idx < actions.length) {
      e.preventDefault()
      runSelectionAction(actions[idx])
      return
    }
  }

  // Ctrl + Shift + Y / N -> allow / decline the oldest card waiting in this conversation.
  // Only these two keys answer a card from the keyboard: Enter never allows.
  if (
    e.ctrlKey &&
    e.shiftKey &&
    !e.altKey &&
    !e.metaKey &&
    (e.key.toLowerCase() === 'y' || e.key.toLowerCase() === 'n')
  ) {
    const oldest = oldestApproval(currentMessages.value)
    const sending = anyApprovalSending(currentMessages.value)
    if (oldest || sending) {
      e.preventDefault()
      // A held key, an answer still on its way, a card that only just became the one
      // these keys answer, or one out of view: nothing is answered (an unseen card is
      // scrolled into view instead, and the next press answers it).
      if (e.repeat || sending || !oldest) return
      if (performance.now() - firstApprovalSince < APPROVAL_ARM_MS) return
      if (!approvalInView(oldest.approval.interruptId)) {
        firstApprovalSince = performance.now()
        return
      }
      void resolveApproval(oldest.approval.interruptId, e.key.toLowerCase() === 'y')
    }
    return
  }

  // Ctrl + Shift + C -> Copy latest reply/translation
  if (e.ctrlKey && e.shiftKey && !e.altKey && e.key.toLowerCase() === 'c') {
    e.preventDefault()
    flashHint('copy')
    copyLatestReply()
    return
  }

  // Ctrl + Shift + Q -> Quote the text selected in a reply (the 引用追問 button)
  if (e.ctrlKey && e.shiftKey && !e.altKey && !e.metaKey && e.code === 'KeyQ') {
    e.preventDefault()
    const found = chatScrollRef.value && selectedReplyText(chatScrollRef.value)
    if (found) {
      window.getSelection()?.removeAllRanges()
      quoteReply(found.text)
    } else {
      showToast('先選取回覆裡的一段文字，再引用追問')
    }
    return
  }

  // Ctrl + Shift + V -> Paste latest reply back to previous window
  if (e.ctrlKey && e.shiftKey && !e.altKey && e.key.toLowerCase() === 'v') {
    e.preventDefault()
    pasteLatestReply()
    return
  }

  // Ctrl + Shift + R -> Speak latest reply/translation
  if (e.ctrlKey && e.shiftKey && !e.altKey && e.key.toLowerCase() === 'r') {
    e.preventDefault()
    flashHint('speak')
    speakLatestReply()
    return
  }

  // Ctrl + Shift + S / D -> The preset's web search / computer access switch (the
  // composer's globe and laptop buttons)
  if (
    e.ctrlKey &&
    e.shiftKey &&
    !e.altKey &&
    !e.metaKey &&
    (e.code === 'KeyS' || e.code === 'KeyD')
  ) {
    e.preventDefault()
    if (e.repeat) return
    if (e.code === 'KeyS') {
      if (webSearchState.value === 'none') showToast(webSearchInertReason('none'))
      else void toggleWebSearch()
    } else if (computerState.value === 'none') {
      showToast(computerInertReason('none'))
    } else {
      void toggleComputerAccess()
    }
    return
  }

  // Ctrl + Shift + E -> Cycle thinking effort without opening the model menu
  if (
    e.ctrlKey &&
    e.shiftKey &&
    !e.altKey &&
    !e.metaKey &&
    e.key.toLowerCase() === 'e'
  ) {
    e.preventDefault()
    cycleModelEffort()
    return
  }

  // Ctrl + M -> Toggle model picker
  if (
    e.ctrlKey &&
    !e.shiftKey &&
    !e.altKey &&
    !e.metaKey &&
    e.key.toLowerCase() === 'm'
  ) {
    e.preventDefault()
    showSkinMenu.value = false
    modelSelectRef.value?.toggle()
    return
  }

  if (e.ctrlKey && !e.altKey && !e.shiftKey) {
    const num = parseInt(e.key, 10)
    if (num >= 1 && num <= settings.value.presets.length) {
      e.preventDefault()
      selectPreset(settings.value.presets[num - 1].id)
      return
    }
    if (e.key.toLowerCase() === 'l') {
      e.preventDefault()
      flashHint('clear')
      handleClear()
      return
    }
    // Only in an empty composer: with text in it, Ctrl + Z undoes typing as anywhere.
    if (
      e.key.toLowerCase() === 'z' &&
      undoOffered.value &&
      !inputText.value &&
      !typesInField(e.target, textareaRef.value)
    ) {
      e.preventDefault()
      void handleUndoClear()
      return
    }
    if (e.key.toLowerCase() === 'h') {
      e.preventDefault()
      toggleHistory()
    }
  }
}

function handleGlobalWheel(e: WheelEvent) {
  if (!e.ctrlKey) return
  e.preventDefault()
  if (showSettings.value) return
  if (e.deltaY < 0) {
    adjustZoom(5)
  } else if (e.deltaY > 0) {
    adjustZoom(-5)
  }
}

function handleWindowClick() {
  if (showSkinMenu.value) showSkinMenu.value = false
  if (computerMenuOpen.value) computerMenuOpen.value = false
  if (historyOverlay.value) historyOverlay.value = false
}

async function initBridge() {
  if (!window.pywebview?.api) return
  try {
    const state = await window.pywebview.api.get_initial_state()
    reportGraphics()
    if (state.settings) {
      state.settings.uiZoom = clampZoom(state.settings.uiZoom ?? 100)
      state.settings.scaleWindowWithZoom = state.settings.scaleWindowWithZoom ?? true
      state.settings.selectionActionMode = state.settings.selectionActionMode || 'tooltip'
      state.settings.motionLevel = state.settings.motionLevel || 'full'
      state.settings.ambientEffects = state.settings.ambientEffects === true
      state.settings.glassBackdrop = state.settings.glassBackdrop === true
      if (!Array.isArray(state.settings.webShortcuts)) {
        state.settings.webShortcuts = JSON.parse(JSON.stringify(DEFAULT_WEB_SHORTCUTS))
      }
      if (!Array.isArray(state.settings.selectionActions) || state.settings.selectionActions.length === 0) {
        state.settings.selectionActions = JSON.parse(JSON.stringify(DEFAULT_SELECTION_ACTIONS))
      }
      if (!Array.isArray(state.settings.disabledLocalTools)) {
        state.settings.disabledLocalTools = []
      }
      if (!Array.isArray(state.settings.customPlugins)) {
        state.settings.customPlugins = []
      }
      settings.value = state.settings
    }
    if (Array.isArray(state.externalPlugins)) {
      externalPlugins.value = state.externalPlugins
    }
    if (state.pluginsDir) {
      pluginsDir.value = state.pluginsDir
    }
    if (state.models && state.models.length > 0) {
      models.value = state.models
    }
    if (state.quota && state.quota.length > 0) {
      setQuota(state.quota)
    }
    if (state.engineIcons && typeof state.engineIcons === 'object') {
      engineIcons.value = state.engineIcons
    }
    hotkeyError.value = state.hotkeyError
    translateHotkeyError.value = state.translateHotkeyError
    switchHotkeyError.value = state.switchHotkeyError ?? null
    captureHotkeyError.value = state.captureHotkeyError ?? null
    glassSupported.value = state.glassSupported === true
    appVersion.value = typeof state.appVersion === 'string' ? state.appVersion : ''
    void loadResumeCandidates()
    // A docked sidebar mounted before the bridge was there: its first search found nothing.
    historyPanelRef.value?.refresh()
    applyTheme()
    applyZoom()
    resizeTextarea()
    focusInput()
    // Started hidden (at login), the window has no focus: warm the palette now, unseen.
    window.setTimeout(() => {
      if (!document.hasFocus()) warmSlashPalette()
    }, 1500)
  } catch (err) {
    // Keep running on the built-in defaults, but say so instead of failing silently.
    console.error('initBridge failed', err)
    showToast('無法載入已儲存的設定，暫時使用預設值')
  }
}

onMounted(() => {
  onBridgeError(showToast)
  window.__flitEvent = handleStreamEvent
  window.__flitAction = handleHostAction
  window.__flitFocus = () => {
    // The host just brought the window forward. WebView2 does not always fire 'focus'
    // when a hidden window is shown again, which left the ambience paused (.idle).
    windowFocused.value = true
    revealShell()
    focusInput()
  }
  window.__flitWillHide = handleWillHide
  disposeTooltips = installTooltips()
  window.addEventListener('keydown', handleGlobalKeydown)
  window.addEventListener('wheel', handleGlobalWheel, { passive: false })
  window.addEventListener('click', handleWindowClick)
  window.addEventListener('resize', handleViewportResize)
  window.addEventListener('pywebviewready', initBridge)
  // Never left parked: any sign that the window is in use undoes the will-hide state.
  window.addEventListener('focus', revealShell)
  window.addEventListener('focus', handleWindowFocus)
  window.addEventListener('blur', handleWindowBlur)
  window.addEventListener('pointerdown', handlePointerDownCapture, true)
  window.addEventListener('keydown', handleKeyDownCapture, true)
  reducedMotionQuery?.addEventListener('change', handleReducedMotionChange)
  if (window.pywebview?.api) {
    initBridge()
  }
  applyZoom()
  resizeTextarea()
  focusInput()
  nextTick(() => {
    observePresetTabs()
    updateTabIndicator()
  })
  // Off the start path: a WebGL context costs some milliseconds. The bridge may not
  // be up yet when it runs at once, so it waits a little either way.
  if (typeof window.requestIdleCallback === 'function') {
    window.requestIdleCallback(probeGraphics, { timeout: 4000 })
  } else {
    window.setTimeout(probeGraphics, 1500)
  }
})

onUnmounted(() => {
  disposeTooltips?.()
  clearTimeout(deltaTimer)
  cancelAnimationFrame(revealFrame)
  clearTimeout(enterTimer)
  clearTimeout(justDoneTimer)
  window.removeEventListener('keydown', handleGlobalKeydown)
  window.removeEventListener('wheel', handleGlobalWheel)
  window.removeEventListener('click', handleWindowClick)
  window.removeEventListener('resize', handleViewportResize)
  window.removeEventListener('pywebviewready', initBridge)
  window.removeEventListener('focus', revealShell)
  window.removeEventListener('focus', handleWindowFocus)
  window.removeEventListener('blur', handleWindowBlur)
  window.removeEventListener('pointerdown', handlePointerDownCapture, true)
  window.removeEventListener('keydown', handleKeyDownCapture, true)
  tabObserver?.disconnect()
  clearTimeout(flashTimer)
  reducedMotionQuery?.removeEventListener('change', handleReducedMotionChange)
})
</script>

<template>
  <div
    class="shell"
    :class="{ dragging: isDraggingFile }"
    @dragover.prevent="handleDragOver"
    @dragleave.self="isDraggingFile = false"
    @drop.prevent="handleDrop"
  >
    <!-- Skin Ambient Glow -->
    <div class="ambient-glow" />
    <!-- Optional per-theme background effects (Settings → 外觀 → 動畫與背景). Held still under
         the Settings modal: its blurred backdrop would be redrawn on every frame, and
         the Settings card plays the effect instead. -->
    <ThemeAmbience
      v-if="ambienceOn"
      :skin="ambienceSkin"
      :active="windowFocused && !showSettings"
    />

    <!-- Frameless 8-Direction Window Resize Handles -->
    <template v-if="windowMode === 'normal'">
      <div
        v-for="edge in RESIZE_EDGES"
        :key="edge"
        class="win-resize-handle"
        :class="`edge-${edge}`"
        @mousedown.left.prevent.stop="startWindowResize(edge)"
      />
    </template>

    <!-- The window is a row (DESIGN.md "Rail"): the rail, 對話紀錄 when open, then the
         chat column with its title bar. The status bar runs under all of it. -->
    <div class="shell-body">
      <!-- Rail: 對話紀錄's toggle, one button per preset, 管理分頁 and 設定. A press on it
           moves the window like one on the title bar; its hints open to its right. -->
      <nav class="rail" data-hint-side="right" @mousedown="handleTopbarMousedown">
        <div class="rail-head">
          <button
            type="button"
            class="icon-btn rail-btn history-toggle"
            :class="{ open: showHistory }"
            :title="showHistory ? '收合對話紀錄 (Ctrl + H)' : '對話紀錄 (Ctrl + H)'"
            :aria-expanded="showHistory"
            @click.stop="toggleHistory"
          >
            <History :size="16" />
          </button>
        </div>
        <div ref="presetStripRef" class="preset-strip">
          <span class="tab-track" aria-hidden="true">
            <span v-show="tabIndicatorReady" ref="tabIndicatorRef" class="tab-indicator" />
          </span>
          <button
            v-for="(preset, index) in settings.presets"
            :key="preset.id"
            type="button"
            class="preset-tab"
            :class="{ active: preset.id === activePreset.id }"
            :aria-label="preset.name"
            :aria-current="preset.id === activePreset.id ? 'page' : undefined"
            :title="
              presetWaiting(preset.id)
                ? `${preset.name}：等待允許 (Ctrl + ${index + 1})`
                : unreadPresets.includes(preset.id) && !streamingByPreset[preset.id]
                  ? `${preset.name}：有新回覆 (Ctrl + ${index + 1})`
                  : `${preset.name} (Ctrl + ${index + 1})`
            "
            @click="selectPreset(preset.id)"
          >
            <PresetIcon :name="preset.icon" :size="16" :stroke-width="2" />
            <span
              v-if="streamingByPreset[preset.id]"
              class="tab-busy"
              :class="{ waiting: presetWaiting(preset.id) }"
            />
            <span v-else-if="unreadPresets.includes(preset.id)" class="tab-unread" />
          </button>
        </div>
        <!-- Outside the list, which scrolls: when the presets do not fit it would clip this. -->
        <button type="button" class="icon-btn rail-btn add-btn" title="管理分頁" @click="openSettings('presets')">
          <Plus :size="15" />
        </button>
        <button type="button" class="icon-btn rail-btn rail-settings" title="設定" @click="openSettings()">
          <Settings :size="16" />
        </button>
      </nav>

      <!-- 對話紀錄 sidebar (DESIGN.md "History Sidebar"): beside the chat in a wide window,
           over a dimmed chat in a narrow one (a click on the dimmed part closes it). Its
           header row lines up with the title bar and moves the window like it. -->
      <transition name="fade">
        <div v-if="showHistory && !historyDocked" class="history-scrim" aria-hidden="true" />
      </transition>
      <transition :name="historyDocked ? 'hp-dock' : 'hp-drawer'">
        <aside
          v-if="showHistory"
          class="history-sidebar"
          :class="{ overlay: !historyDocked }"
          @click.stop
          @mousedown="handleSidebarMousedown"
        >
          <HistoryPanel
            ref="historyPanelRef"
            :active-conv="activeConversationId"
            :presets="settings.presets"
            @open="openHistoryConversation"
            @new="handleClear"
            @export="exportHistoryConversation"
            @deleted="handleHistoryDeleted"
          />
        </aside>
      </transition>

      <div class="shell-column">
        <header class="topbar" @mousedown="handleTopbarMousedown">
          <!-- Where you are, as one line of text: an empty chat shows the preset's name (what
               it is for opens the chat itself), a conversation its first question. -->
          <div class="topbar-title">
            <span class="topbar-name" @pointerover="hintIfCut">{{ conversationTitle || activePreset.name }}</span>
          </div>
          <div class="topbar-actions">
            <!-- Compact UI Zoom Control -->
            <div class="zoom-control" @click.stop>
              <button
                type="button"
                class="zoom-btn"
                :disabled="settings.uiZoom <= MIN_ZOOM"
                title="縮小 (Ctrl + -)"
                @click="adjustZoom(-10)"
              >
                <Minus :size="11" />
              </button>
              <button
                type="button"
                class="zoom-readout"
                :class="{ modified: settings.uiZoom !== 100 }"
                title="重設縮放 (Ctrl + 0)"
                @click="resetZoom"
              >
                <RollingNumber :value="`${settings.uiZoom}%`" />
              </button>
              <button
                type="button"
                class="zoom-btn"
                :disabled="settings.uiZoom >= MAX_ZOOM"
                title="放大 (Ctrl + +)"
                @click="adjustZoom(10)"
              >
                <Plus :size="11" />
              </button>
            </div>

            <div class="divider-v" />

            <!-- One-Click Theme Skin Switcher (Grouped Dark / Light) -->
            <div class="popover-anchor" @click.stop>
              <button
                type="button"
                class="icon-btn"
                :class="{ pinned: showSkinMenu }"
                title="風格主題"
                @click="showSkinMenu = !showSkinMenu; historyOverlay = false; modelSelectRef?.close()"
              >
                <Palette :size="14" />
              </button>

              <transition name="qc-pop">
                <div v-if="showSkinMenu" class="glass-menu skin-menu">
                  <div class="menu-group-label">
                    <Moon :size="11" /><span>暗色系</span><span class="skin-menu-count">{{ darkSkins.length }}</span>
                  </div>
                  <div class="skin-menu-grid">
                    <ThemeSkinCard
                      v-for="skin in darkSkins"
                      :key="skin.id"
                      :skin="skin"
                      :selected="settings.theme === skin.id"
                      compact
                      @pick="selectSkin(skin.id)"
                    />
                  </div>

                  <div class="menu-group-label">
                    <Sun :size="11" /><span>亮色系</span><span class="skin-menu-count">{{ lightSkins.length }}</span>
                  </div>
                  <div class="skin-menu-grid">
                    <ThemeSkinCard
                      v-for="skin in lightSkins"
                      :key="skin.id"
                      :skin="skin"
                      :selected="settings.theme === skin.id"
                      compact
                      @pick="selectSkin(skin.id)"
                    />
                  </div>
                </div>
              </transition>
            </div>

            <button type="button" class="icon-btn" title="清空對話 (Ctrl + L)" @click="handleClear">
              <Eraser :size="14" />
            </button>

            <button
              type="button"
              class="icon-btn"
              :class="{ pinned: settings.alwaysOnTop }"
              :title="settings.alwaysOnTop ? '取消置頂' : '置頂'"
              @click="handleTogglePin"
            >
              <Pin v-if="settings.alwaysOnTop" :size="14" />
              <PinOff v-else :size="14" />
            </button>

            <button type="button" class="icon-btn" title="隱藏 (Esc)" @click="handleHide">
              <Minus :size="14" />
            </button>

            <!-- Windows-style caption glyphs: single square = maximize, two squares = restore -->
            <button
              type="button"
              class="icon-btn"
              :title="windowMode === 'normal' ? '最大化\n全螢幕 (F11)' : '還原'"
              @click="windowMode === 'normal' ? toggleWindowMode('maximized') : exitWindowMode()"
            >
              <svg
                width="14"
                height="14"
                viewBox="0 0 24 24"
                fill="none"
                stroke="currentColor"
                stroke-width="2"
                stroke-linejoin="round"
                aria-hidden="true"
              >
                <rect v-if="windowMode === 'normal'" x="4.5" y="4.5" width="15" height="15" rx="1.5" />
                <template v-else>
                  <rect x="3.5" y="8.5" width="12" height="12" rx="1.5" />
                  <path d="M8.5 8.5V5a1.5 1.5 0 0 1 1.5-1.5h9A1.5 1.5 0 0 1 20.5 5v9a1.5 1.5 0 0 1-1.5 1.5h-3.5" />
                </template>
              </svg>
            </button>

            <!-- Close puts Flit away like Esc and Alt+F4: it keeps running in the tray, where
                 結束 Flit quits it (the hotkeys work only while it runs). -->
            <button type="button" class="icon-btn close-btn" title="關閉 (Esc)" @click="handleHide">
              <X :size="15" />
            </button>
          </div>
        </header>

      <div class="shell-main">
    <!-- Banners -->
    <div v-if="hotkeyError || translateHotkeyError || switchHotkeyError || captureHotkeyError" class="banner">
      <span>{{ hotkeyError || translateHotkeyError || switchHotkeyError || captureHotkeyError }}</span>
      <button type="button" @click="openSettings('hotkeys')">更改熱鍵</button>
    </div>

    <div v-if="needsLogin" class="banner">
      <span>偵測到 agy CLI 尚未登入 Google 帳號</span>
      <button type="button" @click="handleOpenLogin">
        <Terminal :size="12" />
        開啟終端機登入
      </button>
    </div>

    <!-- Selection Multi-Action Bar -->
    <SelectionActionBar
      v-if="pendingSelection"
      :text="pendingSelection"
      :actions="settings.selectionActions"
      @run="runSelectionAction"
      @dismiss="pendingSelection = ''; focusInput()"
    />

    <!-- Chat Area -->
    <main ref="chatScrollRef" class="chat-canvas qc-edge-fade" @scroll.passive="handleChatScroll">
      <div
        v-if="currentMessages.length === 0"
        :key="`empty-${activePreset.id}`"
        class="empty-state"
        :class="presetSlide && `qc-slide-${presetSlide}`"
      >
        <p class="empty-lead">{{ activePreset.description || '隨叫隨到，用完即走' }}</p>
        <div
          v-if="resumeCandidate || (activePreset.starters && activePreset.starters.length)"
          class="command-section"
        >
          <div class="section-label">快速開始</div>
          <div class="command-list">
            <button
              v-if="resumeCandidate"
              type="button"
              class="command-row"
              :title="`繼續上次對話：${resumeCandidate.title}`"
              @click="continueConversation(resumeCandidate.conv, resumeCandidate.preset)"
            >
              <span class="cmd-left">
                <span class="cmd-icon icon-badge lg">
                  <History :size="12" />
                </span>
                <span class="cmd-text">繼續上次對話：{{ resumeCandidate.title }}</span>
              </span>
              <span class="cmd-return">
                <CornerDownLeft :size="11" />
              </span>
            </button>
            <button
              v-for="s in activePreset.starters || []"
              :key="s"
              type="button"
              class="command-row"
              @click="handleSend(s)"
            >
              <span class="cmd-left">
                <span class="cmd-icon icon-badge lg">
                  <PresetIcon :name="activePreset.icon" :size="12" />
                </span>
                <span class="cmd-text">{{ s }}</span>
              </span>
              <span class="cmd-return">
                <CornerDownLeft :size="11" />
              </span>
            </button>
          </div>
        </div>
      </div>

      <div
        v-else
        :key="`list-${activePreset.id}`"
        class="messages-list"
        :class="presetSlide && `qc-slide-${presetSlide}`"
      >
        <MessageBubble
          v-for="msg in currentMessages"
          :key="msg.id"
          :message="msg"
          :preset-id="activePreset.id"
          :preset-name="activePreset.name"
          :preset-icon="activePreset.icon"
          :preset-accent="activeSkin.previewAccent"
          :can-paste-back="hasPrevWindow"
          :can-regenerate="msg.id === regenerableId"
          :can-edit="msg.role === 'user' && !streamingByPreset[activePreset.id]"
          :speak-source="translationSourceIds.has(msg.id)"
          @copy="handleCopy"
          @paste-back="handlePasteBack"
          @preview-image="openImagePreview"
          @regenerate="handleRegenerate"
          @edit="handleEditMessage"
          :can-lookup="!streamingByPreset[activePreset.id]"
          @lookup="(word) => handleSend(word)"
          @open-url="openMarkdownLink"
          @save-table="saveTableCsv"
          @save-code="saveCode"
          @stop="handleStop"
          :first-approval-id="firstApprovalId"
          @resolve-approval="resolveApproval"
          @approval-remember="setApprovalRemember"
        />
      </div>

      <div v-if="awayFromBottom && currentMessages.length" class="jump-latest-wrap">
        <button type="button" class="jump-latest" @click="jumpToLatest">
          <ArrowDown :size="12" />
          <span>{{
            waitingForApproval ? '回到最新 · 等待你允許' : streamingByPreset[activePreset.id] ? '回到最新 · 回覆中' : '回到最新'
          }}</span>
        </button>
      </div>
    </main>

    <QuoteButton :root="chatScrollRef" @quote="quoteReply" />

    <!-- Toast -->
    <transition name="fade">
      <div v-if="toastText" class="toast">{{ toastText }}</div>
      <div v-else-if="undoOffered" class="toast undo-toast" role="status">
        <span>已清空「{{ clearUndo.offer.value?.presetName }}」</span>
        <button type="button" class="undo-btn" title="復原 (Ctrl + Z)" @click="handleUndoClear">復原</button>
      </div>
    </transition>

    <!-- Image Lightbox -->
    <transition name="fade">
      <div v-if="previewImageSrc" class="image-lightbox qc-scrim" title="關閉 (Esc)" @click="closeImagePreview">
        <img :src="previewImageSrc" alt="圖片預覽" @click.stop />
        <button type="button" class="lightbox-close" title="關閉 (Esc)" @click.stop="closeImagePreview">
          <X :size="16" />
        </button>
      </div>
    </transition>

    <!-- Composer -->
    <section class="composer-area">
      <!-- Window switcher: what follows "/w " in the composer filters the open windows -->
      <WindowSwitcherList
        v-if="switcherActive"
        :entries="switcherEntries"
        :active-idx="switcherIdx"
        :loading="switcherLoading"
        :query="windowSwitcherQuery ?? ''"
        :can-paste="hasReplyToPaste"
        :bound="chatScrollRef"
        @hover="windowSwitcher.hover"
        @pick="windowSwitcher.pick"
      />

      <!-- Unified Slash Command Palette (/web shortcuts, /local tools, /clear, /w) -->
      <div
        v-else-if="slashPaletteItems.length > 0"
        ref="slashPaletteRef"
        class="slash-palette qc-pop-in-up"
        :class="{ 'slash-warm': slashWarm }"
      >
        <span
          class="qc-glide"
          :class="{ off: !slashGlide.on }"
          :style="glideStyle(slashGlide)"
          aria-hidden="true"
        />
        <button
          v-for="(item, idx) in slashPaletteItems"
          :key="item.id"
          type="button"
          class="slash-row"
          :class="{ active: idx === slashActiveIdx }"
          @mousemove="handleSlashMouseMove(idx, $event)"
          @mousedown.prevent="executeSlashPaletteItem(item)"
        >
          <div class="slash-left">
            <span class="slash-icon icon-badge lg" :class="item.kind">
              <Globe v-if="item.kind === 'web'" :size="13" />
              <Puzzle v-else-if="item.kind === 'plugin'" :size="13" />
              <Wrench v-else-if="item.kind === 'tool'" :size="13" />
              <AppWindow v-else-if="item.id === 'builtin-w'" :size="13" />
              <Eraser v-else :size="13" />
            </span>
            <code class="slash-cmd">/{{ item.cmd }}</code>
            <span v-if="item.title" class="slash-title">{{ item.title }}</span>
            <span class="slash-desc">{{ item.subtitle }}</span>
          </div>
          <span class="kbd key-w">{{ idx === slashActiveIdx ? '↵' : 'Tab' }}</span>
        </button>
      </div>

      <!-- Instant Auto-Detected Local Tool / Web Pattern Strip -->
      <div v-else-if="instantSuggestions.length > 0" class="instant-strip">
        <div v-for="s in instantSuggestions" :key="s.id" class="instant-card">
          <div class="instant-left">
            <span class="instant-badge" :class="s.kind">{{ s.badge }}</span>
            <span v-if="s.swatch" class="instant-swatch" :style="{ background: s.swatch }" />
            <div class="instant-text">
              <span class="instant-title">{{ s.title }}</span>
              <span class="instant-sub">{{ s.preview }}</span>
            </div>
          </div>
          <div class="instant-actions">
            <button
              v-if="s.url"
              type="button"
              class="act-btn primary"
              @click="handleInstantOpen(s)"
            >
              <ExternalLink :size="12" />
              <span>開啟</span>
            </button>
            <button
              v-if="s.copyValue"
              type="button"
              class="act-btn primary"
              @click="handleInstantCopy(s)"
            >
              <Copy :size="12" />
              <span>複製</span>
            </button>
            <button
              v-if="s.toolResult"
              type="button"
              class="act-btn"
              @click="handleInstantExpand(s)"
            >
              <span>展開</span>
            </button>
          </div>
        </div>
      </div>

      <!-- 引用追問: the passage the next message is about -->
      <div v-if="pendingQuote" class="quote-strip qc-pop-in-up">
        <div class="qc-quote" :title="pendingQuote.length > 80 ? pendingQuote.slice(0, 400) : undefined">{{ pendingQuote }}</div>
        <button type="button" class="quote-remove" title="取消引用 (Esc)" @click="dropQuote">
          <X :size="13" />
        </button>
      </div>

      <!-- Pending Image Thumbnails -->
      <div v-if="pendingImages.length" class="attach-strip">
        <div
          v-for="img in pendingImages"
          :key="img.id"
          class="attach-item"
          :class="{ file: (img.kind ?? 'image') !== 'image' }"
          :title="img.name"
        >
          <img
            v-if="(img.kind ?? 'image') === 'image'"
            :src="img.dataUrl"
            :alt="img.name"
            title="放大檢視"
            @click="openImagePreview(img.dataUrl)"
          />
          <template v-else>
            <span class="attach-file-icon">
              <FileAudio v-if="img.kind === 'audio'" :size="16" />
              <FileVideo v-else-if="img.kind === 'video'" :size="16" />
              <FileCode2 v-else-if="img.kind === 'text'" :size="16" />
              <FileText v-else :size="16" />
            </span>
            <span class="attach-file-text">
              <span class="attach-file-name">{{ img.name }}</span>
              <span class="attach-file-meta">
                {{ ATTACHMENT_KIND_LABEL[img.kind!] }} · {{ formatBytes(img.size) }}
              </span>
            </span>
          </template>
          <button type="button" class="attach-remove" title="移除附件" @click="removePendingImage(img.id)">
            <X :size="10" />
          </button>
        </div>
      </div>

      <div
        class="composer-box"
        :class="{
          multiline: isMultiline,
          generating: isStreaming,
          'just-done': justDone,
          'qc-sent': composerSent,
        }"
      >
        <span v-if="justDone && !isStreaming" class="composer-sheen" aria-hidden="true"></span>
        <input
          ref="fileInputRef"
          type="file"
          :accept="ATTACHMENT_ACCEPT"
          multiple
          hidden
          @change="handleFileInputChange"
        />
        <textarea
          ref="textareaRef"
          v-model="inputText"
          rows="1"
          :placeholder="
            pendingSelection
              ? '按數字鍵執行上方動作，或直接輸入自訂指令 + Enter…'
              : pendingQuote
                ? '針對引用的這段追問…'
                : `問「${activePreset.name}」任何事，/ 叫出工具`
          "
          @input="resizeTextarea"
          @keydown="handleComposerKeydown"
          @paste="handlePaste"
        />

        <!-- Under the text: what goes with the message on the left, sending on the right. -->
        <div class="composer-tools">
          <button
            type="button"
            class="attach-btn"
            title="附加檔案&#10;貼上 (Ctrl + V)"
            @click="openFilePicker"
          >
            <Plus :size="16" />
          </button>
          <button
            v-if="webSearchState !== 'none'"
            type="button"
            class="attach-btn search-btn"
            :class="{ on: webSearchOn && webSearchState === 'ready', muted: webSearchState === 'outdated' }"
            :title="webSearchTitle"
            :aria-pressed="webSearchOn && webSearchState === 'ready'"
            :disabled="isStreaming"
            @click="toggleWebSearch"
          >
            <Globe :size="15" />
          </button>
          <!-- 操作電腦: a switch while off; once on, one button with the work folder that
               opens a small menu (change the folder, turn it off). -->
          <div v-if="computerState !== 'none'" class="computer-anchor" @click.stop>
            <button
              v-if="computerOn && computerState === 'ready'"
              type="button"
              class="computer-pill"
              :class="{ open: computerMenuOpen }"
              :title="`操作電腦：${computerFolder}`"
              aria-haspopup="menu"
              :aria-expanded="computerMenuOpen"
              :disabled="isStreaming"
              @click="computerMenuOpen = !computerMenuOpen"
            >
              <LaptopMinimal :size="15" />
              <span class="folder-name">{{ computerFolder }}</span>
              <ChevronDown :size="13" class="computer-pill-chevron" />
            </button>
            <button
              v-else
              type="button"
              class="attach-btn search-btn computer-btn"
              :class="{ muted: computerState === 'outdated' }"
              :title="computerTitle"
              aria-pressed="false"
              :disabled="isStreaming"
              @click="toggleComputerAccess"
            >
              <LaptopMinimal :size="15" />
            </button>
            <transition name="qc-pop-up">
              <div v-if="computerMenuOpen && computerOn" class="computer-menu" role="menu">
                <div class="computer-menu-head">
                  <FolderOpen :size="14" />
                  <div class="computer-menu-folder">
                    <span class="computer-menu-name">{{ computerFolder }}</span>
                    <span class="computer-menu-path">{{ activePreset.workFolder }}</span>
                  </div>
                </div>
                <button type="button" class="computer-menu-item" role="menuitem" @click="changeWorkFolder">
                  <FolderSync :size="14" />
                  <span>更換資料夾</span>
                </button>
                <button
                  type="button"
                  class="computer-menu-item"
                  role="menuitem"
                  @click="turnComputerOffFromMenu"
                >
                  <Power :size="14" />
                  <span>關閉操作電腦</span>
                  <span class="computer-menu-keys"><span class="kbd">Ctrl</span><span class="kbd">Shift</span><span class="kbd">D</span></span>
                </button>
              </div>
            </transition>
          </div>
          <span class="composer-tools-gap" />
          <ModelSelect
            ref="modelSelectRef"
            variant="composer"
            :model-value="activeModelSlug"
            :models="models"
            :quota-groups="quotaGroups"
            :engine-icons="engineIcons"
            refreshable
            :refreshing="refreshingQuota"
            @update:model-value="selectModel"
            @refresh="handleRefreshModels"
            @open-change="(isOpen) => { if (isOpen) { showSkinMenu = false } else { focusInput() } }"
          />
          <button
            v-if="isStreaming"
            type="button"
            class="submit-btn stop"
            title="停止"
            @click="handleStop"
          >
            <span class="stop-ring" />
            <span class="stop-glyph" />
          </button>
          <button
            v-else
            type="button"
            class="submit-btn"
            :disabled="!canSend"
            title="送出 (Enter)"
            @click="handleSend()"
          >
            <ArrowUp :size="15" :stroke-width="2.3" />
          </button>
        </div>
      </div>
    </section>

        </div>
      </div>
    </div>

    <!-- Bottom Action Bar -->
    <footer class="action-bar">
      <div class="bar-left">
        <!-- The status last: its wording changes, and nothing after it moves. -->
        <span class="hotkey-readout">
          <span v-for="part in hotkeyParts" :key="part" class="kbd">{{ part }}</span>
        </span>
        <span
          class="status-dot"
          :class="{ busy: isStreaming || warmStateByPreset[activePreset.id] === 'warming' }"
        />
        <span class="bar-label">{{ statusLabel }}</span>
      </div>

      <div class="bar-right">
        <button
          type="button"
          class="action-hint bar-action hint-copy"
          :class="{ flash: flashingHint === 'copy' }"
          title="複製回覆 (Ctrl + Shift + C)"
          @click="flashHint('copy'); copyLatestReply()"
        >
          <span>複製</span>
          <span class="kbd">Ctrl</span>
          <span class="kbd">Shift</span>
          <span class="kbd">C</span>
        </button>
        <span class="bar-sep sep-copy" />
        <button
          type="button"
          class="action-hint bar-action hint-speak"
          :class="{ flash: flashingHint === 'speak' }"
          title="朗讀回覆 (Ctrl + Shift + R)"
          @click="flashHint('speak'); speakLatestReply()"
        >
          <span>朗讀</span>
          <span class="kbd">Ctrl</span>
          <span class="kbd">Shift</span>
          <span class="kbd">R</span>
        </button>
        <span class="bar-sep sep-speak" />
        <button
          type="button"
          class="action-hint bar-action hint-clear"
          :class="{ flash: flashingHint === 'clear' }"
          title="清空對話 (Ctrl + L)"
          @click="flashHint('clear'); handleClear()"
        >
          <span>清空</span>
          <span class="kbd">Ctrl</span>
          <span class="kbd">L</span>
        </button>
        <span class="bar-sep sep-clear" />
        <button type="button" class="action-hint bar-action hint-hide" title="隱藏 (Esc)" @click="handleHide">
          <span>隱藏</span>
          <span class="kbd">Esc</span>
        </button>
        <span class="bar-sep" />
        <button
          type="button"
          class="action-hint bar-action shortcuts-btn"
          title="快捷鍵 (F1 或 Ctrl + /)"
          @click="showShortcuts = true"
        >
          <span class="shortcuts-btn-label">快捷鍵</span>
          <span class="kbd">F1</span>
        </button>
      </div>
    </footer>

    <transition name="fade">
      <ComputerAccessIntro
        v-if="showComputerIntro"
        :has-folder="Boolean(activePreset.workFolder)"
        @confirm="confirmComputerIntro"
        @close="showComputerIntro = false; focusInput()"
      />
    </transition>

    <transition name="fade">
      <ShortcutsHelp
        v-if="showShortcuts"
        :hotkey="settings.hotkey"
        :translate-hotkey="settings.translateHotkey"
        :switch-hotkey="settings.switchHotkey ?? 'Alt+W'"
        :capture-hotkey="settings.captureHotkey ?? 'Alt+Q'"
        :preset-count="settings.presets.length"
        @close="showShortcuts = false; focusInput()"
      />
    </transition>

    <SettingsModal
      v-if="showSettings"
      :settings="settings"
      :models="models"
      :quota-groups="quotaGroups"
      :engine-icons="engineIcons"
      :refreshing-quota="refreshingQuota"
      :external-plugins="externalPlugins"
      :plugins-dir="pluginsDir"
      :hotkey-error="hotkeyError"
      :translate-hotkey-error="translateHotkeyError"
      :switch-hotkey-error="switchHotkeyError"
      :capture-hotkey-error="captureHotkeyError"
      :glass-supported="glassSupported"
      :app-version="appVersion"
      :initial-page="settingsPage"
      @close="handleCloseSettings"
      @save="handleSaveSettings"
      @preview-theme="handlePreviewTheme"
      @preview-motion="handlePreviewMotion"
      @preview-ambience="handlePreviewAmbience"
      @preview-glass="handlePreviewGlass"
      @preview-zoom="handlePreviewZoom"
      @reload-plugins="handleReloadPlugins"
      @refresh-models="handleRefreshModels"
      @work-folder-picked="applyWorkFolder"
      @history-cleared="handleHistoryCleared"
    />
  </div>
</template>

<style scoped>
.shell {
  display: flex;
  flex-direction: column;
  width: 100%;
  height: 100%;
  background: var(--bg-root);
  position: relative;
  overflow: hidden;
  transition: background var(--dur-base) ease;
}

/* Glass (DESIGN.md "Glass"): the tinted window background is #app's (main.css), so a
   parked shell still shows it; content surfaces keep their opaque colours. */
html[data-glass] .shell {
  background: transparent;
}

/* Summon (DESIGN.md "Motion"): parked transparent right before the window hides
   (data-enter='pre', see handleWillHide), the shell fades in on the next show
   instead of flashing the previous frame. */
html[data-enter='pre'] .shell {
  opacity: 0;
}

html[data-motion='full'][data-enter='run'] .shell {
  animation: shellSummon 0.17s var(--ease-out) both;
}

html[data-motion='reduced'][data-enter='run'] .shell {
  animation: shellFadeIn var(--dur-fast) ease-out both;
}

@keyframes shellSummon {
  from {
    opacity: 0;
    transform: translateY(6px) scale(0.985);
  }
  to {
    opacity: 1;
    transform: none;
  }
}

@keyframes shellFadeIn {
  from {
    opacity: 0;
  }
}

.shell.dragging::after {
  content: '放開以附加檔案提問';
  position: absolute;
  inset: 10px;
  border-radius: 12px;
  border: 2px dashed var(--skin-accent);
  background: color-mix(in srgb, var(--bg-root) 80%, transparent);
  backdrop-filter: blur(6px);
  color: var(--text-primary);
  font-size: 15px;
  font-weight: 600;
  display: flex;
  align-items: center;
  justify-content: center;
  z-index: 80;
  pointer-events: none;
}

.ambient-glow {
  position: absolute;
  top: 0;
  left: 0;
  right: 0;
  height: 130px;
  background: var(--skin-glow);
  pointer-events: none;
  z-index: 0;
  transition: background var(--dur-slow) ease;
}

.topbar {
  container-type: inline-size;
  container-name: topbar;
  position: relative;
  z-index: 15;
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  height: 46px;
  /* The title starts at the chat's own left edge (.chat-canvas): the reply cards, the
     composer, an empty chat's lead line and 快速開始. */
  padding: 0 11px 0 14px;
  border-bottom: 1px solid var(--border-subtle);
  user-select: none;
  flex-shrink: 0;
}

.topbar-title {
  display: flex;
  flex: 1 1 auto;
  align-items: center;
  gap: 6px;
  min-width: 0;
  /* At the narrowest the window's buttons win: the title is cut, never pushed over them. */
  overflow: hidden;
  font-size: 13px;
  white-space: nowrap;
}

.topbar-name {
  min-width: 0;
  overflow: hidden;
  text-overflow: ellipsis;
  font-weight: 600;
  color: var(--text-primary);
}

/* Rail (DESIGN.md "Rail"): a column of icon buttons down the window's left edge. Its
   top cell is as tall as the title bar and carries its line on. */
.rail {
  position: relative;
  z-index: 15;
  display: flex;
  flex-direction: column;
  align-items: center;
  flex: 0 0 var(--rail-w);
  width: var(--rail-w);
  min-height: 0;
  padding-bottom: 8px;
  border-right: 1px solid var(--border-subtle);
  user-select: none;
}

.rail-head {
  display: flex;
  align-items: center;
  justify-content: center;
  flex-shrink: 0;
  width: 100%;
  height: 46px;
  border-bottom: 1px solid var(--border-subtle);
}

.icon-btn.rail-btn {
  width: 32px;
  height: 32px;
  border-radius: 9px;
  flex-shrink: 0;
}

.rail-settings {
  margin-top: auto;
}

.preset-strip {
  position: relative;
  isolation: isolate;
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: 4px;
  width: 100%;
  padding: 8px 0 4px;
  overflow-x: hidden;
  overflow-y: auto;
  scrollbar-width: none;
  /* As tall as its buttons (it shrinks and scrolls when they do not fit), so 管理分頁's
     button, outside it, follows the last one. */
  flex: 0 1 auto;
  min-height: 0;
}

/* Full motion: the active preset's background is one box that stretches to the next
   button like a rubber band (updateTabIndicator sets top / bottom / left / width). Its
   offsets count from a zero-size track at the list's start, so the list's height never
   moves it. */
.tab-track {
  position: absolute;
  top: 0;
  left: 0;
  width: 0;
  height: 0;
  z-index: -1;
}

.tab-indicator {
  display: none;
  position: absolute;
  border-radius: 9px;
  background: var(--skin-accent-soft);
  pointer-events: none;
  transition:
    top var(--dur-spring) var(--spring),
    bottom var(--dur-spring) var(--spring);
}

/* The edge on the side it moves toward leads; the trailing edge follows 70ms later. */
.tab-indicator.lead-down {
  transition-delay: 70ms, 0ms;
}

.tab-indicator.lead-up {
  transition-delay: 0ms, 70ms;
}

html[data-motion='full'] .tab-indicator {
  display: block;
}

html[data-motion='full'] .preset-tab.active {
  background: transparent;
}

.preset-strip::-webkit-scrollbar {
  display: none;
}

.preset-tab {
  position: relative;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 32px;
  height: 32px;
  border-radius: 9px;
  border: none;
  background: transparent;
  color: var(--text-muted);
  cursor: pointer;
  flex-shrink: 0;
  transition:
    background var(--dur-fast) ease,
    color var(--dur-fast) ease;
}

.preset-tab:hover {
  background: var(--bg-hover);
  color: var(--text-primary);
}

.preset-tab.active {
  background: var(--skin-accent-soft);
  color: var(--skin-accent);
}

/* A reply is on its way in this preset: a dot on the button's corner. */
.tab-busy {
  position: absolute;
  top: 4px;
  right: 4px;
  width: 6px;
  height: 6px;
  border-radius: 50%;
  background: var(--skin-accent);
  animation: pulseBusy 1s infinite;
}

@keyframes pulseBusy {
  0%, 100% { opacity: 0.3; }
  50% { opacity: 1; }
}

/* The preset's reply waits for the user's answer on an approval card. */
.tab-busy.waiting {
  background: var(--warning);
  animation: none;
}

/* A reply ended while this preset was not in view: still, where the busy dot was. */
.tab-unread {
  position: absolute;
  top: 4px;
  right: 4px;
  width: 6px;
  height: 6px;
  border-radius: 50%;
  background: var(--skin-accent);
}

.topbar-actions {
  display: flex;
  align-items: center;
  gap: 3px;
  flex-shrink: 0;
  margin-left: auto;
}

.popover-anchor {
  position: relative;
}

/* 對話紀錄 sidebar (DESIGN.md "History Sidebar"): between the rail and the chat column.
   Its toggle, open, is pressed in a neutral tone, never the accent of the active preset
   under it. */
.history-toggle.open {
  background: var(--bg-active);
  color: var(--text-primary);
}

.shell-body {
  --rail-w: 46px;
  position: relative;
  display: flex;
  flex: 1 1 auto;
  min-height: 0;
}

.shell-column {
  display: flex;
  flex-direction: column;
  flex: 1 1 auto;
  min-width: 0;
  min-height: 0;
}

.shell-main {
  display: flex;
  flex-direction: column;
  flex: 1 1 auto;
  min-width: 0;
  min-height: 0;
}

.history-sidebar {
  display: flex;
  flex-direction: column;
  flex: 0 0 248px;
  width: 248px;
  min-height: 0;
  padding: 0 8px 6px;
  border-right: 1px solid var(--border-subtle);
  background: color-mix(in srgb, var(--bg-surface) 35%, transparent);
}

/* Narrow window: the same sidebar over the chat, which dims behind it. */
.history-sidebar.overlay {
  position: absolute;
  top: 0;
  bottom: 0;
  left: var(--rail-w);
  z-index: 41;
  width: min(300px, calc(100% - var(--rail-w) - 56px));
  background: var(--bg-popover);
  background-image: var(--grain);
  box-shadow: var(--shadow-popover), var(--specular);
}

.history-scrim {
  position: absolute;
  inset: 0 0 0 var(--rail-w);
  z-index: 40;
  background: color-mix(in srgb, var(--bg-root) 55%, transparent);
}

/* Docked: it opens by widening, so the chat beside it moves over instead of jumping. */
.hp-dock-enter-active,
.hp-dock-leave-active {
  overflow: hidden;
  transition:
    flex-basis var(--dur-fast) ease-out,
    width var(--dur-fast) ease-out,
    padding var(--dur-fast) ease-out,
    opacity var(--dur-fast) ease-out;
}

.hp-dock-enter-from,
.hp-dock-leave-to {
  flex-basis: 0;
  width: 0;
  padding-left: 0;
  padding-right: 0;
  opacity: 0;
}

html[data-motion='off'] .hp-dock-enter-active,
html[data-motion='off'] .hp-dock-leave-active {
  transition: none;
}

.hp-drawer-enter-active {
  transition: opacity var(--dur-fast) ease-out;
}

.hp-drawer-leave-active {
  transition: opacity var(--dur-fast) ease-in;
}

.hp-drawer-enter-from,
.hp-drawer-leave-to {
  opacity: 0;
}

/* Full motion: the narrow-window drawer slides in from the edge on the spring. */
html[data-motion='full'] .hp-drawer-enter-active {
  transition:
    transform var(--dur-spring) var(--spring),
    opacity var(--dur-fast) ease-out;
}

html[data-motion='full'] .hp-drawer-leave-active {
  transition:
    transform var(--dur-fast) ease-in,
    opacity var(--dur-fast) ease-in;
}

html[data-motion='full'] .hp-drawer-enter-from,
html[data-motion='full'] .hp-drawer-leave-to {
  transform: translateX(-100%);
  opacity: 1;
}

.glass-menu {
  /* Both title-bar pop-ups open below their button, at the right (main.css qc-pop). */
  --pop-origin: top right;
  position: absolute;
  top: calc(100% + 6px);
  right: 0;
  padding: 5px;
  border-radius: 11px;
  background: var(--bg-popover);
  background-image: var(--grain);
  box-shadow: var(--shadow-popover), var(--specular);
  z-index: 50;
}

.menu-group-label {
  display: flex;
  align-items: center;
  gap: 5px;
  font-size: 10.5px;
  font-weight: 600;
  color: var(--text-muted);
  padding: 4px 8px 4px;
}

.skin-menu {
  width: min(452px, calc(100vw - 24px));
  max-height: min(520px, calc(100vh - 70px));
  overflow-y: auto;
  padding: 6px;
}

.skin-menu-grid {
  display: grid;
  grid-template-columns: repeat(3, minmax(0, 1fr));
  gap: 7px;
  padding: 2px 4px 6px;
}

.skin-menu-count {
  padding: 0 5px;
  border-radius: 999px;
  background: var(--bg-elevated);
  color: var(--text-muted);
  font-size: 10px;
  white-space: nowrap;
  flex-shrink: 0;
}

.divider-v {
  width: 1px;
  height: 15px;
  background: var(--border-subtle);
  margin: 0 2px;
  flex-shrink: 0;
}

.zoom-control {
  display: inline-flex;
  align-items: center;
  height: 27px;
  border-radius: 7px;
  border: 1px solid var(--border-subtle);
  background: var(--bg-surface);
  box-shadow: var(--specular);
  overflow: hidden;
  flex-shrink: 0;
}

.zoom-btn {
  width: 20px;
  height: 100%;
  border: none;
  background: transparent;
  color: var(--text-muted);
  display: inline-flex;
  align-items: center;
  justify-content: center;
  cursor: pointer;
  transition: background var(--dur-fast) ease, color var(--dur-fast) ease;
}

.zoom-btn:hover:not(:disabled) {
  background: var(--bg-hover);
  color: var(--text-primary);
}

.zoom-btn:disabled {
  opacity: 0.35;
  cursor: not-allowed;
}

.zoom-readout {
  min-width: 34px;
  height: 100%;
  padding: 0 3px;
  border: none;
  border-left: 1px solid var(--border-subtle);
  border-right: 1px solid var(--border-subtle);
  background: transparent;
  color: var(--text-secondary);
  font-family: var(--font-mono);
  font-size: 10.5px;
  font-weight: 600;
  line-height: 1;
  cursor: pointer;
  transition: background var(--dur-fast) ease, color var(--dur-fast) ease;
}

.zoom-readout:hover {
  background: var(--bg-hover);
  color: var(--text-primary);
}

.zoom-readout.modified {
  color: var(--skin-accent);
  background: var(--skin-accent-soft);
}

/* The control clips its segments to its rounded box (overflow: hidden), so the shared
   focus ring, drawn 1px outside a button, came out as a lone accent bar beside the
   readout (only the side facing the next segment survived). Inside the control the
   ring is drawn within the focused segment instead, rounded to sit inside the
   control's own corners; the readout's dividers step aside while it shows. */
.zoom-control button:focus-visible {
  outline-offset: -2px;
  border-radius: 6px;
}

.zoom-readout:focus-visible {
  border-color: transparent;
}

.icon-btn {
  width: 27px;
  height: 27px;
  border-radius: 7px;
  border: 1px solid transparent;
  background: transparent;
  color: var(--text-muted);
  display: inline-flex;
  align-items: center;
  justify-content: center;
  cursor: pointer;
  transition: all var(--dur-fast) ease;
}

.icon-btn:hover {
  background: var(--bg-hover);
  color: var(--text-primary);
}

/* Close turns red on hover, like Windows' own caption button. */
.icon-btn.close-btn:hover {
  background: var(--danger-soft);
  color: var(--danger);
}

.icon-btn.pinned {
  color: var(--skin-accent);
  background: var(--skin-accent-soft);
}

/* Full motion: buttons give a little under the press. */
html[data-motion='full'] .icon-btn:active,
html[data-motion='full'] .attach-btn:active,
html[data-motion='full'] .submit-btn:active:not(:disabled) {
  transform: scale(0.94);
}

.banner {
  position: relative;
  z-index: 5;
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
  padding: 6px 14px;
  font-size: 12px;
  background: color-mix(in srgb, var(--warning) 11%, transparent);
  border-bottom: 1px solid color-mix(in srgb, var(--warning) 25%, transparent);
  color: var(--warning);
}

.banner button {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  padding: 2px 9px;
  border-radius: 6px;
  border: 1px solid color-mix(in srgb, var(--warning) 40%, transparent);
  background: color-mix(in srgb, var(--warning) 14%, transparent);
  color: inherit;
  white-space: nowrap;
  flex-shrink: 0;
  font-size: 11.5px;
  cursor: pointer;
}

.chat-canvas {
  position: relative;
  z-index: 1;
  flex: 1;
  overflow-y: auto;
  scrollbar-gutter: stable;
  padding: 16px 14px 8px;
  min-height: 0;
  /* Edge fade (main.css .qc-edge-fade) at the top only: the sticky 回到最新 button
     sits at the bottom edge and must stay crisp. */
  --qc-edge-bottom: 0px;
}

.empty-state {
  width: 100%;
  max-width: 100%;
  margin: 2px 0 0;
}

/* What the preset is for: the empty chat's first line, under the title. */
.empty-lead {
  margin: 0 0 18px;
  font-size: 13px;
  line-height: 1.55;
  color: var(--text-secondary);
}

/* Switching presets (full motion): the new content slides in from the side of its rail
   button. A short way, within the canvas's bottom padding, so it never scrolls it. */
html[data-motion='full'] .qc-slide-down,
html[data-motion='full'] .qc-slide-up {
  animation:
    qcFadeIn var(--dur-base) ease-out backwards,
    slideAcross var(--dur-spring) var(--spring) backwards;
}

.qc-slide-down {
  --slide-from: 8px;
}

.qc-slide-up {
  --slide-from: -8px;
}

@keyframes slideAcross {
  from {
    transform: translateY(var(--slide-from));
  }
}

.command-section {
  display: flex;
  flex-direction: column;
  gap: 6px;
}

.section-label {
  font-size: 11px;
  font-weight: 600;
  color: var(--text-muted);
  /* In line with the lead line and the title. */
  padding: 0;
  letter-spacing: 0.03em;
}

.command-list {
  display: flex;
  flex-direction: column;
  gap: 2px;
}

.command-row {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  width: 100%;
  padding: 9px 10px;
  border-radius: 9px;
  border: 1px solid transparent;
  background: transparent;
  color: var(--text-secondary);
  text-align: left;
  font-size: 13px;
  cursor: pointer;
  transition: all var(--dur-fast) ease;
}

.command-row:hover {
  background: var(--bg-hover);
  border-color: var(--border-subtle);
  color: var(--text-primary);
}

.cmd-left {
  display: flex;
  align-items: center;
  gap: 10px;
  min-width: 0;
}

.cmd-text {
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.cmd-return {
  width: 20px;
  height: 20px;
  border-radius: 5px;
  background: var(--bg-kbd);
  border: 1px solid var(--border-subtle);
  display: inline-flex;
  align-items: center;
  justify-content: center;
  color: var(--text-muted);
  opacity: 0;
  transition: opacity var(--dur-fast) ease;
  flex-shrink: 0;
}

.command-row:hover .cmd-return {
  opacity: 1;
}

.jump-latest-wrap {
  position: sticky;
  bottom: 6px;
  height: 0;
  display: flex;
  justify-content: center;
  pointer-events: none;
}

.jump-latest {
  pointer-events: auto;
  transform: translateY(-100%);
  display: inline-flex;
  align-items: center;
  gap: 5px;
  height: 26px;
  padding: 0 11px;
  border-radius: 999px;
  border: 1px solid var(--border-strong);
  background: var(--bg-popover);
  box-shadow: var(--shadow-popover);
  color: var(--text-secondary);
  font: inherit;
  font-size: 11.5px;
  font-weight: 500;
  white-space: nowrap;
  flex-shrink: 0;
  cursor: pointer;
}

.jump-latest:hover {
  color: var(--skin-accent);
  border-color: var(--skin-accent);
}

.messages-list {
  display: flex;
  flex-direction: column;
  width: 100%;
  max-width: 100%;
  margin: 0;
}

.toast {
  position: absolute;
  bottom: 96px;
  left: 50%;
  transform: translateX(-50%);
  background: var(--bg-popover);
  border: 1px solid var(--border-strong);
  color: var(--text-primary);
  padding: 5px 13px;
  border-radius: 999px;
  font-size: 11.5px;
  box-shadow: var(--shadow-popover);
  /* above the settings backdrop (60) and teleported popovers (3000) */
  z-index: 4000;
}

.undo-toast {
  display: flex;
  align-items: center;
  gap: 8px;
  max-width: calc(100% - 28px);
  padding: 3px 4px 3px 13px;
  white-space: nowrap;
}
.undo-toast span {
  overflow: hidden;
  text-overflow: ellipsis;
}
.undo-btn {
  flex-shrink: 0;
  height: 22px;
  padding: 0 10px;
  border: none;
  border-radius: 999px;
  background: var(--skin-accent-soft);
  color: var(--skin-accent);
  font: inherit;
  font-weight: 600;
  white-space: nowrap;
  cursor: pointer;
  transition: background var(--dur-fast) ease;
}
.undo-btn:hover {
  background: var(--bg-active);
}

.fade-enter-active,
.fade-leave-active {
  transition: opacity var(--dur-base) ease;
}
.fade-enter-from,
.fade-leave-to {
  opacity: 0;
}

.composer-area {
  position: relative;
  z-index: 5;
  padding: 8px 14px 10px;
  flex-shrink: 0;
}

.slash-palette {
  position: absolute;
  bottom: calc(100% + 2px);
  left: 14px;
  right: 14px;
  max-height: 270px;
  overflow-y: auto;
  scrollbar-gutter: stable;
  display: flex;
  flex-direction: column;
  gap: 2px;
  padding: 5px;
  border-radius: 10px;
  background: var(--bg-popover);
  background-image: var(--grain);
  border: 1px solid var(--border-subtle);
  box-shadow: var(--shadow-popover), var(--specular);
  z-index: 25;
}

/* Laid out once, unseen, so the first real open is cheap (warmSlashPalette). */
.slash-palette.slash-warm {
  visibility: hidden;
  animation: none;
}

.slash-row {
  width: 100%;
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
  padding: 6px 9px;
  border-radius: 7px;
  border: none;
  background: transparent;
  color: var(--text-primary);
  text-align: left;
  cursor: pointer;
  transition: background var(--dur-fast) ease;
}

.slash-row:hover,
.slash-row.active {
  background: var(--bg-active);
}

/* Full motion: the active-row background is one .qc-glide (main.css). */
html[data-motion='full'] .slash-row:hover,
html[data-motion='full'] .slash-row.active {
  background: transparent;
}

.slash-left {
  display: flex;
  align-items: center;
  gap: 8px;
  font-size: 12px;
  min-width: 0;
  overflow: hidden;
}

.slash-icon.tool {
  background: color-mix(in srgb, var(--success) 14%, transparent);
  color: var(--success);
}

.slash-icon.plugin {
  background: color-mix(in srgb, var(--skin-accent-2) 16%, transparent);
  color: var(--skin-accent-2);
}

.slash-cmd {
  font-family: var(--font-mono);
  font-weight: 600;
  color: var(--skin-accent);
  flex-shrink: 0;
}

.slash-title {
  font-weight: 600;
  color: var(--text-primary);
  white-space: nowrap;
  flex-shrink: 0;
}

.slash-desc {
  color: var(--text-muted);
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

/* Muted text is too faint on the selected fill (DESIGN.md "Contrast"). */
.slash-row:hover .slash-desc,
.slash-row.active .slash-desc {
  color: var(--text-secondary);
}

.slash-row:hover .kbd,
.slash-row.active .kbd {
  color: var(--text-primary);
}

.instant-strip {
  display: flex;
  flex-direction: column;
  gap: 5px;
  margin-bottom: 7px;
}

.instant-card {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
  padding: 6px 10px;
  border-radius: 9px;
  background: var(--bg-surface);
  border: 1px solid var(--border-strong);
  box-shadow: var(--specular);
}

.instant-left {
  display: flex;
  align-items: center;
  gap: 8px;
  min-width: 0;
}

.instant-badge {
  font-size: 10.5px;
  font-weight: 600;
  padding: 2px 7px;
  border-radius: 999px;
  background: color-mix(in srgb, var(--success) 15%, transparent);
  color: var(--success);
  white-space: nowrap;
  flex-shrink: 0;
}

.instant-badge.web {
  background: var(--skin-accent-soft);
  color: var(--skin-accent);
}

.instant-swatch {
  width: 14px;
  height: 14px;
  border-radius: 4px;
  border: 1px solid var(--border-strong);
  flex-shrink: 0;
}

.instant-text {
  display: flex;
  flex-direction: column;
  min-width: 0;
  line-height: 1.3;
}

.instant-title {
  font-family: var(--font-mono);
  font-size: 12px;
  font-weight: 600;
  color: var(--text-primary);
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.instant-sub {
  font-size: 10.5px;
  color: var(--text-muted);
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.instant-actions {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  flex-shrink: 0;
}

.quote-strip {
  display: flex;
  align-items: flex-start;
  gap: 6px;
  margin-bottom: 7px;
  padding: 0 2px;
}

.quote-strip .qc-quote {
  flex: 1;
}

.quote-remove {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 22px;
  height: 22px;
  flex-shrink: 0;
  border: none;
  border-radius: 6px;
  background: transparent;
  color: var(--text-muted);
  cursor: pointer;
}

.quote-remove:hover {
  background: var(--bg-hover);
  color: var(--text-primary);
}

.attach-strip {
  display: flex;
  align-items: center;
  gap: 8px;
  margin-bottom: 7px;
  padding: 0 2px;
}

.attach-item {
  position: relative;
  width: 54px;
  height: 54px;
  border-radius: 9px;
  overflow: hidden;
  border: 1px solid var(--border-strong);
  background: var(--bg-surface);
}

.image-lightbox {
  z-index: 1000;
  padding: 28px;
  background: var(--scrim-deep);
  cursor: zoom-out;
}

.image-lightbox img {
  max-width: 100%;
  max-height: 100%;
  object-fit: contain;
  border-radius: 10px;
  box-shadow: var(--shadow-modal);
  cursor: default;
}

.lightbox-close {
  position: absolute;
  top: 12px;
  right: 12px;
  width: 30px;
  height: 30px;
  display: flex;
  align-items: center;
  justify-content: center;
  border: none;
  border-radius: 50%;
  background: color-mix(in srgb, var(--on-scrim) 14%, transparent);
  color: var(--on-scrim);
  cursor: pointer;
}

.lightbox-close:hover {
  background: color-mix(in srgb, var(--on-scrim) 26%, transparent);
}

.attach-item.file {
  width: auto;
  min-width: 150px;
  max-width: 220px;
  display: flex;
  align-items: center;
  gap: 8px;
  padding: 0 26px 0 9px;
}

.attach-file-icon {
  width: 30px;
  height: 30px;
  border-radius: 7px;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  flex-shrink: 0;
  background: var(--skin-accent-soft);
  color: var(--skin-accent);
}

.attach-file-text {
  display: flex;
  flex-direction: column;
  min-width: 0;
  line-height: 1.3;
}

.attach-file-name {
  font-size: 11.5px;
  font-weight: 600;
  color: var(--text-primary);
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}

.attach-file-meta {
  font-size: 10.5px;
  color: var(--text-muted);
  white-space: nowrap;
}

.attach-item img {
  cursor: zoom-in;
  width: 100%;
  height: 100%;
  object-fit: cover;
  display: block;
}

.attach-remove {
  position: absolute;
  top: 3px;
  right: 3px;
  width: 16px;
  height: 16px;
  border-radius: 50%;
  border: none;
  background: var(--scrim-deep);
  color: var(--on-scrim);
  display: flex;
  align-items: center;
  justify-content: center;
  cursor: pointer;
}

/* Two rows, like the composers of Claude and Gemini: the text on top, and under it a
   tool row with what goes along with the message (attachments, search, 操作電腦, the
   model) on the left and send / stop on the right. */
.composer-box {
  position: relative;
  display: flex;
  flex-direction: column;
  align-items: stretch;
  gap: 6px;
  /* Lit edge (main.css MATERIAL): fill and border colour as layers under a clear border;
     focus paints a real border colour over them. */
  border: 1px solid transparent;
  background:
    var(--grain) padding-box,
    linear-gradient(var(--bg-surface), var(--bg-surface)) padding-box,
    var(--lit) border-box,
    linear-gradient(var(--border-strong), var(--border-strong)) border-box;
  box-shadow: var(--specular), var(--shadow-lift);
  border-radius: 14px;
  padding: 11px 8px 7px;
  transition: border-color var(--dur-fast) ease, box-shadow var(--dur-fast) ease;
}

.composer-tools {
  display: flex;
  align-items: center;
  gap: 2px;
  min-width: 0;
}

/* Pushes the model and send / stop to the right; the model name gives way first. */
.composer-tools-gap {
  flex: 1 1 auto;
  min-width: 6px;
}

/* Full motion: while the active preset generates, a fine line of plain accent runs round
   the border, swelling out of it and sinking back at both ends: the same light as on the
   selection toolbar (selection_tooltip.py beam_strength), no glow and no bright head.
   When the reply is done the ring fills ahead of the light and fades, and a sheen
   crosses the composer once (.composer-sheen). The pseudo-element exists only in those
   states, so an idle composer costs nothing. */
.composer-box::after {
  content: '';
  display: none;
  position: absolute;
  inset: -1px;
  padding: 1.5px;
  border-radius: inherit;
  -webkit-mask:
    linear-gradient(#000 0 0) content-box,
    linear-gradient(#000 0 0);
  -webkit-mask-composite: xor;
  mask-composite: exclude;
  pointer-events: none;
}

/* Full accent at 0turn, sinking to nothing over the next 0.084 and back over the 0.336
   behind it (smoothstep, 42% of the lap in all). */
.composer-box::after {
  --beam: conic-gradient(
    from var(--qc-angle),
    var(--skin-accent) 0turn,
    color-mix(in srgb, var(--skin-accent) 84%, transparent) 0.021turn,
    color-mix(in srgb, var(--skin-accent) 50%, transparent) 0.042turn,
    color-mix(in srgb, var(--skin-accent) 16%, transparent) 0.063turn,
    transparent 0.084turn 0.664turn,
    color-mix(in srgb, var(--skin-accent) 16%, transparent) 0.748turn,
    color-mix(in srgb, var(--skin-accent) 50%, transparent) 0.832turn,
    color-mix(in srgb, var(--skin-accent) 84%, transparent) 0.916turn,
    var(--skin-accent) 1turn
  );
  background: var(--beam);
}

html[data-motion='full'] .composer-box.generating::after {
  display: block;
  animation:
    composerFlow 2.6s linear infinite,
    composerFadeIn var(--dur-slow) ease-out;
}

/* The same light under a solid arc that grows ahead of its brightest point (--qc-fill). */
html[data-motion='full'] .composer-box.just-done:not(.generating)::after {
  display: block;
  background:
    conic-gradient(from var(--qc-angle), var(--skin-accent) var(--qc-fill), transparent var(--qc-fill)),
    var(--beam);
  animation:
    composerFlow 2.6s linear infinite,
    composerFill 0.42s ease-out forwards,
    composerFadeOut 0.45s ease-out 0.42s forwards;
}

/* The sheen is a soft band that slides across once, by transform inside the composer's
   clip: the compositor moves it, so the composer is never repainted for it. It exists
   only while .just-done (v-if). */
.composer-sheen {
  display: none;
  position: absolute;
  inset: 0;
  border-radius: inherit;
  overflow: hidden;
  pointer-events: none;
}

.composer-sheen::after {
  content: '';
  position: absolute;
  top: 0;
  bottom: 0;
  left: 0;
  width: 45%;
  background: linear-gradient(
    100deg,
    transparent,
    color-mix(in srgb, var(--sheen) 14%, transparent) 50%,
    transparent
  );
  transform: translateX(-110%);
}

html[data-motion='full'] .composer-sheen {
  display: block;
}

html[data-motion='full'] .composer-sheen::after {
  animation: composerSheen 0.7s ease-in-out 0.12s both;
}

@keyframes composerFlow {
  to {
    --qc-angle: 1turn;
  }
}

@keyframes composerFadeIn {
  from {
    opacity: 0;
  }
}

@keyframes composerFadeOut {
  to {
    opacity: 0;
  }
}

@keyframes composerFill {
  from {
    --qc-fill: 0turn;
  }
  to {
    --qc-fill: 1turn;
  }
}

@keyframes composerSheen {
  from {
    transform: translateX(-110%);
  }
  to {
    transform: translateX(260%);
  }
}

.composer-box:focus-within {
  border-color: var(--skin-composer-focus);
  box-shadow: 0 0 0 3px var(--skin-composer-ring), var(--specular), var(--shadow-lift);
}

.attach-btn {
  width: 28px;
  height: 28px;
  border-radius: 7px;
  border: none;
  background: transparent;
  color: var(--text-muted);
  display: inline-flex;
  align-items: center;
  justify-content: center;
  cursor: pointer;
  flex-shrink: 0;
  transition: all var(--dur-fast) ease;
}

.attach-btn:hover {
  background: var(--bg-hover);
  color: var(--text-primary);
}

/* 操作電腦 once on: one button with the work folder, styled like the model selector but
   tinted, that opens .computer-menu above it. */
.computer-anchor {
  position: relative;
  display: inline-flex;
  min-width: 0;
}

.computer-pill {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  height: 28px;
  min-width: 0;
  max-width: 170px;
  margin: 0 2px;
  padding: 0 7px 0 8px;
  border: none;
  border-radius: 8px;
  background: var(--skin-accent-soft);
  color: var(--skin-accent);
  font-family: inherit;
  font-size: 12px;
  font-weight: 500;
  white-space: nowrap;
  flex-shrink: 1;
  cursor: pointer;
  transition: background var(--dur-fast) ease, color var(--dur-fast) ease;
}

.computer-pill svg {
  flex-shrink: 0;
}

.computer-pill .folder-name {
  min-width: 0;
  overflow: hidden;
  text-overflow: ellipsis;
  color: var(--text-primary);
}

.computer-pill-chevron {
  opacity: 0.7;
  transition: transform var(--dur-fast) ease;
}

.computer-pill.open .computer-pill-chevron {
  transform: rotate(180deg);
}

.computer-pill:hover:not(:disabled),
.computer-pill.open {
  background: color-mix(in srgb, var(--skin-accent-soft), var(--skin-accent) 10%);
}

.computer-pill:disabled {
  opacity: 0.45;
  cursor: default;
}

.computer-menu {
  --pop-origin: bottom left;
  position: absolute;
  left: 0;
  bottom: calc(100% + 10px);
  z-index: 30;
  width: max-content;
  min-width: 220px;
  max-width: min(320px, calc(100vw - 40px));
  padding: 5px;
  border-radius: 11px;
  background: var(--bg-popover);
  background-image: var(--grain);
  box-shadow: var(--shadow-popover), var(--specular);
}

.computer-menu-head {
  display: flex;
  align-items: flex-start;
  gap: 8px;
  padding: 7px 8px 9px;
  margin-bottom: 4px;
  border-bottom: 1px solid var(--border-subtle);
  color: var(--skin-accent);
}

.computer-menu-head svg {
  flex-shrink: 0;
  margin-top: 1px;
}

.computer-menu-folder {
  display: flex;
  flex-direction: column;
  gap: 2px;
  min-width: 0;
}

.computer-menu-name {
  font-size: 12.5px;
  font-weight: 600;
  color: var(--text-primary);
}

.computer-menu-path {
  font-family: var(--font-mono);
  font-size: 10.5px;
  color: var(--text-muted);
  overflow-wrap: anywhere;
}

.computer-menu-item {
  display: flex;
  align-items: center;
  gap: 8px;
  width: 100%;
  height: 30px;
  padding: 0 8px;
  border: none;
  border-radius: 7px;
  background: transparent;
  color: var(--text-secondary);
  font-family: inherit;
  font-size: 12.5px;
  white-space: nowrap;
  text-align: left;
  cursor: pointer;
}

.computer-menu-item:hover {
  background: var(--bg-hover);
  color: var(--text-primary);
}

.computer-menu-keys {
  display: inline-flex;
  gap: 3px;
  margin-left: auto;
  padding-left: 12px;
}

/* A narrow window keeps the icon and the arrow; the menu still names the folder. */
@media (max-width: 450px) {
  .computer-pill .folder-name {
    display: none;
  }
}

.search-btn.on {
  color: var(--skin-accent);
  background: var(--skin-accent-soft);
}

.search-btn.on:hover {
  color: var(--skin-accent);
}

/* The installed Claude Code cannot search (its title says why). */
.search-btn.muted {
  opacity: 0.5;
}

/* While a reply runs: the switch keeps its look but cannot change. */
.search-btn:disabled {
  opacity: 0.45;
  cursor: default;
}

.search-btn:disabled:not(.on) {
  background: transparent;
  color: var(--text-muted);
}

.composer-box textarea {
  width: 100%;
  background: transparent;
  border: none;
  outline: none;
  resize: none;
  /* Lines the text up over the ＋ below it. */
  padding: 0 6px;
  margin: 0;
  height: 22px;
  font-size: 14px;
  line-height: 22px;
  max-height: 136px;
  color: var(--text-primary);
  overflow-y: auto;
  scrollbar-gutter: stable;
}

.composer-box textarea::placeholder {
  color: var(--text-muted);
}

/* An empty box is one line: a placeholder longer than the box ends in an ellipsis
   instead of wrapping into a scrolled second line. */
.composer-box textarea:placeholder-shown {
  overflow: hidden;
  white-space: nowrap;
  text-overflow: ellipsis;
}

/* Send flight: no placeholder under the departing text, then it fades back in. */
.composer-box.qc-sent textarea::placeholder {
  color: transparent;
}

html[data-motion='full'] .composer-box textarea::placeholder {
  transition: color var(--dur-slow) ease-out;
}

.submit-btn {
  width: 30px;
  height: 30px;
  margin-left: 4px;
  border-radius: 50%;
  border: none;
  background: var(--skin-accent);
  color: var(--skin-accent-fg);
  display: inline-flex;
  align-items: center;
  justify-content: center;
  cursor: pointer;
  flex-shrink: 0;
  transition: all var(--dur-fast) ease;
}

.submit-btn:hover:not(:disabled) {
  filter: brightness(1.08);
}

/* Empty: the circle stays, quietly, so the send key is always where it will be. */
.submit-btn:disabled {
  background: var(--bg-hover);
  color: var(--text-muted);
  box-shadow: inset 0 0 0 1px var(--border-subtle);
  cursor: not-allowed;
}

.submit-btn.stop {
  position: relative;
  border-radius: 50%;
  background: var(--bg-elevated);
  border: 1px solid var(--border-subtle);
  color: var(--text-primary);
}

.stop-ring {
  position: absolute;
  inset: -1px;
  border-radius: 50%;
  border: 1.5px solid transparent;
  border-top-color: var(--skin-accent);
  border-right-color: var(--skin-accent-soft);
  animation: qc-spin 0.9s linear infinite;
  pointer-events: none;
}

.stop-glyph {
  width: 8px;
  height: 8px;
  border-radius: 2px;
  background: var(--text-secondary);
  transition: background var(--dur-fast) ease, transform var(--dur-fast) ease;
}

.submit-btn.stop:hover {
  background: var(--bg-active);
  border-color: var(--border-strong);
}

.submit-btn.stop:hover .stop-glyph {
  background: var(--text-primary);
  transform: scale(0.92);
}

/* Bottom Action Bar */
.action-bar {
  container-type: inline-size;
  container-name: actionbar;
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  height: 34px;
  padding: 0 13px;
  background: var(--bg-surface);
  border-top: 1px solid var(--border-subtle);
  font-size: 11.5px;
  color: var(--text-muted);
  user-select: none;
  white-space: nowrap;
  overflow: hidden;
  flex-shrink: 0;
}

html[data-glass] .action-bar {
  background: color-mix(in srgb, var(--bg-surface) 86%, transparent);
}

.bar-left,
.bar-right {
  display: flex;
  align-items: center;
  gap: 7px;
  white-space: nowrap;
}

.bar-left {
  min-width: 0;
  flex-shrink: 1;
  /* A longer custom hotkey than the breakpoints were measured with is cut at this
     edge rather than drawn under the hints. */
  overflow: hidden;
}

.bar-right {
  flex-shrink: 0;
}

.status-dot {
  width: 6px;
  height: 6px;
  border-radius: 50%;
  background: var(--success);
  flex-shrink: 0;
}

.status-dot.busy {
  background: var(--skin-accent);
  animation: pulseBusy 1s infinite;
}

.bar-label {
  font-weight: 500;
  color: var(--text-secondary);
  white-space: nowrap;
  flex-shrink: 0;
}

.hotkey-readout {
  display: inline-flex;
  align-items: center;
  gap: 3px;
  white-space: nowrap;
  flex-shrink: 0;
}

.action-hint {
  display: inline-flex;
  align-items: center;
  gap: 3px;
  white-space: nowrap;
  flex-shrink: 0;
}

/* The keycaps of a hint light up when its shortcut is pressed (see flashHint). */
html[data-motion='full'] .action-hint.flash .kbd {
  animation: kbdPress 0.45s var(--ease-out);
}

html[data-motion='reduced'] .action-hint.flash .kbd {
  animation: kbdLight 0.45s ease-out;
}

@keyframes kbdPress {
  from {
    background: var(--skin-accent-soft);
    border-color: var(--skin-accent);
    color: var(--skin-accent);
    transform: translateY(1px);
  }
}

@keyframes kbdLight {
  from {
    background: var(--skin-accent-soft);
    border-color: var(--skin-accent);
    color: var(--skin-accent);
  }
}

/* The status bar's shortcuts are buttons too: a click does what the keys do. */
.bar-action {
  height: 22px;
  padding: 0 4px;
  border: none;
  border-radius: 6px;
  background: transparent;
  color: inherit;
  font: inherit;
  cursor: pointer;
}

.bar-action:hover {
  background: var(--bg-hover);
  color: var(--text-primary);
}

.bar-sep {
  width: 1px;
  height: 11px;
  background: var(--border-subtle);
  flex-shrink: 0;
}

/* Each hint goes before the bar runs out of room. Measured with the default hotkey
   (Alt + Space) and the longest status (預熱快取中…), the left side needs 165px and
   the right 527px with every hint, so the bar's content box (what a container query
   measures: its width less the 13px padding on each side) needs 700px, then 556px
   without 朗讀 and 457px without 清空; the default 740px window still shows them all.
   The old breakpoints (650 / 540 / 450) let the right side, which overflows toward its
   start, draw over the hotkey keycaps just above each of them. The @media copies are
   the same widths plus the padding. */
@container actionbar (max-width: 710px) {
  .hint-speak,
  .sep-speak {
    display: none;
  }
}

@container actionbar (max-width: 566px) {
  .hint-clear,
  .sep-clear {
    display: none;
  }
}

@container actionbar (max-width: 467px) {
  .hint-copy,
  .sep-copy {
    display: none;
  }
}

@container actionbar (max-width: 360px) {
  .hotkey-readout,
  .shortcuts-btn-label {
    display: none;
  }
}

@media (max-width: 736px) {
  .hint-speak,
  .sep-speak {
    display: none;
  }
}

@media (max-width: 592px) {
  .hint-clear,
  .sep-clear {
    display: none;
  }
}

@media (max-width: 493px) {
  .hint-copy,
  .sep-copy {
    display: none;
  }
}

/* Responsive topbar protection down to minimum layout width (520px) */
@container topbar (max-width: 600px) {
  .zoom-btn {
    display: none;
  }

  .zoom-readout {
    border-left: none;
    border-right: none;
    padding: 0 6px;
  }
}

@container topbar (max-width: 535px) {
  .topbar {
    gap: 5px;
    padding: 0 8px 0 14px;
  }

  .divider-v {
    margin: 0 1px;
  }
}

/* Frameless 8-Direction Resize Handles */
.win-resize-handle {
  position: fixed;
  z-index: 9500;
  background: transparent;
  -webkit-app-region: no-drag;
}

.win-resize-handle.edge-n {
  top: 0;
  left: 10px;
  right: 10px;
  height: 5px;
  cursor: ns-resize;
}

.win-resize-handle.edge-s {
  bottom: 0;
  left: 10px;
  right: 10px;
  height: 5px;
  cursor: ns-resize;
}

.win-resize-handle.edge-w {
  left: 0;
  top: 10px;
  bottom: 10px;
  width: 5px;
  cursor: ew-resize;
}

.win-resize-handle.edge-e {
  right: 0;
  top: 10px;
  bottom: 10px;
  width: 5px;
  cursor: ew-resize;
}

.win-resize-handle.edge-nw {
  top: 0;
  left: 0;
  width: 10px;
  height: 10px;
  z-index: 9501;
  cursor: nwse-resize;
}

.win-resize-handle.edge-ne {
  top: 0;
  right: 0;
  width: 10px;
  height: 10px;
  z-index: 9501;
  cursor: nesw-resize;
}

.win-resize-handle.edge-sw {
  bottom: 0;
  left: 0;
  width: 10px;
  height: 10px;
  z-index: 9501;
  cursor: nesw-resize;
}

.win-resize-handle.edge-se {
  bottom: 0;
  right: 0;
  width: 10px;
  height: 10px;
  z-index: 9501;
  cursor: nwse-resize;
}

@media (max-width: 360px) {
  .hotkey-readout {
    display: none;
  }
}
</style>
