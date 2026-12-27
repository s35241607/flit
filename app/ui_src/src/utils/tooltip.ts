/**
 * Hover hints (DESIGN.md "Hints"): one themed bubble for the whole page in place of the
 * WebView's native title tooltip, a system box that ignores the theme, the UI zoom and
 * the motion level, and shows up only after a long wait.
 *
 * Elements keep declaring their hint with a plain `title` (static or bound), so screen
 * readers keep it and nothing else changes. While the pointer is over such an element
 * its title is lifted off (the native tooltip never gets to appear) and drawn in the
 * bubble; it goes back when the pointer leaves. A title the page changes meanwhile
 * (複製 → 已複製, 朗讀 → 停止朗讀) updates the bubble. Keyboard focus shows the
 * focused element's hint too.
 *
 * Text goes in with textContent only: titles carry file names, window titles and link
 * titles from model output.
 */

export interface HintPart {
  kind: 'key' | 'sep'
  text: string
}

/** One line of a hint: its text, and the shortcut from its trailing parentheses. */
export interface HintRow {
  label: string
  keys: HintPart[]
}

const KEY = String.raw`(?:Ctrl|Alt|Shift|Win|Esc|Enter|Tab|Space|F\d{1,2}|[A-Z0-9]|[+\-/=]|[←→↑↓])`
const COMBO = String.raw`${KEY}(?:\s*\+\s*${KEY})*`
const SHORTCUTS_RE = new RegExp(String.raw`^${COMBO}(?:\s+(?:或|·)\s+${COMBO})*$`)
const TRAILING_RE = /^([\s\S]*?)\s*[(（]([^()（）]+)[)）]\s*$/
const ALTERNATIVES_RE = /\s+(或|·)\s+/

/** Split a title into rows, each with the keycaps of a trailing "(Ctrl + Shift + V)". */
export function formatHint(raw: string): HintRow[] {
  const rows: HintRow[] = []
  for (const line of raw.split('\n')) {
    const text = line.trim()
    if (!text) continue
    rows.push(formatLine(text))
  }
  return rows
}

function formatLine(text: string): HintRow {
  // An address is shown as it is: the "(C)" ending one is part of it, not a key.
  if (/^https?:\/\/\S+$/i.test(text)) return { label: text, keys: [] }
  const m = TRAILING_RE.exec(text)
  const inner = m?.[2].trim() ?? ''
  if (!m || !m[1].trim() || !SHORTCUTS_RE.test(inner)) return { label: text, keys: [] }
  const keys: HintPart[] = []
  // split() with a capture group keeps each separator (或, ·) between its combos.
  inner.split(ALTERNATIVES_RE).forEach((part, i) => {
    if (i % 2 === 1) {
      keys.push({ kind: 'sep', text: part })
      return
    }
    // A key, then the joining "+" if any: "Ctrl + +" is Ctrl and +.
    const step = new RegExp(String.raw`(${KEY})(?:\s*\+\s*)?`, 'y')
    let k: RegExpExecArray | null
    while ((k = step.exec(part)) !== null) keys.push({ kind: 'key', text: k[1] })
  })
  return { label: m[1].trim(), keys }
}

export type HintSide = 'top' | 'bottom' | 'right'

export interface HintPlacement {
  x: number
  y: number
  side: HintSide
  /** Where the arrow points, from the bubble's left edge (above or below). */
  arrowX: number
  /** Where the arrow points, from the bubble's top edge (to the right). */
  arrowY: number
}

/** Space between the element and the bubble; the arrow fills most of it. */
export const HINT_GAP = 8
/** Space kept from the window's edges. */
export const HINT_MARGIN = 6

/**
 * Where the bubble goes, in layout pixels: centred above the element, below it when
 * there is no room above (the title bar), on whichever side has more room when
 * neither fits, and slid along to stay inside the window (the arrow still points at
 * the element's centre). `prefer: 'right'` (the rail's buttons) puts it beside the
 * element, centred on it, wherever it fits there.
 */
