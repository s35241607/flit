import type { MotionLevel, ThemeSkin } from '../types'

/**
 * The level the UI actually runs at: the system "reduce motion" preference, the
 * high-contrast theme and a WebView drawing without the GPU (utils/gpu.ts) lower the
 * user's choice to 'reduced', never raise it.
 */
export function resolveMotion(
  level: MotionLevel | string | undefined,
  theme: string,
  systemReduced: boolean,
  softwareRendering = false
): MotionLevel {
  if (level === 'off') return 'off'
  if (level === 'reduced' || systemReduced || theme === 'contrast' || softwareRendering) return 'reduced'
  return 'full'
}

/** The first `n` UTF-16 units of `text`, never ending in the middle of a surrogate pair. */
export function takeChars(text: string, n: number): string {
  if (n >= text.length) return text
  if (n <= 0) return ''
  const last = text.charCodeAt(n - 1)
  return text.slice(0, last >= 0xd800 && last <= 0xdbff ? n + 1 : n)
}

/** Minimum time between two reveal steps: about 30 renders a second, like plain coalescing. */
export const REVEAL_INTERVAL_MS = 30

/**
 * How many characters of a streamed backlog to show in the next step: a share of what is
 * left, so a large chunk eases out (about half a second for a few thousand characters)
 * and a trickle of tokens types out with little lag.
 */
export function revealStep(backlog: number): number {
  return Math.min(backlog, Math.max(3, Math.ceil(backlog * 0.3)))
}

/** Cells in a rolling digit's strip: the digits 0–9 three times over (RollingNumber.vue). */
export const ROLL_CELLS = 30

/**
 * One digit column of a rolling number. Its strip holds 0–9 three times, and cell n
 * shows n % 10. A change rolls the strip up when the number rose (dir >= 0) and down
 * when it fell, by at most nine cells, so 9 → 0 on a rising number rolls on to the
 * next 0 instead of back through 8 to 1. `from` is the cell the column shows now (a
 * fraction mid-roll) and `target` the cell it was last sent to. Both come back moved by
 * the same whole number of copies, so the roll stays inside the strip.
 */
export function rollDigit(
  from: number,
  target: number,
  digit: number,
  dir: number
): { from: number; to: number } {
  const current = ((Math.round(target) % 10) + 10) % 10
  const steps =
    digit === current ? 0 : dir < 0 ? -((current - digit + 10) % 10) : (digit - current + 10) % 10
  const to = Math.round(target) + steps
  // Far behind (rolls piling up faster than they finish): start nine cells away.
  let start = Number.isFinite(from) ? from : to
  if (Math.abs(to - start) > 18) start = to - Math.sign(to - start) * 9
  const shift = Math.floor(Math.min(start, to) / 10) * 10
  return { from: start - shift, to: to - shift }
}

/** The background effect a theme gets when ambient effects are on (ThemeAmbience.vue). */
export type AmbienceKind = 'aurora' | 'petals' | 'scanlines' | 'neon' | 'stars' | 'breathe'

/** null: the theme stays still (contrast is about legibility, not mood). */
export function ambienceKind(theme: ThemeSkin | string): AmbienceKind | null {
  switch (theme) {
    case 'aurora':
      return 'aurora'
    case 'sakura-night':
    case 'sakura-light':
      return 'petals'
    case 'terminal':
      return 'scanlines'
    case 'cyberpunk':
      return 'neon'
    case 'midnight':
    case 'oled':
      return 'stars'
    case 'contrast':
      return null
    default:
      return 'breathe'
  }
}

/** Ambient effects run only when switched on and the UI runs at full motion. */
export function ambienceEnabled(setting: unknown, motion: MotionLevel): boolean {
  return setting === true && motion === 'full'
}

/** How long streamed text takes to settle from a faint accent tint into its own colour (ink). */
export const INK_SETTLE_MS = 450

/**
 * A stretch of a streaming reply's rendered text that is still settling: `[start, end)` in
 * `textContent` offsets of the rendered markdown, first shown at `at` (performance.now()).
 */
export interface InkRun {
  start: number
  end: number
  at: number
}

let graphemes: Intl.Segmenter | null | undefined

/**
 * The start of the user-perceived character at offset `i` of `text`, so a boundary never
 * splits an emoji from its skin tone or ZWJ parts (or a surrogate pair): two halves in
 * separate spans would draw as two broken glyphs.
 */
