/**
 * Frame pacing while a reply streams at full motion (DESIGN.md "Motion"): on a PC whose
 * GPU or CPU cannot keep up (the ink, the composer beam and the markdown re-render all
 * land on those frames), full motion is lowered to reduced for the rest of the session.
 * Sampled only while it streams with the window in front, so nothing runs while idle.
 */

/** A frame slower than this (about 33 fps) counts as slow. */
export const SLOW_FRAME_MS = 30
/** Intervals to collect before a verdict (about 1.5 s at 60 Hz). */
export const FRAME_SAMPLES = 90
/** Frames skipped after sampling (re)starts: the first draw compiles shaders. */
export const WARMUP_FRAMES = 20
/** An interval longer than this is a gap (hidden, throttled, a GC), not a frame. */
export const GAP_MS = 250
/** Verdicts after which a fast PC stops being sampled. */
export const MAX_ROUNDS = 3

/** Median of the intervals, gaps left out; null with fewer than FRAME_SAMPLES of them. */
export function frameMedian(intervals: number[]): number | null {
  const kept = intervals.filter((d) => d > 0 && d < GAP_MS).sort((a, b) => a - b)
  if (kept.length < FRAME_SAMPLES) return null
  return kept[Math.floor(kept.length / 2)]
}

/** True when the median interval is slower than SLOW_FRAME_MS. */
export function framesTooSlow(intervals: number[]): boolean {
  const median = frameMedian(intervals)
  return median !== null && median > SLOW_FRAME_MS
}

/**
 * Collects frame intervals with requestAnimationFrame while `start()`ed and `active()`
 * holds, and reports one verdict per FRAME_SAMPLES intervals: `onVerdict(slow, median)`.
 * After a slow verdict, or MAX_ROUNDS fast ones, it never samples again.
 */
export class FramePacer {
  private frame = 0
  private last = 0
  private skip = WARMUP_FRAMES
  private intervals: number[] = []
  private rounds = 0
  private done = false

  constructor(
    private readonly active: () => boolean,
    private readonly onVerdict: (slow: boolean, medianMs: number) => void
  ) {}

  start(): void {
    if (this.done || this.frame) return
    this.last = 0
    this.skip = WARMUP_FRAMES
    this.frame = requestAnimationFrame(this.tick)
  }

  stop(): void {
    if (this.frame) cancelAnimationFrame(this.frame)
    this.frame = 0
    this.last = 0
  }

  private tick = (now: number): void => {
    this.frame = 0
    if (!this.active()) {
      this.last = 0 // the gap is not a frame; warm up again when it resumes
      this.skip = WARMUP_FRAMES
    } else if (this.skip > 0) {
      this.skip -= 1
      this.last = now
    } else {
      if (this.last) {
        const dt = now - this.last
        if (dt > 0 && dt < GAP_MS) this.intervals.push(dt)
      }
      this.last = now
      if (this.intervals.length >= FRAME_SAMPLES) {
        const median = frameMedian(this.intervals)
        if (median !== null) {
          const slow = median > SLOW_FRAME_MS
          this.intervals = []
          this.rounds += 1
          if (slow || this.rounds >= MAX_ROUNDS) this.done = true
          this.onVerdict(slow, median)
          if (this.done) return
        }
      }
    }
    this.frame = requestAnimationFrame(this.tick)
  }
}
