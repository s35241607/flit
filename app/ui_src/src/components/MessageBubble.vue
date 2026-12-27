<script setup lang="ts">
import { computed, onMounted, onUnmounted, ref, watch } from 'vue'
import {
  Copy,
  Check,
  AlertCircle,
  Volume2,
  Square,
  Loader2,
  ClipboardPaste,
  RotateCcw,
  Pencil,
  ChevronDown,
  ChevronUp,
  FileAudio,
  FileCode2,
  FileText,
  FileVideo,
} from 'lucide-vue-next'
import { formatBytes } from '../composables/useImageAttachments'
import PresetIcon from './PresetIcon.vue'
import RollingNumber from './RollingNumber.vue'
import ToolResultCard from './ToolResultCard.vue'
import ReplyMarkdown from './ReplyMarkdown.vue'
import ReplySteps from './ReplySteps.vue'
import ApprovalCard from './ApprovalCard.vue'
import WordCard from './WordCard.vue'
import type { ChatMessage } from '../types'
import { incompleteNote } from '../utils/incomplete'
import { renderMarkdown, CHECK_ICON } from '../utils/markdown'
import { chartControl, toggleChart } from '../utils/replyChart'
import { codeExtension, codeFileText, toggleFold } from '../utils/codeBlock'
import {
  beginColumnDrag,
  beginColumnResize,
  clearFilter,
  filterTable,
  moveColumn,
  resetColumnWidths,
  shownRows,
  sortTable,
  tableIn,
  toCsv,
  toMarkdownTable,
  toTsv,
} from '../utils/replyTable'
import { flyFromComposer, takeArrival } from '../utils/sendFlight'
import { parseTranslation, parseWord, withTerm } from '../utils/translationParser'
import { loadingKey, playingKey, toggleSpeak } from '../utils/tts'
import { searchActivityLabel } from '../utils/webSearch'
import { replyParts, stepLive, type StepItem } from '../utils/replySteps'
import { flashCopied, useCopied } from '../composables/useCopied'
import { splitQuote } from '../utils/quote'
import { fullMotion, zoomOf } from '../utils/dom'

const props = defineProps<{
  message: ChatMessage
  presetId: string
  presetName: string
  presetIcon: string
  presetAccent: string
  canPasteBack?: boolean
  /** Latest reply in the conversation: offers 重新生成 / 重試. */
  canRegenerate?: boolean
  /** User message whose request can be edited and resent. */
  canEdit?: boolean
  /** A word in a translation can be looked up now (no reply is being written). */
  canLookup?: boolean
  /** User message answered by a translation card: its own text can be read aloud. */
  speakSource?: boolean
  /** The conversation's oldest approval card still waiting (keyboard shortcuts answer it). */
  firstApprovalId?: string
}>()

const emit = defineEmits<{
  (e: 'copy', text: string): void
  (e: 'paste-back', text: string): void
  (e: 'preview-image', src: string): void
  (e: 'regenerate', messageId: string): void
  (e: 'edit', messageId: string): void
  (e: 'lookup', word: string): void
  (e: 'open-url', url: string): void
  (e: 'save-table', csv: string): void
  (e: 'save-code', text: string, ext: string): void
  (e: 'stop'): void
  (e: 'resolve-approval', interruptId: string, approved: boolean): void
  (e: 'approval-remember', interruptId: string, checked: boolean): void
}>()

const { copied: copiedKey, mark: markCopied } = useCopied<string>()

// Send flight (utils/sendFlight.ts): a message just sent from the composer hides its
// bubble while a copy flies in from the composer; its reply rises in after it.
const arrival = takeArrival(props.message.id)
const flying = ref(arrival?.kind === 'fly')
const following = ref(arrival?.kind === 'follow')
const pillRef = ref<HTMLElement | null>(null)
const userTextRef = ref<HTMLElement | null>(null)
// 引用追問: the passage the question is about is shown above it.
const userParts = computed(() => splitQuote(props.message.content || ''))

// Dropped once played, or a later change of the motion level would play it again.
function endArrival(e: AnimationEvent) {
  if (e.target === e.currentTarget && e.animationName.startsWith('replyRise')) {
    following.value = false
  }
}

let flyFrame = 0
let flyFallback = 0
let cancelFly: (() => void) | null = null

onMounted(() => {
  if (arrival?.kind !== 'fly') return
  // A page that runs no frames (an occluded window) would keep the bubble hidden: after
  // a moment it is shown without the flight.
  flyFallback = window.setTimeout(() => {
    cancelAnimationFrame(flyFrame)
    flying.value = false
  }, 200)
  // After the chat has scrolled to the new bubble, before the first frame shows it.
  flyFrame = requestAnimationFrame(() => {
    window.clearTimeout(flyFallback)
    if (!pillRef.value || !userTextRef.value || !fullMotion()) {
      flying.value = false
      return
    }
    cancelFly = flyFromComposer(pillRef.value, userTextRef.value, arrival.from, () => {
      cancelFly = null
      flying.value = false
    })
  })
})

onUnmounted(() => {
  window.clearTimeout(flyFallback)
  cancelAnimationFrame(flyFrame)
  cancelFly?.()
  cancelFly = null
})

// Long pasted user messages fold to a few lines until expanded.
const USER_FOLD_LINES = 8
const userExpanded = ref(false)
const userFoldable = computed(() => {
  if (props.message.role !== 'user') return false
  const text = userParts.value.question
  return text.split('\n').length > USER_FOLD_LINES || text.length > 600
})

// Elapsed seconds while waiting for the first token, like the floating toolbar.
const now = ref(Date.now())
let tickTimer: number | undefined
const waiting = computed(
  () => props.message.role === 'assistant' && !!props.message.streaming && !props.message.content
)
watch(
  waiting,
  (on) => {
    window.clearInterval(tickTimer)
    tickTimer = undefined
    if (on) {
      now.value = Date.now()
      tickTimer = window.setInterval(() => (now.value = Date.now()), 100)
    }
  },
  { immediate: true }
)
onUnmounted(() => window.clearInterval(tickTimer))
const waitSeconds = computed(() =>
  Math.max(0, (now.value - props.message.timestamp) / 1000).toFixed(1)
)

