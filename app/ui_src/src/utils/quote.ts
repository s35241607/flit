/** A follow-up about a passage of a reply: the message is the passage as a markdown quote,
 *  a blank line, then the question. The history, the export and the engine all get that
 *  same text, so nothing else has to know about quotes. */

export const QUOTE_MAX = 2000

/** Selected text as a quote: no trailing spaces or runs of blank lines, at most QUOTE_MAX. */
export function tidyQuote(text: string): string {
  const tidy = text
    .replace(/\r/g, '')
    .replace(/[^\S\n]+$/gm, '')
    .replace(/\n{3,}/g, '\n\n')
    .replace(/^\n+|\n+$/g, '')
  const chars = Array.from(tidy)
  return chars.length > QUOTE_MAX ? `${chars.slice(0, QUOTE_MAX).join('')}…` : tidy
}

export function withQuote(quote: string, question: string): string {
  const quoted = quote
    .split('\n')
    .map((line) => (line ? `> ${line}` : '>'))
    .join('\n')
  return `${quoted}\n\n${question}`
}

/** The parts of a message made by withQuote; any other text is all question. */
export function splitQuote(content: string): { quote: string; question: string } {
  const m = /^((?:>(?: [^\n]*)?\n)+)\n([\s\S]*\S[\s\S]*)$/.exec(content)
  if (!m) return { quote: '', question: content }
  return { quote: m[1].trimEnd().replace(/^> ?/gm, ''), question: m[2] }
}

/** The reply text selected inside `root`, and where the selection ends on screen; null
 *  when nothing is selected there or the selection runs across replies. */
export function selectedReplyText(root: HTMLElement): { text: string; rect: DOMRect } | null {
  const sel = window.getSelection()
  if (!sel || sel.isCollapsed || !sel.rangeCount) return null
  const range = sel.getRangeAt(0)
  const cardOf = (node: Node) =>
    (node instanceof Element ? node : node.parentElement)?.closest<HTMLElement>('.assistant-card') ?? null
  const card = cardOf(range.startContainer)
  if (!card || !root.contains(card)) return null
  // A triple click ends the range at the very start of what follows the paragraph.
  if (cardOf(range.endContainer) !== card && range.endOffset !== 0) return null
  const text = tidyQuote(sel.toString())
  if (!text.trim()) return null
  const rects = Array.from(range.getClientRects()).filter((r) => r.width > 0 && r.height > 0)
  return { text, rect: rects[rects.length - 1] ?? range.getBoundingClientRect() }
}
