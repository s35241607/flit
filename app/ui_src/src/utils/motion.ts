import type { MotionLevel, ThemeSkin } from '../types'

/**
 * The level the UI actually runs at: the system "reduce motion" preference and the
 * high-contrast theme lower the user's choice to 'reduced', never raise it.
 */
export function resolveMotion(
  level: MotionLevel | string | undefined,
  theme: string,
  systemReduced: boolean
): MotionLevel {
  if (level === 'off') return 'off'
  if (level === 'reduced' || systemReduced || theme === 'contrast') return 'reduced'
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