// No new output for a minute: say so and offer 停止 (the host aborts at 5 minutes).
const STALL_AFTER_MS = 60_000
const lastChangeAt = ref(Date.now())
const stallNow = ref(Date.now())
let stallTimer: number | undefined
watch(
  // A search step or a tool call is progress too, though no text arrives meanwhile.
  [() => props.message.content, () => props.message.activity, () => props.message.tools, () => props.message.approvals],
  () => (lastChangeAt.value = Date.now())
)

const waitingForUser = computed(() => Boolean(props.message.streaming && props.message.approvals?.length))

// The reply as text runs with its steps (searches, tool calls) between them, where they
// happened (utils/replySteps.ts; DESIGN.md "Reply Steps").
const parts = computed(() => (props.message.role === 'assistant' ? replyParts(props.message) : []))
const allSteps = computed<StepItem[]>(() =>
  parts.value.flatMap((p) => (p.type === 'steps' ? p.items : []))
)
const endsWithSteps = computed(() => parts.value[parts.value.length - 1]?.type === 'steps')

/** What the reply is doing while nothing shows it: 思考中 before anything came, or after
 *  its last steps finished and before its text goes on. A step under way shows itself. */
const pendingLabel = computed(() => {
  if (!props.message.streaming) return ''
  const last = parts.value[parts.value.length - 1]
  if (!last) return '思考中'
  if (last.type !== 'steps' || last.items.some(stepLive)) return ''
  const activity = props.message.activity
  return activity && activity.status !== 'searching' ? searchActivityLabel(activity) : '思考中'
})
watch(
  () => props.message.role === 'assistant' && !!props.message.streaming,
  (on) => {
    window.clearInterval(stallTimer)
    stallTimer = undefined
    if (on) {
      lastChangeAt.value = Date.now()
      stallTimer = window.setInterval(() => (stallNow.value = Date.now()), 1000)
    }
  },
  { immediate: true }
)
onUnmounted(() => window.clearInterval(stallTimer))
const stalledSeconds = computed(() => {
  // Waiting for the user's answer is not a stall (the card says when it expires).
  if (!props.message.streaming || waitingForUser.value) return 0
  const idle = stallNow.value - lastChangeAt.value
  return idle >= STALL_AFTER_MS ? Math.floor(idle / 1000) : 0
})

function formatTokens(n: number): string {
  return n >= 10000 ? `${(n / 1000).toFixed(1)}k` : n.toLocaleString('en-US')
}

const isTranslatePreset = computed(() => props.presetId === 'translate')

const parsed = computed(() => {
  if (props.message.role !== 'assistant' || props.message.error) return null
  // Only a dictionary entry takes its shape while it is written: its rows fill in.
  // With its translation already there it is a card from the start.
  const { content, quick, streaming } = props.message
  if (streaming && !quick && !parseWord(content)) return null
  const res = parseTranslation(streaming && quick ? withTerm(content, quick, true) : content)
  return res.structured ? res : null
})

// Edge light (full motion): a light on the card's border that follows the pointer. Only
// the light moves (transform) inside a ring mask that is drawn once; coalesced to 1 rAF.
const edgeSpotRef = ref<HTMLElement | null>(null)
let edgeFrame = 0
let edgeCard: HTMLElement | null = null
let edgeClientX = 0
let edgeClientY = 0

function moveEdgeLight(e: PointerEvent) {
  if (!edgeSpotRef.value || e.pointerType === 'touch' || !fullMotion()) return
  edgeCard = e.currentTarget as HTMLElement
  edgeClientX = e.clientX
  edgeClientY = e.clientY
  if (edgeFrame) return
  edgeFrame = requestAnimationFrame(() => {
    edgeFrame = 0
    const spot = edgeSpotRef.value
    const card = edgeCard
    if (!spot || !card) return
    const r = card.getBoundingClientRect()
    const z = zoomOf(card, r)
    spot.style.transform = `translate(${(edgeClientX - r.left) / z}px, ${(edgeClientY - r.top) / z}px)`
  })
}
onUnmounted(() => cancelAnimationFrame(edgeFrame))

// A reply already finished when this bubble was shown (reopened from 對話紀錄, switched
// back to): its long code blocks start folded. One streamed in front of the user stays
// open (DESIGN.md "Code Blocks").
const settledAtMount = !props.message.streaming

function tableAction(btn: HTMLButtonElement) {
  // A chart only in a finished reply: its text would shift the ink offsets of one still
  // streaming (the button is hidden then too).
  if (btn.dataset.tableAct === 'chart') {
    if (!props.message.streaming) toggleChart(btn)
    return
  }
  if (btn.dataset.tableAct === 'clear') {
    const wrap = btn.closest('.md-table')
    if (wrap) clearFilter(wrap)
    return
  }
  const table = tableIn(btn)
  if (!table) return
  const rows = shownRows(table)
  const act = btn.dataset.tableAct
  if (act === 'csv') {
    emit('save-table', toCsv(rows))
    return
  }
  emit('copy', act === 'markdown' ? toMarkdownTable(rows) : toTsv(rows))
  flashCopied(btn, act === 'markdown'
    ? `${CHECK_ICON}<span class="act-label">MD</span>`
    : `${CHECK_ICON}<span class="act-label">複製</span>`)
}

function handleMarkdownInput(event: Event) {
  const input = event.target as HTMLElement | null
  if (input instanceof HTMLInputElement && input.classList.contains('md-table-q')) filterTable(input)
}

// A press on a table header drags its column, on a header's edge sizes it.
function handleMarkdownPointerdown(event: PointerEvent) {
  const target = event.target as HTMLElement | null
  if (!target || event.button !== 0) return
  const handle = target.closest('.md-table:not(.writing) .md-col-resize') as HTMLElement | null
  if (handle) {
    beginColumnResize(event, handle)
    return
  }
  if (target.closest('a[href]')) return
  const th = target.closest('.md-table:not(.writing) th') as HTMLTableCellElement | null
  if (th) beginColumnDrag(event, th)
}

function handleMarkdownDblclick(event: MouseEvent) {
  const handle = (event.target as HTMLElement | null)?.closest('.md-col-resize')
  const table = handle?.closest('table')
  if (table) resetColumnWidths(table)
}