export function placeHint(
  anchor: { left: number; top: number; right: number; bottom: number },
  size: { width: number; height: number },
  viewport: { width: number; height: number },
  prefer: 'right' | null = null
): HintPlacement {
  if (prefer === 'right' && anchor.right + HINT_GAP + size.width <= viewport.width - HINT_MARGIN) {
    const middle = (anchor.top + anchor.bottom) / 2
    const maxY = Math.max(HINT_MARGIN, viewport.height - HINT_MARGIN - size.height)
    const y = Math.min(Math.max(middle - size.height / 2, HINT_MARGIN), maxY)
    const arrowY = Math.min(Math.max(middle - y, 10), Math.max(10, size.height - 10))
    return { x: anchor.right + HINT_GAP, y, side: 'right', arrowX: 0, arrowY }
  }
  const fitsAbove = anchor.top - HINT_GAP - size.height >= HINT_MARGIN
  const fitsBelow = anchor.bottom + HINT_GAP + size.height <= viewport.height - HINT_MARGIN
  let side: HintSide = 'top'
  if (!fitsAbove) {
    side = fitsBelow || viewport.height - anchor.bottom > anchor.top ? 'bottom' : 'top'
  }
  const maxY = Math.max(HINT_MARGIN, viewport.height - HINT_MARGIN - size.height)
  const rawY = side === 'top' ? anchor.top - HINT_GAP - size.height : anchor.bottom + HINT_GAP
  const y = Math.min(Math.max(rawY, HINT_MARGIN), maxY)
  const centre = (anchor.left + anchor.right) / 2
  const maxX = Math.max(HINT_MARGIN, viewport.width - HINT_MARGIN - size.width)
  const x = Math.min(Math.max(centre - size.width / 2, HINT_MARGIN), maxX)
  const arrowX = Math.min(Math.max(centre - x, 10), Math.max(10, size.width - 10))
  return { x, y, side, arrowX, arrowY: 0 }
}

// ---------------------------------------------------------------------------
// The live bubble
// ---------------------------------------------------------------------------

/** Hover time before the first hint opens. */
const SHOW_DELAY_MS = 300
/** A focused element's hint opens almost at once. */
const FOCUS_DELAY_MS = 120
/** Within this time after one hint closed, the next opens without waiting. */
const SKIP_DELAY_MS = 400

let tip: HTMLDivElement | null = null
let bodyEl: HTMLDivElement | null = null
/** The element whose title is lifted off while the pointer or focus is on it. */
let anchor: HTMLElement | null = null
/** Its title while lifted (null once the page removed it). */
let hint: string | null = null
/** An aria-label was added because the element has no text of its own. */
let labelled = false
let byFocus = false
/** Hidden by a press, a key or a scroll: stays hidden until the pointer leaves. */
let dismissed = false
let shown = false
let timer = 0
let hiddenAt = -Infinity
let observer: MutationObserver | null = null

function ensureTip(): HTMLDivElement {
  if (tip) return tip
  tip = document.createElement('div')
  tip.className = 'qc-tip'
  tip.setAttribute('role', 'tooltip')
  tip.setAttribute('aria-hidden', 'true')
  bodyEl = document.createElement('div')
  bodyEl.className = 'qc-tip-body'
  const arrow = document.createElement('span')
  arrow.className = 'qc-tip-arrow'
  tip.append(bodyEl, arrow)
  document.body.appendChild(tip)
  return tip
}

function render(text: string) {
  ensureTip()
  const rows = formatHint(text).map((row) => {
    const rowEl = document.createElement('div')
    rowEl.className = 'qc-tip-row'
    const label = document.createElement('span')
    label.className = 'qc-tip-label'
    label.textContent = row.label
    rowEl.appendChild(label)
    if (row.keys.length) {
      const keys = document.createElement('span')
      keys.className = 'qc-tip-keys'
      for (const part of row.keys) {
        const el = document.createElement(part.kind === 'key' ? 'kbd' : 'span')
        el.className = part.kind === 'key' ? 'kbd' : 'qc-tip-or'
        el.textContent = part.text
        keys.appendChild(el)
      }
      rowEl.appendChild(keys)
    }
    return rowEl
  })
  bodyEl!.replaceChildren(...rows)
}

