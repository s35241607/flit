import type { ChatMessage, ReplyStep, SearchActivity, ToolCall, ToolKind } from '../types'

/**
 * A reply as Claude shows one: its text, with the searches and tool calls it made
 * between the paragraphs where they happened. Steps with no text between them form
 * one group (one collapsible block in MessageBubble).
 */

export type StepItem =
  | { kind: 'search'; id: string; search: SearchActivity }
  | { kind: 'tool'; id: string; tool: ToolCall }

export type ReplyPart =
  | { type: 'text'; key: string; text: string }
  | { type: 'steps'; key: string; items: StepItem[] }

/** Record a step at `at` (the reply's text length then), once: later states of the
 *  same search or tool call keep the place where it started. */
export function placeStep(steps: ReplyStep[] | undefined, step: ReplyStep): ReplyStep[] {
  if (steps?.some((s) => s.id === step.id && s.kind === step.kind)) return steps
  return [...(steps || []), step]
}

/**
 * Split a reply into text and step groups. Steps without a recorded place (tool calls
 * of a conversation reopened from history) come first, in their own order. Text keys
 * are their start offsets, so a part keeps its key (and its DOM) while the reply
 * streams on after it.
 */
export function replyParts(
  message: Pick<ChatMessage, 'content' | 'steps' | 'searchSteps' | 'tools'>
): ReplyPart[] {
  const content = message.content || ''
  const searches = new Map((message.searchSteps || []).map((s) => [s.id, s]))
  const tools = new Map((message.tools || []).map((t) => [t.id, t]))
  const placed: { at: number; item: StepItem }[] = []
  const seen = new Set<string>()

  for (const step of message.steps || []) {
    const key = `${step.kind}:${step.id}`
    if (seen.has(key)) continue
    if (step.kind === 'search') {
      const search = searches.get(step.id)
      if (!search) continue
      placed.push({ at: step.at, item: { kind: 'search', id: step.id, search } })
    } else {
      const tool = tools.get(step.id)
      if (!tool) continue
      placed.push({ at: step.at, item: { kind: 'tool', id: step.id, tool } })
    }
    seen.add(key)
  }
  const unplaced: { at: number; item: StepItem }[] = []
  for (const tool of message.tools || []) {
    if (!seen.has(`tool:${tool.id}`)) unplaced.push({ at: 0, item: { kind: 'tool', id: tool.id, tool } })
  }
  for (const search of message.searchSteps || []) {
    if (!seen.has(`search:${search.id}`)) {
      unplaced.push({ at: 0, item: { kind: 'search', id: search.id, search } })
    }
  }

  const parts: ReplyPart[] = []
  let group: StepItem[] | null = null
  let pos = 0
  const flushGroup = () => {
    if (group?.length) parts.push({ type: 'steps', key: `s-${group[0].kind}-${group[0].id}`, items: group })
    group = null
  }
  for (const { at, item } of [...unplaced, ...placed]) {
    const end = Math.min(Math.max(at, pos), content.length)
    const text = content.slice(pos, end)
    if (text.trim()) {
      flushGroup()
      parts.push({ type: 'text', key: `t${pos}`, text })
    }
    pos = end
    ;(group ??= []).push(item)
  }
  flushGroup()
  const rest = content.slice(pos)
  if (rest.trim()) parts.push({ type: 'text', key: `t${pos}`, text: rest })
  return parts
}

/** A step still under way: a search running, a tool call running or waiting for the user. */
export function stepLive(item: StepItem): boolean {
  if (item.kind === 'search') return item.search.status === 'searching'
  return item.tool.status === 'running' || item.tool.status === 'asking'
}

/** A step that did not do what it set out to (failed, declined, blocked, expired). */
export function stepFailed(item: StepItem): boolean {
  if (item.kind === 'search') return item.search.status === 'failed'
  return ['failed', 'denied', 'blocked', 'expired', 'cancelled'].includes(item.tool.status)
}

const KIND_ORDER: (ToolKind | 'web')[] = ['web', 'command', 'read', 'find', 'grep', 'write', 'edit', 'other']

function countLabel(kind: ToolKind | 'web', n: number): string {
  switch (kind) {
    case 'web':
    case 'search':
      return n > 1 ? `搜尋網路 ${n} 次` : '搜尋網路'
    case 'command':
      return `執行 ${n} 個指令`
    case 'read':
      return `讀取 ${n} 個檔案`
    case 'find':
      return n > 1 ? `尋找檔案 ${n} 次` : '尋找檔案'
    case 'grep':
      return n > 1 ? `搜尋內容 ${n} 次` : '搜尋內容'
    case 'write':
      return `建立 ${n} 個檔案`
    case 'edit':
      return `修改 ${n} 個檔案`
    default:
      return `${n} 個其他動作`
  }
}

/** One line for a group: "搜尋網路 2 次、讀取 1 個檔案". */
export function stepsSummary(items: StepItem[]): string {
  const counts = new Map<ToolKind | 'web', number>()
  for (const item of items) {
    const kind = item.kind === 'search' || item.tool.kind === 'search' ? 'web' : item.tool.kind
    counts.set(kind, (counts.get(kind) ?? 0) + 1)
  }
  return KIND_ORDER.filter((k) => counts.has(k))
    .map((k) => countLabel(k, counts.get(k) ?? 0))
    .join('、')
}