function handleMarkdownKeydown(event: KeyboardEvent) {
  const target = event.target as HTMLElement | null
  if (!target) return
  const th = target.matches('.md-table:not(.writing) th') ? (target as HTMLTableCellElement) : null
  // A focused header sorts like a button, and Alt + ← / → moves its column.
  if (th && (event.key === 'Enter' || event.key === ' ')) {
    event.preventDefault()
    sortTable(th)
    return
  }
  if (th && event.altKey && (event.key === 'ArrowLeft' || event.key === 'ArrowRight')) {
    event.preventDefault()
    const table = th.closest('table')
    const to = th.cellIndex + (event.key === 'ArrowLeft' ? -1 : 1)
    if (table && to >= 0 && to < th.parentElement!.children.length) {
      moveColumn(table, th.cellIndex, to)
      th.focus()
    }
    return
  }
  // Esc in a filter box clears it, then leaves it; it never reaches the window (which
  // would hide Flit).
  if (event.key === 'Escape' && target instanceof HTMLInputElement && target.classList.contains('md-table-q')) {
    event.stopPropagation()
    if (target.value) {
      target.value = ''
      filterTable(target)
    } else {
      target.blur()
    }
  }
}

const renderedNotesHtml = computed(() => {
  if (!parsed.value?.notes) return ''
  return renderMarkdown(parsed.value.notes)
})

const fallbackSpeakText = computed(() => {
  const firstLine = (props.message.content || '').split('\n').find((l) => l.trim()) || ''
  return firstLine.replace(/\([^)]*\)/g, '').trim()
})

function triggerCopy(key: string, text: string) {
  emit('copy', text)
  markCopied(key)
}

function handleCopyAllItems() {
  if (!parsed.value?.items.length) return
  const joined = parsed.value.items.map((i) => i.text).join(' / ')
  triggerCopy('all-items', joined)
}

function speakKey(slot: string, slow = false): string {
  return `${props.message.id}:${slot}:${slow ? 'slow' : 'norm'}`
}

function isSpeaking(slot: string, slow = false): boolean {
  return playingKey.value === speakKey(slot, slow)
}

function isLoadingSpeak(slot: string, slow = false): boolean {
  return loadingKey.value === speakKey(slot, slow)
}

function handleSpeak(slot: string, text: string, lang = '', slow = false) {
  toggleSpeak(speakKey(slot, slow), text, lang, slow)
}