export function clusterStart(text: string, i: number): number {
  if (i <= 0) return 0
  if (i >= text.length) return text.length
  if (graphemes === undefined) {
    graphemes =
      typeof Intl !== 'undefined' && 'Segmenter' in Intl
        ? new Intl.Segmenter(undefined, { granularity: 'grapheme' })
        : null
  }
  if (!graphemes) {
    const c = text.charCodeAt(i - 1)
    return c >= 0xd800 && c <= 0xdbff ? i - 1 : i
  }
  // Clusters are short: a window around i is enough and keeps this cheap on long replies.
  const from = Math.max(0, i - 32)
  let start = from
  for (const seg of graphemes.segment(text.slice(from, Math.min(text.length, i + 32)))) {
    const s = from + seg.index
    if (s > i) break
    start = s
  }
  return start
}

/**
 * The runs after a streaming reply was rendered again. `prev` and `next` are its rendered
 * text before and after. Whatever follows their common prefix is new: it just arrived, or
 * an earlier part changed shape (a closing `**` turns literal stars into bold), and it
 * starts settling now. Runs reaching past that prefix are cut back to it, settled ones
 * are dropped.
 */
export function nextInkRuns(
  runs: InkRun[],
  prev: string,
  next: string,
  now: number,
  settleMs = INK_SETTLE_MS
): InkRun[] {
  const max = Math.min(prev.length, next.length)
  let p = 0
  while (p < max && prev.charCodeAt(p) === next.charCodeAt(p)) p++
  if (p < next.length) p = clusterStart(next, p)
  const out: InkRun[] = []
  for (const run of runs) {
    if (now - run.at >= settleMs || run.start >= p) continue
    out.push(run.end > p ? { start: run.start, end: p, at: run.at } : run)
  }
  if (next.length > p) out.push({ start: p, end: next.length, at: now })
  return out
}

/**
 * Wraps the text of each unsettled run in `<span class="qc-ink">`, its animation started
 * as long ago as the run arrived (a negative delay), so text keeps settling across the
 * re-renders a streaming reply goes through. `root` holds rendered markdown that is
 * fresh from text offset `from` on: the text before it was kept from the last render,
 * spans and all, and is left as it is. Whitespace and code block headers are left alone,
 * and so is text directly in `root` (an escaped HTML block): the caller tracks those
 * nodes by block, and splitting one would leave a piece it no longer knows.
 */
export function inkRendered(
  root: HTMLElement,
  runs: InkRun[],
  now: number,
  from = 0,
  startNode: Node | null = null,
  startPos = 0
): void {
  if (!runs.length) return
  const first = Math.max(runs[0].start, from)
  const nodes: [Text, number][] = []
  const walker = document.createTreeWalker(root, NodeFilter.SHOW_TEXT)
  let pos = 0
  if (startNode && startNode.parentNode === root) {
    // Jump straight to the first replaced block instead of walking settled earlier blocks.
    walker.currentNode = startNode
    pos = startPos
    if (startNode.nodeType === Node.TEXT_NODE) {
      const text = startNode as Text
      const end = pos + text.data.length
      if (end > first) nodes.push([text, pos])
      pos = end
    }
  }
  for (let n = walker.nextNode(); n; n = walker.nextNode()) {
    const text = n as Text
    const end = pos + text.data.length
    if (end > first) nodes.push([text, pos])
    pos = end
  }
  // Collected first: wrapping while walking would move the walker into the new spans.
  for (const [node, start] of nodes) {
    if (node.parentNode === root || node.parentElement?.closest('.code-block-header, .md-table-bar')) continue
    let end = start + node.data.length
    for (let k = runs.length - 1; k >= 0 && end > start; k--) {
      const run = runs[k]
      const a = Math.max(run.start, start, from)
      const b = Math.min(run.end, end)
      if (a >= b) continue
      if (b < end) node.splitText(b - start)
      const piece = a > start ? node.splitText(a - start) : node
      if (piece.data.trim()) {
        const span = document.createElement('span')
        span.className = 'qc-ink'
        span.style.animationDelay = `${Math.round(run.at - now)}ms`
        piece.before(span)
        span.append(piece)
      }
      if (piece === node) break
      end = a
    }
  }
}

/**
 * Removes the ink spans from a reply whose text has all settled, merging the text back.
 * Left in place they would play again whenever full motion is turned back on, across the
 * whole reply (the rule that animates them comes back).
 */
export function unwrapInk(root: HTMLElement): void {
  const parents = new Set<Node>()
  for (const span of root.querySelectorAll('span.qc-ink')) {
    const parent = span.parentNode
    if (!parent || parent === root) continue
    span.replaceWith(...span.childNodes)
    parents.add(parent)
  }
  for (const parent of parents) parent.normalize()
}
