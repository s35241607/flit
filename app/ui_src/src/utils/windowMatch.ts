/**
 * Typing-to-switch matching for the window switcher: which windows a query matches,
 * how well, and which parts of the title to highlight. Pure functions (see
 * __tests__/windowMatch.test.ts); the list itself comes from the host.
 */

/** [start, end) in the title, in UTF-16 code units */
export type Range = [number, number]

export interface RankableWindow {
  title: string
  exe: string
  /** the window the user came from */
  current?: boolean
  /** times this program was picked in the switcher, and when last (epoch seconds) */
  uses?: number
  lastUsed?: number
}

export interface RankedWindow<T> {
  win: T
  /** position in the host's list (most recently used first) */
  order: number
  titleRanges: Range[]
  /** a token matched the program name */
  exeHit: boolean
}

export interface TitleSegment {
  text: string
  hit: boolean
}

// How well one token matches. Every token of the query must match somewhere.
const SCORE = {
  titlePrefix: 100,
  wordStart: 85,
  exePrefix: 80,
  initials: 75,
  substring: 60,
  exeSubstring: 45,
  subsequence: 20,
} as const

const MAX_TOKENS = 6
const SEPARATOR = /[\s\-_.,:;|/\\()[\]{}<>'"!?@#$%^&*+=~`·•—–「」『』（）【】《》〈〉，。：；！？、]/
const CJK = /[぀-ヿ㐀-䶿一-鿿豈-﫿가-힯]/
const UPPER = /\p{Lu}/u
const LOWER = /\p{Ll}/u
const DIGIT = /[0-9]/

/** Lowercase one code unit at a time, so indexes in the result match the original. */
export function foldCase(text: string): string {
  let out = ''
  for (let i = 0; i < text.length; i++) {
    const ch = text[i]
    const low = ch.toLowerCase()
    out += low.length === 1 ? low : ch
  }
  return out
}

export function tokenize(query: string): string[] {
  const seen = new Set<string>()
  for (const tok of foldCase(query.trim()).split(/\s+/)) {
    if (tok) seen.add(tok)
    if (seen.size >= MAX_TOKENS) break
  }
  return [...seen]
}

/** Indexes where a word starts: after a separator, at a camelCase hump, where letters
 *  and digits meet, and where a run of CJK characters begins or ends. */
export function wordStarts(title: string): number[] {
  const starts: number[] = []
  for (let i = 0; i < title.length; i++) {
    const cur = title[i]
    if (SEPARATOR.test(cur)) continue
    if (i === 0) {
      starts.push(i)
      continue
    }
    const prev = title[i - 1]
    if (
      SEPARATOR.test(prev) ||
      (LOWER.test(prev) && UPPER.test(cur)) ||
      CJK.test(cur) !== CJK.test(prev) ||
      DIGIT.test(cur) !== DIGIT.test(prev)
    ) {
      starts.push(i)
    }
  }
  return starts
}

function exeBase(exe: string): string {
  return foldCase(exe.replace(/\.exe$/i, ''))
}

interface TokenMatch {
  score: number
  ranges: Range[]
  exeHit: boolean
}

function matchToken(token: string, lowTitle: string, starts: number[], lowExe: string): TokenMatch | null {
  const len = token.length
  if (lowTitle.startsWith(token)) {
    return { score: SCORE.titlePrefix, ranges: [[0, len]], exeHit: false }
  }
  for (const s of starts) {
    if (lowTitle.startsWith(token, s)) {
      return { score: SCORE.wordStart, ranges: [[s, s + len]], exeHit: false }
    }
  }
  if (lowExe.startsWith(token)) {
    return { score: SCORE.exePrefix, ranges: [], exeHit: true }
  }
  if (len >= 2) {
    // Use full Unicode code points so astral characters (emoji, etc.) aren't split into
    // broken surrogate halves when mapping word-start initials back to UTF-16 ranges.
    const initialChars: Array<{ ch: string; start: number; end: number }> = []
    let initials = ''
    for (const s of starts) {
      const cp = lowTitle.codePointAt(s)
      if (cp === undefined) continue
      const ch = String.fromCodePoint(cp)
      initialChars.push({ ch, start: s, end: s + ch.length })
      initials += ch
    }
    const at = initials.indexOf(token)
    if (at !== -1) {
      // Map UTF-16 offset `at..at+len` inside `initials` back to the matched entries.
      const ranges: Range[] = []
      let cursor = 0
      for (const entry of initialChars) {
        const nextCursor = cursor + entry.ch.length
        if (nextCursor > at && cursor < at + len) {
          ranges.push([entry.start, entry.end])
        }
        cursor = nextCursor
      }
      if (ranges.length) {
        return { score: SCORE.initials, ranges, exeHit: false }
      }
    }
  }
  const sub = lowTitle.indexOf(token)
  if (sub !== -1) {
    // A lone Latin letter inside a word says little; a lone CJK character says a lot.
    const weak = len === 1 && !CJK.test(token)
    return { score: weak ? SCORE.exeSubstring : SCORE.substring, ranges: [[sub, sub + len]], exeHit: false }
  }
  if (lowExe.includes(token)) {
    return { score: SCORE.exeSubstring, ranges: [], exeHit: true }
  }
  if (len >= 2) {
    const ranges: Range[] = []
    let from = 0
    for (const ch of token) {
      const at = lowTitle.indexOf(ch, from)
      if (at === -1) return null
      ranges.push([at, at + ch.length])
      from = at + ch.length
    }
    return { score: SCORE.subsequence, ranges, exeHit: false }
  }
  return null
}

/** Sorted, merged copy of `ranges` (touching spans join). */
export function mergeRanges(ranges: Range[]): Range[] {
  const sorted = [...ranges].sort((a, b) => a[0] - b[0])
  const out: Range[] = []
  for (const [s, e] of sorted) {
    const last = out[out.length - 1]
    if (last && s <= last[1]) last[1] = Math.max(last[1], e)
    else out.push([s, e])
  }
  return out
}

export function matchWindow(
  tokens: string[],
  win: Pick<RankableWindow, 'title' | 'exe'>
): { score: number; titleRanges: Range[]; exeHit: boolean } | null {
  const lowTitle = foldCase(win.title)
  const starts = wordStarts(win.title)
  const lowExe = exeBase(win.exe)
  let score = 0
  let exeHit = false
  const ranges: Range[] = []
  for (const token of tokens) {
    const m = matchToken(token, lowTitle, starts, lowExe)
    if (!m) return null
    score += m.score
    exeHit ||= m.exeHit
    ranges.push(...m.ranges)
  }
  return { score, titleRanges: mergeRanges(ranges), exeHit }
}

/** Up to +12 for programs picked often and lately: enough to order near-equal matches,
 *  never enough to beat a clearly better one. */
export function frecencyBonus(win: RankableWindow, nowSec: number): number {
  const uses = win.uses ?? 0
  if (uses <= 0) return 0
  const age = nowSec - (win.lastUsed ?? 0)
  const recency = age < 3600 ? 1 : age < 86400 ? 0.8 : age < 7 * 86400 ? 0.5 : 0.25
  return Math.min(12, Math.log2(1 + uses) * 3) * recency
}

/**
 * Windows matching `query`, best first. An empty query keeps the host's order (most
 * recently used first, as Alt+Tab shows them); otherwise match quality, then how often
 * the program is picked, then that order.
 */
export function rankWindows<T extends RankableWindow>(
  items: T[],
  query: string,
  nowSec: number = Date.now() / 1000
): RankedWindow<T>[] {
  const tokens = tokenize(query)
  if (!tokens.length) {
    return items.map((win, order) => ({ win, order, titleRanges: [], exeHit: false }))
  }
  const scored: Array<RankedWindow<T> & { score: number }> = []
  items.forEach((win, order) => {
    const m = matchWindow(tokens, win)
    if (m) scored.push({ win, order, titleRanges: m.titleRanges, exeHit: m.exeHit, score: m.score + frecencyBonus(win, nowSec) })
  })
  scored.sort((a, b) => b.score - a.score || a.order - b.order)
  return scored.map(({ win, order, titleRanges, exeHit }) => ({ win, order, titleRanges, exeHit }))
}

/** Which row to select first: with no query, the first window that is not the one the
 *  user came from (Enter then works like a single Alt+Tab); with a query, the best match. */
export function defaultSelection(ranked: RankedWindow<RankableWindow>[], query: string): number {
  if (tokenize(query).length) return 0
  const idx = ranked.findIndex((r) => !r.win.current)
  return idx === -1 ? 0 : idx
}

/** The title cut into plain and highlighted pieces, for a template to render as text. */
export function splitByRanges(title: string, ranges: Range[]): TitleSegment[] {
  const out: TitleSegment[] = []
  let pos = 0
  for (const [s, e] of mergeRanges(ranges)) {
    const start = Math.max(pos, Math.min(s, title.length))
    const end = Math.min(e, title.length)
    if (end <= start) continue
    if (start > pos) out.push({ text: title.slice(pos, start), hit: false })
    out.push({ text: title.slice(start, end), hit: true })
    pos = end
  }
  if (pos < title.length || !out.length) out.push({ text: title.slice(pos), hit: false })
  return out
}