function handleMarkdownClick(event: MouseEvent) {
  const target = event.target as HTMLElement | null
  if (!target) return
  // Links in model output never navigate the WebView itself: they go through the host's
  // http/https-only open_url (the renderer already turns other schemes into '#').
  const link = target.closest('a[href]') as HTMLAnchorElement | null
  if (link) {
    event.preventDefault()
    // Judged on the attribute as written: `href="#"` (a refused scheme) resolves to the
    // page's own address in `link.href`. What is opened is the resolved address, which
    // the browser has percent-encoded (no raw space or quote reaches the host).
    const rawHref = (link.getAttribute('href') || '').trim()
    if (/^https?:\/\//i.test(rawHref) && /^https?:\/\//i.test(link.href)) emit('open-url', link.href)
    return
  }
  // A reply table (utils/replyTable.ts): a header sorts (not when the press dragged its
  // column, nor on its edge, which sizes it), the bar's buttons copy, save or clear.
  if (target.closest('.md-col-resize')) return
  const th = target.closest('.md-table:not(.writing) th') as HTMLTableCellElement | null
  if (th) {
    if (!th.closest('table')?.dataset.dragged) sortTable(th)
    return
  }
  const act = target.closest('[data-table-act]') as HTMLButtonElement | null
  if (act) {
    tableAction(act)
    return
  }
  const chartBtn = target.closest('[data-chart-kind], [data-chart-series]') as HTMLElement | null
  if (chartBtn) {
    chartControl(chartBtn)
    return
  }
  // A code block (utils/codeBlock.ts): fold or unfold it, or save it as a file.
  const foldBtn = target.closest('.code-fold-btn')
  if (foldBtn) {
    const block = foldBtn.closest<HTMLElement>('.code-block')
    if (block) toggleFold(block)
    return
  }
  const saveBtn = target.closest('.code-save-btn') as HTMLButtonElement | null
  if (saveBtn) {
    const encoded = saveBtn.closest('.code-block')?.querySelector('.code-copy-btn')?.getAttribute('data-code') ?? ''
    try {
      const ext = codeExtension(saveBtn.dataset.ext ?? '')
      emit('save-code', codeFileText(decodeURIComponent(encoded), ext), ext)
    } catch {
      // ignore
    }
    return
  }
  const btn = target.closest('.code-copy-btn') as HTMLButtonElement | null
  if (!btn) return
  const encoded = btn.getAttribute('data-code') || ''
  try {
    const rawCode = decodeURIComponent(encoded)
    emit('copy', rawCode)
    flashCopied(btn, `${CHECK_ICON}<span class="act-label">複製</span>`)
  } catch {
    // ignore
  }
}
</script>

<template>
  <div
    class="msg-block"
    :class="[
      message.role,
      { 'qc-flying': flying, 'qc-follow': following, 'has-speak': speakSource && message.content },
    ]"
    :data-streaming="message.streaming ? '' : undefined"
    @animationend="endArrival"
  >
    <template v-if="message.role === 'user'">
      <div v-if="message.content" class="user-actions">
        <button
          v-if="canEdit"
          type="button"
          class="act-btn ghost icon-only"
          title="編輯並重送"
          @click="emit('edit', message.id)"
        >
          <Pencil :size="12" />
        </button>
        <button
          type="button"
          class="act-btn ghost icon-only"
          :class="{ copied: copiedKey === 'user' }"
          :title="copiedKey === 'user' ? '已複製' : '複製'"
          @click="triggerCopy('user', message.content)"
        >
          <Check v-if="copiedKey === 'user'" :size="12" />
          <Copy v-else :size="12" />
        </button>
      </div>
      <!-- The source of a translation is read aloud like the translation itself (the
           voice follows its script); always shown, as in a translator's source box. -->
      <div v-if="speakSource && message.content" class="user-speak">
        <button
          type="button"
          class="act-btn ghost icon-only"
          :class="{ active: isSpeaking('source') }"
          :title="isSpeaking('source') ? '停止朗讀' : '朗讀原文'"
          @click="handleSpeak('source', userParts.question)"
        >
          <Loader2 v-if="isLoadingSpeak('source')" :size="12" class="spin" />
          <Square v-else-if="isSpeaking('source')" :size="10" class="icon-w12" />
          <Volume2 v-else :size="12" />
        </button>
        <button
          type="button"
          class="act-btn ghost mono-tag"
          :class="{ active: isSpeaking('source', true) }"
          :title="isSpeaking('source', true) ? '停止朗讀' : '慢速朗讀'"
          @click="handleSpeak('source', userParts.question, '', true)"
        >
          <Loader2 v-if="isLoadingSpeak('source', true)" :size="12" class="spin" />
          <span v-else>0.75x</span>
        </button>
      </div>
      <div ref="pillRef" class="user-pill">
        <div v-if="message.actionLabel" class="user-action-tag">{{ message.actionLabel }}</div>
        <div v-if="message.images && message.images.length" class="user-images">
          <template v-for="img in message.images" :key="img.id">
            <img
              v-if="(img.kind ?? 'image') === 'image'"
              :src="img.dataUrl"
              :alt="img.name"
              class="user-thumb"
              title="放大檢視"
              @click="emit('preview-image', img.dataUrl)"
            />
            <span v-else class="user-file" :title="img.name">
              <FileAudio v-if="img.kind === 'audio'" :size="14" />
              <FileVideo v-else-if="img.kind === 'video'" :size="14" />
              <FileCode2 v-else-if="img.kind === 'text'" :size="14" />
              <FileText v-else :size="14" />
              <span class="user-file-name">{{ img.name }}</span>
              <span class="user-file-meta">{{ formatBytes(img.size) }}</span>
            </span>
          </template>
        </div>
        <div v-if="userParts.quote" class="qc-quote user-quote">{{ userParts.quote }}</div>
        <div
          v-if="message.content"
          ref="userTextRef"
          class="user-text"
          :class="{ folded: userFoldable && !userExpanded }"
        >{{ userParts.question }}</div>
        <button
          v-if="userFoldable"
          type="button"
          class="fold-toggle"
          @click="userExpanded = !userExpanded"
        >
          <ChevronUp v-if="userExpanded" :size="12" />
          <ChevronDown v-else :size="12" />
          <span class="label-w4">{{ userExpanded ? '收起' : '展開全文' }}</span>
        </button>
      </div>
    </template>

    <template v-else-if="message.toolResult">
      <ToolResultCard :result="message.toolResult" @copy="(t) => emit('copy', t)" />
    </template>

    <template v-else>
      <div class="assistant-card" @pointermove="moveEdgeLight">
        <span class="edge-light" aria-hidden="true"><span ref="edgeSpotRef" class="edge-light-spot" /></span>
        <div class="assistant-head">
          <div class="assistant-id">
            <span
              class="squircle-badge"
              :style="{
                color: presetAccent,
                background: presetAccent + '1a',
                borderColor: presetAccent + '38',
              }"
            >
              <PresetIcon :name="presetIcon" :size="12" :stroke-width="2" />
            </span>
            <span class="assistant-label">{{ presetName }}</span>
            <span v-if="message.durationSeconds" class="meta-time">
              {{ message.durationSeconds.toFixed(1) }}s
            </span>
            <span v-if="message.totalTokens" class="meta-time" title="Token 用量">
              {{ formatTokens(message.totalTokens) }} tokens
            </span>
          </div>

          <div
            v-if="!message.streaming && message.content && !message.error"
            class="head-actions"
            :class="{ visible: isTranslatePreset && !parsed }"
          >
            <!-- Fallback TTS button for untagged translate replies -->
            <button
              v-if="isTranslatePreset && !parsed && fallbackSpeakText"
              type="button"
              class="act-btn ghost"
              :class="{ active: isSpeaking('fallback') }"
              title="朗讀"
              @click="handleSpeak('fallback', fallbackSpeakText)"
            >
              <Loader2 v-if="isLoadingSpeak('fallback')" :size="12" class="spin" />
              <Square v-else-if="isSpeaking('fallback')" :size="10" class="icon-w12" />
              <Volume2 v-else :size="12" />
              <span>{{ isSpeaking('fallback') ? '停止' : '朗讀' }}</span>
            </button>

            <button
              v-if="parsed && parsed.items.length > 1"
              type="button"
              class="act-btn ghost"
              :class="{ copied: copiedKey === 'all-items' }"
              :title="copiedKey === 'all-items' ? '已複製' : '複製全部'"
              @click="handleCopyAllItems"
            >
              <Check v-if="copiedKey === 'all-items'" :size="12" />
              <Copy v-else :size="12" />
              <span>複製全部</span>
            </button>

            <button
              v-if="!parsed && canPasteBack"
              type="button"
              class="act-btn ghost"
              title="貼回 (Ctrl + Shift + V)"
              @click="emit('paste-back', message.content)"
            >
              <ClipboardPaste :size="12" />
              <span>貼回</span>
            </button>

            <button
              v-if="canRegenerate"
              type="button"
              class="act-btn ghost"
              title="重新生成"
              @click="emit('regenerate', message.id)"
            >
              <RotateCcw :size="12" />
              <span>重新生成</span>
            </button>

            <button
              v-if="!parsed"
              type="button"
              class="act-btn ghost"
              :class="{ copied: copiedKey === 'full' }"
              :title="copiedKey === 'full' ? '已複製' : '複製'"
              @click="triggerCopy('full', message.content)"
            >
              <Check v-if="copiedKey === 'full'" :size="12" />
              <Copy v-else :size="12" />
              <span>複製</span>
            </button>
          </div>
        </div>

        <div class="assistant-content">
          <!-- A failed reply: what it did before it failed, above the error. -->
          <ReplySteps v-if="message.error && allSteps.length" :items="allSteps" @open-url="emit('open-url', $event)" />

          <div v-if="message.error" class="error-box">
            <AlertCircle :size="14" class="error-icon" />
            <span class="error-text">{{ message.content }}</span>
            <button
              v-if="canRegenerate"
              type="button"
              class="act-btn error-retry"
              title="重新生成"
              @click="emit('regenerate', message.id)"
            >
              <RotateCcw :size="12" />
              <span>重試</span>
            </button>
          </div>

          <!-- Structured Translation Card View -->
          <div v-else-if="parsed" class="translation-view">
            <ReplySteps v-if="allSteps.length" :items="allSteps" @open-url="emit('open-url', $event)" />
            <WordCard
              v-if="parsed.word"
              :entry="parsed.word"
              :message-id="message.id"
              :can-paste-back="canPasteBack"
              :busy="!canLookup"
              :streaming="Boolean(message.streaming)"
              @copy="(t) => emit('copy', t)"
              @paste-back="(t) => emit('paste-back', t)"
              @lookup="(w) => emit('lookup', w)"
            />
            <!-- Main Sentence Block -->
            <div v-if="parsed.main" class="trans-main-box">
              <div class="trans-main-text">{{ parsed.main.text }}</div>
              <div v-if="parsed.main.note" class="trans-main-note">{{ parsed.main.note }}</div>
              <div class="trans-toolbar">
                <div class="toolbar-left">
                  <button
                    type="button"
                    class="act-btn"
                    :class="{ active: isSpeaking('main') }"
                    title="朗讀"
                    @click="handleSpeak('main', parsed.main.text, parsed.main.lang, false)"
                  >
                    <Loader2 v-if="isLoadingSpeak('main')" :size="12" class="spin" />
                    <Square v-else-if="isSpeaking('main')" :size="10" class="icon-w12" />
                    <Volume2 v-else :size="12" />
                    <span>{{ isSpeaking('main') ? '停止' : '朗讀' }}</span>
                  </button>

                  <button
                    type="button"
                    class="act-btn mono-tag"
                    :class="{ active: isSpeaking('main', true) }"
                    title="慢速朗讀"
                    @click="handleSpeak('main', parsed.main.text, parsed.main.lang, true)"
                  >
                    <Loader2 v-if="isLoadingSpeak('main', true)" :size="12" class="spin" />
                    <span v-else>0.75x</span>
                  </button>
                </div>

                <div class="toolbar-right">
                  <button
                    v-if="canPasteBack"
                    type="button"
                    class="act-btn"
                    title="貼回 (Ctrl + Shift + V)"
                    @click="emit('paste-back', parsed.main.text)"
                  >
                    <ClipboardPaste :size="12" />
                    <span>貼回</span>
                  </button>

                  <button
                    type="button"
                    class="act-btn primary"
                    :class="{ copied: copiedKey === 'main' }"
                    :title="copiedKey === 'main' ? '已複製' : '複製'"
                    @click="triggerCopy('main', parsed.main.text)"
                  >
                    <Check v-if="copiedKey === 'main'" :size="12" />
                    <Copy v-else :size="12" />
                    <span>複製</span>
                  </button>
                </div>
              </div>
            </div>

            <!-- Word / Phrase Items -->
            <div v-if="parsed.items.length" class="trans-items">
              <div v-for="(item, idx) in parsed.items" :key="idx" class="trans-item-row">
                <div class="item-info">
                  <button
                    v-if="isTranslatePreset && !/^zh/i.test(item.lang)"
                    type="button"
                    class="item-term item-lookup"
                    :disabled="!canLookup"
                    :title="`查「${item.text}」`"
                    @click="emit('lookup', item.text)"
                  >
                    {{ item.text }}
                  </button>
                  <span v-else class="item-term">{{ item.text }}</span>
                  <span v-if="item.note" class="item-note">{{ item.note }}</span>
                </div>
                <div class="item-actions">
                  <button
                    type="button"
                    class="act-btn icon-only"
                    :class="{ active: isSpeaking(`item-${idx}`) }"
                    title="朗讀"
                    @click="handleSpeak(`item-${idx}`, item.text, item.lang, false)"
                  >
                    <Loader2 v-if="isLoadingSpeak(`item-${idx}`)" :size="12" class="spin" />
                    <Square v-else-if="isSpeaking(`item-${idx}`)" :size="10" class="icon-w12" />
                    <Volume2 v-else :size="12" />
                  </button>

                  <button
                    type="button"
                    class="act-btn icon-only mono-tag"
                    :class="{ active: isSpeaking(`item-${idx}`, true) }"
                    title="慢速朗讀"
                    @click="handleSpeak(`item-${idx}`, item.text, item.lang, true)"
                  >
                    <Loader2 v-if="isLoadingSpeak(`item-${idx}`, true)" :size="12" class="spin" />
                    <span v-else>0.75x</span>
                  </button>

                  <button
                    type="button"
                    class="act-btn"
                    :class="{ copied: copiedKey === `item-${idx}` }"
                    :title="copiedKey === `item-${idx}` ? '已複製' : '複製'"
                    @click="triggerCopy(`item-${idx}`, item.text)"
                  >
                    <Check v-if="copiedKey === `item-${idx}`" :size="12" />
                    <Copy v-else :size="12" />
                    <span>複製</span>
                  </button>
                </div>
              </div>
            </div>

            <!-- Alternative Sentences -->
            <div v-if="parsed.alts.length" class="trans-alts">
              <div v-for="(alt, idx) in parsed.alts" :key="idx" class="trans-alt-box">
                <div class="alt-top">
                  <span class="alt-badge">{{ alt.note || '替代說法' }}</span>
                  <div class="alt-actions">
                    <button
                      type="button"
                      class="act-btn icon-only"
                      :class="{ active: isSpeaking(`alt-${idx}`) }"
                      title="朗讀"
                      @click="handleSpeak(`alt-${idx}`, alt.text, alt.lang, false)"
                    >
                      <Loader2 v-if="isLoadingSpeak(`alt-${idx}`)" :size="12" class="spin" />
                      <Square v-else-if="isSpeaking(`alt-${idx}`)" :size="9" />
                      <Volume2 v-else :size="12" />
                    </button>
                    <button
                      type="button"
                      class="act-btn"
                      :class="{ copied: copiedKey === `alt-${idx}` }"
                      :title="copiedKey === `alt-${idx}` ? '已複製' : '複製'"
                      @click="triggerCopy(`alt-${idx}`, alt.text)"
                    >
                      <Check v-if="copiedKey === `alt-${idx}`" :size="12" />
                      <Copy v-else :size="12" />
                      <span>複製</span>
                    </button>
                  </div>
                </div>
                <div class="alt-text">{{ alt.text }}</div>
              </div>
            </div>

            <!-- Notes -->
            <div
              v-if="renderedNotesHtml"
              class="trans-notes markdown-body"
              :class="{ 'reply-settled': settledAtMount }"
              v-html="renderedNotesHtml"
              @click="handleMarkdownClick"
              @input="handleMarkdownInput"
              @keydown="handleMarkdownKeydown"
              @pointerdown="handleMarkdownPointerdown"
              @dblclick="handleMarkdownDblclick"
            />
          </div>

          <!-- Standard Markdown View -->
          <template v-else>
            <!-- Text runs and step groups in the order they happened. -->
            <div
              v-if="parts.length"
              class="reply-flow"
              :class="{ 'reply-settled': settledAtMount }"
              @click="handleMarkdownClick"
              @input="handleMarkdownInput"
              @keydown="handleMarkdownKeydown"
              @pointerdown="handleMarkdownPointerdown"
              @dblclick="handleMarkdownDblclick"
            >
              <template v-for="(part, i) in parts" :key="part.key">
                <ReplySteps v-if="part.type === 'steps'" :items="part.items" @open-url="emit('open-url', $event)" />
                <ReplyMarkdown
                  v-else
                  :text="part.text"
                  :streaming="Boolean(message.streaming) && i === parts.length - 1"
                />
              </template>
            </div>
            <div v-if="pendingLabel" class="thinking-bar" :class="{ 'activity-bar': parts.length }" role="status">
              <span class="pulse-dot" :style="{ background: presetAccent }" />
              <span class="thinking-label" :title="pendingLabel">{{ pendingLabel }}</span>
              <span v-if="!parts.length" class="wait-secs"><RollingNumber :value="waitSeconds" :duration="160" />s</span>
            </div>
            <span v-else-if="message.streaming && !endsWithSteps" class="stream-cursor" />
            <div v-if="stalledSeconds" class="stall-bar" role="status">
              <span>已 {{ stalledSeconds }} 秒沒有新內容</span>
              <button type="button" class="act-btn ghost" @click="emit('stop')">停止</button>
            </div>
          </template>

          <!-- Cut short by the API: said under what did arrive. -->
          <div v-if="message.incomplete && !message.streaming" class="incomplete-note" role="status">
            <AlertCircle :size="14" class="error-icon" />
            <span class="error-text">{{ incompleteNote(message.incomplete) }}</span>
          </div>

          <!-- Computer access: actions waiting for the user, under everything else. -->
          <ApprovalCard
            v-for="a in message.approvals || []"
            :key="a.interruptId"
            :approval="a"
            :first="a.interruptId === firstApprovalId"
            @resolve="(ok) => emit('resolve-approval', a.interruptId, ok)"
            @remember="(checked) => emit('approval-remember', a.interruptId, checked)"
          />
        </div>
      </div>
    </template>
  </div>
