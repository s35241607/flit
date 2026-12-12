import { stripStreamingTags } from './translationParser'

/** One question / answer pair to export (history records and chat messages both map here). */
export interface ExportTurn {
  user: string
  assistant: string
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
    out.push('**答**', '', stripStreamingTags(t.assistant || '').trim(), '')
  }
  return out.join('\n').replace(/\n{3,}/g, '\n\n').trimEnd() + '\n'
}

/** File name for an export: Flit-YYYY-MM-DD-<title>.md, safe on Windows. */
export function exportFileName(title: string, ts = Date.now()): string {
  const safe = title
    .replace(/[<>:"/\\|?*\u0000-\u001f]/g, ' ')
    .replace(/\s+/g, ' ')
    .trim()
    .slice(0, 40)
    .trim()
    .replace(/[. ]+$/, '')
  return `Flit-${formatDate(ts, false)}${safe ? `-${safe}` : ''}.md`
}
