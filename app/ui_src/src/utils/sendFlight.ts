/**
 * Send flight (full motion, DESIGN.md "Motion"): the text of a message sent from the
 * composer flies from where it was typed into its new bubble while the bubble's fill fades
 * in around it, and the reply card rises in after it.
 *
 * App.vue measures the composer text before clearing it and plans the arrival of the two
 * new messages; each MessageBubble takes its arrival when it mounts, so a later remount
 * (switching presets back) stays still. The flying copy is a clone of the bubble on
 * <body>: inside the chat canvas, a scroll container, it would be clipped on its way up
 * from the composer.
 */

/** The composer's first line of text when it was sent, in viewport pixels. */
export interface FlightSource {
  left: number
  /** Vertical centre of the first line. */
  middle: number
  fontSize: number
}

export type Arrival =
  | { kind: 'fly'; from: FlightSource; at: number }
  | { kind: 'follow'; at: number }

/** An arrival not taken within this long (the bubble never mounted) is stale. */
const ARRIVAL_TTL_MS = 500
/** Fallback end of a flight whose animationend never comes (window hidden mid-flight). */
const FLIGHT_MAX_MS = 1000

const arrivals = new Map<string, Arrival>()

/** CSS pixels of the zoomed page per layout pixel of `el` (the UI zoom is CSS zoom on <html>). */
function zoomOf(el: HTMLElement, rect: DOMRect): number {
  return el.offsetWidth ? rect.width / el.offsetWidth : 1
}

export function composerTextOrigin(ta: HTMLTextAreaElement): FlightSource {
  const r = ta.getBoundingClientRect()
  const z = zoomOf(ta, r)
  const cs = getComputedStyle(ta)
  const px = (v: string) => (parseFloat(v) || 0) * z
  const fontSize = px(cs.fontSize)
  const lineHeight = px(cs.lineHeight) || fontSize * 1.5
  const rawMiddle = r.top + px(cs.borderTopWidth) + px(cs.paddingTop) - ta.scrollTop * z + lineHeight / 2
  // Keep origin inside the visible textarea viewport even when a long draft was scrolled down.
  const clampedMiddle = Math.max(r.top + lineHeight / 2, Math.min(r.bottom - lineHeight / 2, rawMiddle))
  return {
    left: r.left + px(cs.borderLeftWidth) + px(cs.paddingLeft),
    middle: clampedMiddle,
    fontSize,
  }
}

/** Only the latest send flies: its user message lands, its reply follows. */
export function planSendFlight(userId: string, replyId: string, from: FlightSource): void {
  const at = performance.now()
  arrivals.clear()
  arrivals.set(userId, { kind: 'fly', from, at })
  arrivals.set(replyId, { kind: 'follow', at })
}

/** The arrival planned for a message that is mounting; taken once. */
export function takeArrival(id: string): Arrival | null {
  const arrival = arrivals.get(id)
  if (!arrival) return null
  arrivals.delete(id)
  return performance.now() - arrival.at > ARRIVAL_TTL_MS ? null : arrival
}

/**
 * Flies a copy of `pill` (the new bubble, which the caller keeps hidden until `done`)
 * from the composer onto it: the copy starts with its first line over the composer's,
 * at the composer's text size, and lands exactly on the bubble. Its fill, border and
 * shadow are a pseudo-element that fades in on the way (`.qc-fly-ghost` in
 * MessageBubble.vue), so the text stays solid throughout.
 */
export function flyFromComposer(
  pill: HTMLElement,
  text: HTMLElement,
  from: FlightSource,
  done: () => void
): () => void {
  const p = pill.getBoundingClientRect()
  const t = text.getBoundingClientRect()
  if (!p.width || !t.width) {
    done()
    return () => {}
  }
  const z = zoomOf(pill, p)
  const cs = getComputedStyle(text)
  const fontSize = (parseFloat(cs.fontSize) || 13.5) * z
  const lineHeight = (parseFloat(cs.lineHeight) || 0) * z || fontSize * 1.55
  const middle = t.top + lineHeight / 2
  const scale = from.fontSize > 0 ? from.fontSize / fontSize : 1
  // Layout pixels of the copy (its left/top/translate are zoomed like everything else).
  const ghost = pill.cloneNode(true) as HTMLElement
  ghost.classList.add('qc-fly-ghost')
  ghost.setAttribute('aria-hidden', 'true')
  Object.assign(ghost.style, {
    left: `${p.left / z}px`,
    top: `${p.top / z}px`,
    width: `${p.width / z}px`,
    height: `${p.height / z}px`,
    transformOrigin: `${(t.left - p.left) / z}px ${(middle - p.top) / z}px`,
  })
  ghost.style.setProperty(
    '--fly-from',
    `translate(${(from.left - t.left) / z}px, ${(from.middle - middle) / z}px) scale(${scale})`
  )
  document.body.appendChild(ghost)

  let timer = 0
  let finished = false
  const cleanup = (notify: boolean) => {
    if (finished) return
    finished = true
    window.clearTimeout(timer)
    if (ghost.isConnected) ghost.remove()
    if (notify) done()
  }
  ghost.addEventListener('animationend', (e) => {
    // The fill's fade (::before) ends at the same time and reports on the copy too.
    if (e.target === ghost && !e.pseudoElement) cleanup(true)
  })
  timer = window.setTimeout(() => cleanup(true), FLIGHT_MAX_MS)
  return () => cleanup(false)
}