</template>

<style scoped>
.msg-block {
  width: 100%;
  margin-bottom: 22px;
  animation: fadeSlide 0.16s ease-out;
  /* pywebview (text_select=False) puts user-select: none on <body>; every
     message is copyable text, only its buttons and header labels are not. */
  -webkit-user-select: text;
  user-select: text;
}

/* Tighter link between a user message and its own reply (same Q&A turn),
   clearer 22px breathing room between distinct Q&A turns. */
.msg-block.user {
  display: flex;
  flex-direction: row;
  align-items: flex-end;
  justify-content: flex-end;
  gap: 5px;
  margin-bottom: 10px;
}

.msg-block:last-child {
  margin-bottom: 6px;
}

/* Scoped CSS tags only the last compound, so the html[...] ancestor needs no :global(). */
html[data-motion='off'] .msg-block {
  animation: none;
}

.msg-block button,
.msg-block .assistant-head,
.msg-block .user-action-tag,
.msg-block :deep(.code-block-header) {
  -webkit-user-select: none;
  user-select: none;
}

@keyframes fadeSlide {
  from {
    opacity: 0;
    transform: translateY(4px);
  }
  to {
    opacity: 1;
    transform: translateY(0);
  }
}

/* Send flight (utils/sendFlight.ts): the bubble stays hidden while its copy flies in from
   the composer, then the reply card rises in once the text is nearly there. */
