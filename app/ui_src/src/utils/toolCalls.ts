import type {
  ApprovalCardData,
  ModelOption,
  PendingApproval,
  StreamEventPayload,
  ToolCall,
  ToolCallStatus,
  ToolKind,
} from '../types'
import { capabilityAvailability, type WebSearchAvailability } from './webSearch'

/** Computer access needs this Claude Code version or later (checked by the host too). */
export const COMPUTER_MIN_VERSION = '2.1.337'

/** Whether a preset's computer access can take effect with a model (see webSearch.ts). */
export function computerAvailability(slug: string, models: ModelOption[]): WebSearchAvailability {
  return capabilityAvailability(slug, models, 'computerAccess')
}

/** Why the switch has no effect, for its description; '' when it can take effect. */
export function computerInertReason(availability: WebSearchAvailability): string {
  if (availability === 'none') return '只有 Claude Code 模型能操作電腦'
  if (availability === 'outdated') {
    return `需要原生 Claude Code（claude.exe）${COMPUTER_MIN_VERSION} 以上`
  }
  return ''
}

const KINDS: readonly ToolKind[] = ['command', 'read', 'find', 'grep', 'write', 'edit', 'search', 'other']
const STATUSES: readonly ToolCallStatus[] = [
  'running',
  'asking',
  'done',
  'failed',
  'denied',
  'blocked',
  'expired',
  'cancelled',
]

export const TOOL_KIND_LABELS: Record<ToolKind, string> = {
  command: '執行指令',
  read: '讀取檔案',
  find: '尋找檔案',
  grep: '搜尋內容',
  write: '建立檔案',
  edit: '修改檔案',
  search: '搜尋網路',
  other: '其他動作',
}

export const TOOL_STATUS_LABELS: Record<ToolCallStatus, string> = {
  running: '執行中',
  asking: '等待你允許',
  done: '完成',
  failed: '失敗',
  denied: '已拒絕',
  blocked: '已封鎖',
  expired: '逾時未回應',
  cancelled: '已取消',
}

/** Risk labels on a card and a tool row. */
export const RISK_LABELS: Record<string, string> = {
  network: '連線到網路',
  outside: '資料夾外',
  delete: '刪除',
  install: '安裝軟體',
  config: '設定 / 自動執行檔',
}

/** Why an action was blocked (tool_policy categories, plus the CLI's own refusals). */
export const BLOCK_REASONS: Record<string, string> = {
  elevation: '要求系統管理員或其他帳號的權限',
  'hidden-code': '執行看不出內容的程式碼（編碼、產生或編譯）',
  'nested-shell': '另外啟動一個命令列（cmd、PowerShell、WSL）',
  'system-tool': '使用常被拿來下載或執行程式的系統工具',
  persistence: '變更排程、服務、安全性或系統設定',
  'disk-power': '格式化磁碟、刪除備份或關機',
  credentials: '碰觸儲存的密碼、金鑰或憑證',
  escape: '在這個工作階段之外執行（WMI、遠端或背景工作）',
  'sensitive-path': '碰觸受保護的位置（金鑰、憑證、瀏覽器資料、開機啟動或 Flit 自己的檔案）',
  'too-long': '指令太長，無法好好檢查',
  'path-form': '路徑的寫法看不出真正的位置（網路共用、裝置、資料流、8.3 短檔名或隱形字元）',
  malformed: '請求缺少要執行的指令、路徑或搜尋字詞',
  tool: '這個工作階段沒有這個工具',
  cli: 'Claude Code 拒絕了（工作資料夾外或封鎖規則）',
  unapproved: '沒有經過你允許就執行，工作階段已結束',
}

export const REMEMBER_LABELS: Record<Exclude<PendingApproval['remember'], ''>, string> = {
  command: '這次對話不再詢問這個指令',
  edits: '這次對話不再詢問修改資料夾內的檔案',
  search: '這次對話不再詢問搜尋網路',
}

function str(value: unknown, max: number): string {
  return typeof value === 'string' ? value.slice(0, max) : ''
}

function labelsOf(value: unknown): string[] {
  return Array.isArray(value) ? value.filter((l): l is string => typeof l === 'string' && l in RISK_LABELS) : []
}

/** A host `tool_call` event as a tool row; null when it is not one. */
export function toolCallFrom(payload: StreamEventPayload): ToolCall | null {
  if (payload.type !== 'tool_call' || !payload.toolCallId) return null
  const kind = KINDS.includes(payload.kind as ToolKind) ? (payload.kind as ToolKind) : 'other'
  const status = STATUSES.includes(payload.status as ToolCallStatus) ? (payload.status as ToolCallStatus) : 'running'
  return {
    id: payload.toolCallId,
    name: str(payload.toolCallName, 40),
    kind,
    summary: str(payload.summary, 300),
    status,
    labels: labelsOf(payload.labels),
    block: str(payload.block, 40),
    remembered: payload.remembered === true,
  }
}

/** Replace the row with the same id (its newest state), or add it at the end. */
export function upsertToolCall(list: ToolCall[] | undefined, call: ToolCall): ToolCall[] {
  const next = [...(list || [])]
  const idx = next.findIndex((t) => t.id === call.id)
  if (idx === -1) next.push(call)
  else next[idx] = { ...call, summary: call.summary || next[idx].summary }
  return next
}

/** A reply that ended (done, error, stopped): nothing of it runs or waits any more. */
export function settleToolCalls(list: ToolCall[] | undefined): ToolCall[] | undefined {
  if (!list?.length) return list
  return list.map((t) => (t.status === 'running' || t.status === 'asking' ? { ...t, status: 'cancelled' } : t))
}

