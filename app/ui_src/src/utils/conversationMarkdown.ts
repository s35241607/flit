import type { IncompleteKind } from '../types'
import { incompleteNote } from './incomplete'
import { stripStreamingTags } from './translationParser'
import { wellFormed } from './webShortcuts'

/** One question / answer pair to export (history records and chat messages both map here). */
export interface ExportTurn {
  user: string
  assistant: string
  incomplete?: IncompleteKind
  ts?: number
  model?: string
  attachments?: string[]
}

function pad(n: number): string {
  return String(n).padStart(2, '0')
}

function formatDate(ts: number, withTime = true): string {
  const d = new Date(ts)
  const date = `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}`
  return withTime ? `${date} ${pad(d.getHours())}:${pad(d.getMinutes())}` : date
}

/** A Markdown file of the conversation: a title, then each question as a quote and its answer. */
export function conversationToMarkdown(title: string, turns: ExportTurn[], presetName = ''): string {
  const out: string[] = [`# ${title.replace(/\s+/g, ' ').trim() || 'Flit 對話'}`, '']
  const first = turns.find((t) => t.ts)?.ts
  const meta = [presetName, first ? formatDate(first) : ''].filter(Boolean).join(' · ')
  if (meta) out.push(`_${meta}_`, '')
  for (const t of turns) {
    out.push('---', '')
    const head = ['**問**', t.ts ? formatDate(t.ts) : '', t.model ? `\`${t.model}\`` : ''].filter(Boolean)
    out.push(head.join(' · '), '')
    const question = (t.user || '').trim() || '（附件）'
    out.push(...question.split('\n').map((line) => (line ? `> ${line}` : '>')), '')
    if (t.attachments?.length) out.push(`附件：${t.attachments.join('、')}`, '')
    // As it was written: blank lines in its code are part of the code.
    const answer = stripStreamingTags(t.assistant || '').trim()
    out.push('**答**', '', ...(answer ? [answer, ''] : []))
    if (t.incomplete) out.push(`_（${incompleteNote(t.incomplete)}）_`, '')
  }
  return out.join('\n').trimEnd() + '\n'
}

/** File name for an export: Flit-YYYY-MM-DD-<title>.md, safe on Windows. */
export function exportFileName(title: string, ts = Date.now()): string {
  const clean = title
    .replace(/[<>:"/\\|?*\u0000-\u001f]/g, ' ')
    .replace(/\s+/g, ' ')
    .trim()
  const safe = wellFormed(Array.from(clean).slice(0, 40).join('')) // (never half an emoji)
    .trim()
    .replace(/[. ]+$/, '')
  return `Flit-${formatDate(ts, false)}${safe ? `-${safe}` : ''}.md`
}