.msg-block.qc-flying {
  animation: none;
}

.msg-block.qc-flying .user-pill {
  visibility: hidden;
}

html[data-motion='full'] .msg-block.qc-follow {
  animation:
    qcFadeIn var(--dur-fast) ease-out 300ms backwards,
    replyRise var(--dur-spring) var(--spring) 300ms backwards;
}

@keyframes replyRise {
  from {
    transform: translateY(12px) scale(0.97);
  }
}

/* The flying copy on <body>: text solid from the start, the bubble's fill, border and
   shadow (::before) fading in around it as it lands. */
.user-pill.qc-fly-ghost {
  position: fixed;
  z-index: 90;
  margin: 0;
  max-width: none;
  pointer-events: none;
  background: none;
  border-color: transparent;
  box-shadow: none;
  animation: flyIn var(--dur-soft) var(--soft) both;
}

/* The copy's box is the bubble's measured width, which can come out a fraction of a
   pixel short of what its text needs (177px for a 177.375px bubble): the text then
   wrapped in flight and jumped back to one line on landing. A little room on the
   right keeps the copy's lines the bubble's; the box itself does not change. */
.user-pill.qc-fly-ghost .user-text {
  margin-right: -3px;
}

.user-pill.qc-fly-ghost::before {
  content: '';
  position: absolute;
  inset: -1px;
  z-index: -1;
  border-radius: inherit;
  background: var(--pill-fill);
  border: 1px solid var(--border-subtle);
  box-shadow: var(--specular), var(--shadow-lift);
  animation: qcFadeIn var(--dur-soft) var(--soft) both;
}

@keyframes flyIn {
  from {
    transform: var(--fly-from);
  }
}

.user-pill {
  max-width: min(82%, calc(100% - 58px));
  /* A variable so the flying copy's fill matches (main.css thins it under ambience). */
  --pill-fill: var(--bg-user-bubble);
  background: var(--pill-fill);
  border: 1px solid var(--border-subtle);
  box-shadow: var(--specular), var(--shadow-lift);
  border-radius: 12px 12px 4px 12px;
  padding: 8px 13px;
}

.user-action-tag {
  display: inline-flex;
  align-items: center;
  padding: 1px 7px;
  margin-bottom: 4px;
  border-radius: 999px;
  background: var(--skin-accent-soft);
  color: var(--skin-accent);
  font-size: 10.5px;
  font-weight: 600;
  white-space: nowrap;
  flex-shrink: 0;
}