function cardFrom(raw: Partial<ApprovalCardData> | undefined): ApprovalCardData {
  const c = raw || {}
  const kind = KINDS.includes(c.kind as ToolKind) ? (c.kind as ToolKind) : 'other'
  const card: ApprovalCardData = { kind, tool: str(c.tool, 40) }
  for (const key of ['command', 'note', 'query', 'pattern', 'path', 'preview', 'before', 'after'] as const) {
    if (typeof c[key] === 'string') card[key] = str(c[key], 8000)
  }
  if (typeof c.lines === 'number' && Number.isFinite(c.lines)) card.lines = Math.max(0, Math.round(c.lines))
  for (const key of ['truncated', 'exists', 'all'] as const) {
    if (typeof c[key] === 'boolean') card[key] = c[key]
  }
  return card
}

/** A host `interrupt` event as an approval card; null when it is not one. */
export function approvalFrom(payload: StreamEventPayload): PendingApproval | null {
  if (payload.type !== 'interrupt' || payload.reason !== 'tool_call') return null
  if (!payload.interruptId || !payload.toolCallId) return null
  const remember = payload.remember === 'command' || payload.remember === 'edits' || payload.remember === 'search'
    ? payload.remember
    : ''
  return {
    interruptId: payload.interruptId,
    toolCallId: payload.toolCallId,
    card: cardFrom(payload.card),
    labels: labelsOf(payload.labels),
    remember,
    expiresAt:
      typeof payload.expiresAt === 'number' && Number.isFinite(payload.expiresAt)
        ? payload.expiresAt
        : Date.now() + 5 * 60_000,
  }
}

/** The card's question, one line. */
export function approvalTitle(card: ApprovalCardData, labels: string[]): string {
  const outside = labels.includes('outside')
  switch (card.kind) {
    case 'command':
      return '要執行這個指令嗎？'
    case 'write':
      return card.exists ? '要覆寫這個檔案嗎？' : '要建立這個檔案嗎？'
    case 'edit':
      return '要修改這個檔案嗎？'
    case 'search':
      return '要搜尋網路嗎？'
    case 'read':
    case 'find':
    case 'grep':
      return outside ? '要讀取資料夾外的檔案嗎？' : '要讀取這些檔案嗎？'
    default:
      return '要允許這個動作嗎？'
  }
}

/** The oldest card still waiting in a conversation (Ctrl+Shift+Y / N answer it). */
export function oldestApproval(
  messages: { id: string; approvals?: PendingApproval[] }[]
): { messageId: string; approval: PendingApproval } | null {
  for (const m of messages) {
    const waiting = m.approvals?.find((a) => !a.sending)
    if (waiting) return { messageId: m.id, approval: waiting }
  }
  return null
}

/** An answer is on its way: the keyboard answers nothing until it lands, so a doubled
 *  Ctrl+Shift+Y cannot fall through to the next card. */
export function anyApprovalSending(messages: { approvals?: PendingApproval[] }[]): boolean {
  return messages.some((m) => m.approvals?.some((a) => a.sending))
}

/** How long a card (and, for the keyboard, the card it answers) must have been there
 *  before 允許 works: a card that appears under the pointer or as a key goes down is
 *  never allowed unseen. */
export const APPROVAL_ARM_MS = 700

/** A piece of card text: as written, or a visible stand-in (`mark`) for something that
 *  would not show. */
export interface TextSegment {
  text: string
  mark?: boolean
}

/** Three or more blank lines in a row, invisible / control / direction / unusual space
 *  characters, or a long run of spaces on one line (in that order of preference). The
 *  full-width space (U+3000) and the no-break space (U+00A0) are everyday in Chinese
 *  text: one of them is left as written, and they count as spaces in a run or a blank
 *  line. */
const HIDING =
  /((?:^|(?<=\n))(?:[ \t\r\u00A0\u3000]*\n){3,})|([\u0000-\u0008\u000B\u000C\u000E-\u001F\u007F\u00AD\u034F\u061C\u115F\u1160\u1680\u180E\u2000-\u200F\u2028-\u202F\u205F-\u2069\u2800\u3164\uFEFF\uFFA0\u{E0000}-\u{E007F}])|([ \t\u00A0\u3000]{80,})/gu

/**
 * Card text with what would hide part of it made visible: invisible and direction
 * characters as `<U+202E>`, a long run of spaces and three or more blank lines as one
 * marker each. Without that, a command could push its real end out of the card's
 * scroll box, or read differently from what runs.
 */
export function revealText(text: string): TextSegment[] {
  const out: TextSegment[] = []
  const add = (t: string, mark = false) => {
    if (!t) return
    const last = out[out.length - 1]
    if (last && !mark && !last.mark) last.text += t
    else out.push(mark ? { text: t, mark: true } : { text: t })
  }
  let at = 0
  for (const m of text.matchAll(HIDING)) {
    add(text.slice(at, m.index))
    if (m[1]) {
      add(`⋯ ${m[1].split('\n').length - 1} 行空白 ⋯`, true)
      add('\n')
    } else if (m[2]) {
      add(`<U+${m[2].codePointAt(0)!.toString(16).toUpperCase().padStart(4, '0')}>`, true)
    } else {
      add(`⋯ ${m[3].length} 個空白 ⋯`, true)
    }
    at = (m.index ?? 0) + m[0].length
  }
  add(text.slice(at))
  return out
}

/** Lines in a card's text, for the "scroll to see it all" note. */
export function lineCount(text: string): number {
  return text ? text.split('\n').length - (text.endsWith('\n') ? 1 : 0) : 0
}

/** The last path segment of a folder, for the composer chip. */
export function folderName(path: string | undefined): string {
  const trimmed = (path || '').replace(/[\\/]+$/, '')
  const parts = trimmed.split(/[\\/]/)
  return parts[parts.length - 1] || trimmed
}