/** Visual pixels per layout pixel: the UI zoom on <html> (body itself is never transformed). */
function zoomScale(): number {
  const body = document.body
  const measured = body.getBoundingClientRect().width / (body.offsetWidth || 1)
  return Number.isFinite(measured) && measured > 0.25 && measured < 4 ? measured : 1
}

function position(el: HTMLElement) {
  const t = ensureTip()
  const s = zoomScale()
  const r = el.getBoundingClientRect()
  // Measure at the left edge, not at the last hint's place (see .qc-tip's width).
  t.style.left = '0px'
  const p = placeHint(
    { left: r.left / s, top: r.top / s, right: r.right / s, bottom: r.bottom / s },
    { width: t.offsetWidth, height: t.offsetHeight },
    { width: window.innerWidth / s, height: window.innerHeight / s },
    el.closest<HTMLElement>('[data-hint-side]')?.dataset.hintSide === 'right' ? 'right' : null
  )
  t.style.left = `${p.x}px`
  t.style.top = `${p.y}px`
  t.style.setProperty('--tip-arrow-x', `${p.arrowX}px`)
  t.style.setProperty('--tip-arrow-y', `${p.arrowY}px`)
  t.dataset.side = p.side
}

function show() {
  timer = 0
  if (anchor && !anchor.isConnected) {
    release()
    return
  }
  if (!anchor || !hint || dismissed) return
  const t = ensureTip()
  const reopening = shown
  render(hint)
  position(anchor)
  if (!reopening) {
    // Start from the closed pose at the new place, so the opening grows from there.
    void t.offsetWidth
    t.classList.add('on')
    shown = true
    document.addEventListener('pointermove', checkAnchor, { passive: true })
  }
}

function hide() {
  window.clearTimeout(timer)
  timer = 0
  if (!shown) return
  shown = false
  hiddenAt = performance.now()
  tip?.classList.remove('on')
  document.removeEventListener('pointermove', checkAnchor)
}

/** The page re-rendered the element away while its hint was open. */
function checkAnchor() {
  if (anchor && !anchor.isConnected) {
    hide()
    release()
  }
}

function lift(el: HTMLElement, text: string, focus: boolean) {
  anchor = el
  hint = text
  byFocus = focus
  dismissed = false
  el.removeAttribute('title')
  labelled =
    el.tagName !== 'IMG' &&
    !el.hasAttribute('aria-label') &&
    !el.hasAttribute('aria-labelledby') &&
    !(el.textContent || '').trim()
  if (labelled) el.setAttribute('aria-label', text)
  observer ??= new MutationObserver(onTitleChange)
  observer.observe(el, { attributes: true, attributeFilter: ['title'] })
}

/** Put the title back (and drop an aria-label added for it). */
function release() {
  observer?.disconnect()
  const el = anchor
  anchor = null
  byFocus = false
  dismissed = false
  if (!el) return
  if (hint && !el.hasAttribute('title')) el.setAttribute('title', hint)
  if (labelled && el.getAttribute('aria-label') === hint) el.removeAttribute('aria-label')
  labelled = false
  hint = null
}

/** The page changed the lifted element's title (Vue patches it as a DOM property). */
function onTitleChange() {
  const el = anchor
  if (!el || !observer) return
  const next = el.getAttribute('title')
  if (next === null) {
    // Removed: the element has no hint any more.
    if (labelled) el.removeAttribute('aria-label')
    labelled = false
    hint = null
    hide()
    return
  }
  el.removeAttribute('title')
  observer.takeRecords() // that removal was ours
  const text = next.trim() ? next : null
  if (labelled) {
    if (text) el.setAttribute('aria-label', text)
    else el.removeAttribute('aria-label')
    labelled = Boolean(text)
  }
  hint = text
  if (!text) {
    hide()
    return
  }
  if (shown) {
    render(text)
    position(el)
  }
}

function schedule(delay: number) {
  window.clearTimeout(timer)
  timer = window.setTimeout(show, delay)
}