.user-quote {
  margin-bottom: 6px;
  -webkit-line-clamp: 4;
  line-clamp: 4;
}

.user-text {
  white-space: pre-wrap;
  word-break: break-word;
  font-size: 13.5px;
  line-height: 1.55;
  color: var(--text-primary);
}

.user-text.folded {
  max-height: calc(1.55em * 8);
  overflow: hidden;
  -webkit-mask-image: linear-gradient(to bottom, #000 65%, transparent);
  mask-image: linear-gradient(to bottom, #000 65%, transparent);
}

.fold-toggle {
  display: inline-flex;
  align-items: center;
  gap: 3px;
  margin-top: 4px;
  padding: 0;
  border: none;
  background: none;
  color: var(--skin-accent);
  font: inherit;
  font-size: 11.5px;
  font-weight: 500;
  cursor: pointer;
  white-space: nowrap;
  flex-shrink: 0;
}

.fold-toggle:hover {
  text-decoration: underline;
}

.user-actions {
  display: inline-flex;
  align-items: center;
  gap: 2px;
  padding-bottom: 2px;
  flex-shrink: 0;
  opacity: 0;
  transition: opacity var(--dur-fast) ease;
}

.msg-block.user:hover .user-actions,
.user-actions:focus-within {
  opacity: 1;
}

.user-speak {
  display: inline-flex;
  align-items: center;
  gap: 2px;
  padding-bottom: 2px;
  flex-shrink: 0;
}

/* The 朗讀 pair stays beside the pill, so a long source leaves room for it as well as
   for the hover actions (two 26px buttons) further out. */
.msg-block.user.has-speak .user-pill {
  max-width: min(82%, calc(100% - 140px));
}

.user-images {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
  margin-bottom: 6px;
}

.user-file {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  max-width: 240px;
  height: 30px;
  padding: 0 10px;
  border-radius: 8px;
  border: 1px solid var(--border-subtle);
  background: var(--bg-surface);
  color: var(--skin-accent);
  font-size: 11.5px;
}

.user-file-name {
  min-width: 0;
  color: var(--text-primary);
  font-weight: 500;
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}

.user-file-meta {
  color: var(--text-muted);
  font-size: 10.5px;
  white-space: nowrap;
  flex-shrink: 0;
}

.user-thumb {
  max-width: 180px;
  max-height: 120px;
  border-radius: 8px;
  border: 1px solid var(--border-subtle);
  object-fit: cover;
  display: block;
  cursor: zoom-in;
  transition: opacity var(--dur-fast) ease;
}

.user-thumb:hover {
  opacity: 0.85;
}

.assistant-card {
  position: relative;
  width: 100%;
  padding: 10px 12px 12px;
  border-radius: 11px;
  /* Lit edge (main.css MATERIAL): fill and border colour as layers under a clear border.
     With ambience on, main.css swaps in a see-through fill and a plain border. */
  border: 1px solid transparent;
  background:
    var(--grain) padding-box,
    linear-gradient(var(--bg-surface), var(--bg-surface)) padding-box,
    var(--lit) border-box,
    linear-gradient(var(--border-subtle), var(--border-subtle)) border-box;
  box-shadow: var(--specular), var(--shadow-lift);
}

/* Edge light (full motion): a soft light on the border near the pointer. The ring is a
   mask drawn once; only the light inside it moves (moveEdgeLight sets its transform), so
   the card is never repainted for it. */
.edge-light {
  display: none;
}

html[data-motion='full'] .edge-light {
  display: block;
  position: absolute;
  inset: -1px;
  padding: 1px;
  border-radius: inherit;
  overflow: hidden;
  pointer-events: none;
  opacity: 0;
  transition: opacity 250ms ease-out;
  -webkit-mask:
    linear-gradient(#000 0 0) content-box,
    linear-gradient(#000 0 0);
  -webkit-mask-composite: xor;
  mask-composite: exclude;
}

html[data-motion='full'] .assistant-card:hover .edge-light {
  opacity: 1;
}

.edge-light-spot {
  position: absolute;
  left: -150px;
  top: -150px;
  width: 300px;
  height: 300px;
  background: radial-gradient(
    closest-side,
    color-mix(in srgb, var(--sheen) 80%, transparent),
    transparent 70%
  );
}

html[data-motion='full'] .assistant-card:hover .edge-light-spot {
  will-change: transform;
}

.assistant-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  margin-bottom: 8px;
}

/* In a narrow window the name stays whole: details that no longer fit wrap onto a
   second line, which is clipped (the search count goes first, then tokens, then time). */
.assistant-id {
  display: inline-flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 7px;
  height: 20px;
  min-width: 0;
  overflow: hidden;
}

.squircle-badge {
  width: 20px;
  height: 20px;
  border-radius: 6px;
  border: 1px solid var(--border-subtle);
  display: inline-flex;
  align-items: center;
  justify-content: center;
  flex-shrink: 0;
}

.assistant-label {
  font-size: 12px;
  font-weight: 600;
  color: var(--text-secondary);
  letter-spacing: -0.01em;
  white-space: nowrap;
  flex-shrink: 0;
}

.meta-time {
  white-space: nowrap;
  flex-shrink: 0;
  font-family: var(--font-mono);
  font-size: 10.5px;
  color: var(--text-muted);
}

/* Searches this reply made: a globe and the count (the title says it in words). */
.head-actions {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  opacity: 0;
  transition: opacity var(--dur-fast) ease;
}

.assistant-card:hover .head-actions,
.head-actions.visible {
  opacity: 1;
}

.assistant-content {
  padding-left: 27px;
}

/* ============================================================
   Structured Translation Cards
   ============================================================ */
.translation-view {
  display: flex;
  flex-direction: column;
  gap: 8px;
}

.trans-main-box {
  background: var(--bg-elevated);
  border: 1px solid var(--border-subtle);
  border-radius: 10px;
  padding: 12px 13px 10px;
}

.trans-main-text {
  font-size: 15px;
  font-weight: 500;
  line-height: 1.65;
  color: var(--text-primary);
  white-space: pre-wrap;
  word-break: break-word;
  user-select: text;
}

.trans-main-note {
  margin-top: 4px;
  font-size: 12px;
  color: var(--text-muted);
  line-height: 1.45;
  user-select: text;
}

.trans-toolbar {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  margin-top: 10px;
  padding-top: 8px;
  border-top: 1px solid var(--border-subtle);
}

.toolbar-left,
.toolbar-right {
  display: inline-flex;
  align-items: center;
  gap: 5px;
}

.trans-items {
  display: flex;
  flex-direction: column;
  gap: 6px;
}

.trans-item-row {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
  padding: 9px 11px;
  border-radius: 9px;
  background: var(--bg-elevated);
  border: 1px solid var(--border-subtle);
  transition: border-color var(--dur-fast) ease;
}

.trans-item-row:hover {
  border-color: var(--border-strong);
}

.item-info {
  display: flex;
  flex-direction: column;
  gap: 2px;
  min-width: 0;
}

.item-term {
  font-size: 15px;
  font-weight: 600;
  color: var(--text-primary);
  letter-spacing: 0.005em;
  user-select: text;
}

.item-lookup {
  align-self: flex-start;
  padding: 0;
  border: none;
  background: none;
  font-family: inherit;
  text-align: left;
  cursor: pointer;
  transition: color var(--dur-fast) ease;
}

.item-lookup:hover:not(:disabled) {
  color: var(--skin-accent);
}

.item-lookup:disabled {
  cursor: default;
}

.item-note {
  font-size: 12px;
  color: var(--text-secondary);
}

.item-actions,
.alt-actions {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  flex-shrink: 0;
}

.trans-alts {
  display: flex;
  flex-direction: column;
  gap: 6px;
}

.trans-alt-box {
  padding: 9px 11px;
  border-radius: 9px;
  background: var(--bg-root);
  border: 1px solid var(--border-subtle);
}

.alt-top {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  margin-bottom: 5px;
}

.alt-badge {
  font-size: 11px;
  font-weight: 600;
  color: var(--text-muted);
  white-space: nowrap;
  flex-shrink: 0;
}

.alt-text {
  font-size: 13.5px;
  color: var(--text-primary);
  line-height: 1.58;
  user-select: text;
}

.trans-notes {
  font-size: 12.5px;
  color: var(--text-secondary);
  padding: 2px 2px 0;
  line-height: 1.6;
}

.error-box {
  display: flex;
  align-items: flex-start;
  gap: 8px;
  padding: 9px 11px;
  border-radius: 8px;
  background: var(--danger-soft);
  border: 1px solid color-mix(in srgb, var(--danger) 35%, transparent);
  color: var(--danger);
  font-size: 12.5px;
  white-space: pre-wrap;
}

.incomplete-note {
  display: flex;
  align-items: flex-start;
  gap: 8px;
  margin-top: 10px;
  font-size: 12.5px;
  line-height: 1.5;
  color: var(--warning);
}

.error-icon {
  flex-shrink: 0;
  margin-top: 2px;
}

.error-text {
  flex: 1;
  min-width: 0;
  word-break: break-word;
}

.error-retry {
  margin-left: auto;
}

.wait-secs {
  display: inline-flex;
  align-items: center;
  font-family: var(--font-mono);
  font-size: 11px;
  font-variant-numeric: tabular-nums;
  color: var(--text-muted);
  opacity: 0.85;
  white-space: nowrap;
}

.stall-bar {
  display: flex;
  align-items: center;
  gap: 8px;
  margin-top: 6px;
  font-size: 12px;
  color: var(--warning);
  white-space: nowrap;
}

.thinking-bar {
  display: inline-flex;
  align-items: center;
  gap: 8px;
  max-width: 100%;
  font-size: 12.5px;
  color: var(--text-muted);
  padding: 2px 0;
}

/* A long search query is cut, not wrapped (its title has the whole of it). */
.thinking-label {
  min-width: 0;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.pulse-dot,
.thinking-bar .wait-secs {
  flex-shrink: 0;
}

/* After the reply's steps: its own line under them. */
.activity-bar {
  display: flex;
  margin-top: 6px;
}

/* A reply's text runs and step groups (ReplyMarkdown, ReplySteps), one under another. */
.reply-flow > * + * {
  margin-top: 10px;
}

/* Full motion: a light sweeps across 思考中 while the model has not answered yet. */
html[data-motion='full'] .thinking-label {
  background: linear-gradient(
    90deg,
    var(--text-muted) 0%,
    var(--text-muted) 38%,
    var(--text-primary) 50%,
    var(--text-muted) 62%,
    var(--text-muted) 100%
  );
  background-size: 250% 100%;
  -webkit-background-clip: text;
  background-clip: text;
  color: transparent;
  animation: thinkingSweep 1.8s linear infinite;
}

@keyframes thinkingSweep {
  from {
    background-position: 100% 0;
  }
  to {
    background-position: -150% 0;
  }
}

.pulse-dot {
  width: 7px;
  height: 7px;
  border-radius: 50%;
  animation: pulseDot 1.1s infinite ease-in-out;
}

@keyframes pulseDot {
  0%, 100% { opacity: 0.3; transform: scale(0.85); }
  50% { opacity: 1; transform: scale(1.15); }
}

/* Ink (full motion): new text fades in with a faint tint of the accent and settles into
   its own colour (the 100% keyframe is left out, so it ends on the colour it inherits:
   prose, link or a highlighted code token). The full accent left a saturated trail behind
   the newest words that was tiring to read along with. The duration is INK_SETTLE_MS in
   utils/motion.ts. It shows where the reply is growing, so the caret is left out then. */
html[data-motion='full'] .markdown-body :deep(.qc-ink) {
  animation: inkSettle 450ms ease-out;
}

@keyframes inkSettle {
  0% {
    color: transparent;
  }
  35% {
    color: color-mix(in oklab, var(--skin-accent) 28%, var(--text-primary));
  }
}

html[data-motion='full'] .stream-cursor {
  display: none;
}

.stream-cursor {
  display: inline-block;
  width: 6px;
  height: 15px;
  margin-left: 2px;
  background: var(--skin-accent);
  border-radius: 2px;
  vertical-align: text-bottom;
  animation: blinkCursor 0.85s infinite;
}

@keyframes blinkCursor {
  0%, 49% { opacity: 1; }
  50%, 100% { opacity: 0; }
}
</style>