function onPointerOver(e: PointerEvent) {
  if (e.pointerType === 'touch') return
  const target = e.target
  if (!(target instanceof Element)) return
  const el = target.closest<HTMLElement>('[title]')
  if (anchor) {
    // Still on the lifted element (its title is off, so closest() skips it), or a
    // keyboard hint, which stays until focus moves.
    if (!el && (byFocus || anchor.contains(target))) return
    if (el === anchor) return
    hide()
    release()
  }
  const text = el?.getAttribute('title')
  if (!el || !text || !text.trim()) return
  lift(el, text, false)
  schedule(performance.now() - hiddenAt < SKIP_DELAY_MS ? 0 : SHOW_DELAY_MS)
}

function onPointerOut(e: PointerEvent) {
  // Leaving the window; moves inside it are settled by the pointerover that follows.
  if (anchor && !byFocus && e.relatedTarget === null) {
    hide()
    release()
  }
}

function onFocusIn(e: FocusEvent) {
  const el = e.target
  if (!(el instanceof HTMLElement) || el === anchor) return
  let visible = false
  try {
    visible = el.matches(':focus-visible')
  } catch {
    visible = false
  }
  const text = visible ? el.getAttribute('title') : null
  if (!text || !text.trim()) {
    if (byFocus) {
      hide()
      release()
    }
    return
  }
  if (anchor) {
    hide()
    release()
  }
  lift(el, text, true)
  schedule(FOCUS_DELAY_MS)
}

function onFocusOut(e: FocusEvent) {
  if (byFocus && e.target === anchor) {
    hide()
    release()
  }
}

/** A press, a key, a scroll or a wheel turn: the hint gets out of the way. */
function dismiss() {
  if (!anchor) return
  if (!anchor.isConnected) {
    hide()
    release()
    return
  }
  dismissed = true
  hide()
}

/**
 * Only a scroll that moves the element: a reply streaming into the chat scrolls the
 * canvas with every line, which must not close the hint of the composer's stop button.
 */
function onScroll(e: Event) {
  const scroller = e.target
  if (anchor && (scroller === document || (scroller instanceof Node && scroller.contains(anchor)))) {
    dismiss()
  }
}

function onKeyDown(e: KeyboardEvent) {
  if (!anchor) return
  // A keyboard hint stays while keys move around it; Esc closes it (and still goes on to
  // whatever layer it closes: the hint is not part of the Esc hierarchy).
  if (byFocus && e.key !== 'Escape') return
  dismiss()
}

/** Another window took focus, or this one changed size (the bubble would be misplaced). */
function onWindowChange() {
  releaseTooltip()
}

/**
 * Close the bubble and put every lifted title back: the host is about to hide the
 * window (App.vue handleWillHide), so no pointer event will do it.
 */
export function releaseTooltip() {
  hide()
  release()
}

/** Install the hint layer once; returns the uninstaller. */
export function installTooltips(): () => void {
  const doc = document
  doc.addEventListener('pointerover', onPointerOver, { passive: true })
  doc.addEventListener('pointerout', onPointerOut, { passive: true })
  doc.addEventListener('pointerdown', dismiss, { capture: true, passive: true })
  doc.addEventListener('keydown', onKeyDown, true)
  doc.addEventListener('scroll', onScroll, { capture: true, passive: true })
  doc.addEventListener('wheel', dismiss, { capture: true, passive: true })
  doc.addEventListener('focusin', onFocusIn)
  doc.addEventListener('focusout', onFocusOut)
  window.addEventListener('blur', onWindowChange)
  window.addEventListener('resize', onWindowChange)
  return () => {
    releaseTooltip()
    doc.removeEventListener('pointerover', onPointerOver)
    doc.removeEventListener('pointerout', onPointerOut)
    doc.removeEventListener('pointerdown', dismiss, true)
    doc.removeEventListener('keydown', onKeyDown, true)
    doc.removeEventListener('scroll', onScroll, true)
    doc.removeEventListener('wheel', dismiss, true)
    doc.removeEventListener('focusin', onFocusIn)
    doc.removeEventListener('focusout', onFocusOut)
    window.removeEventListener('blur', onWindowChange)
    window.removeEventListener('resize', onWindowChange)
    tip?.remove()
    tip = null
    bodyEl = null
  }
}
