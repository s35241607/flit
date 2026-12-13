import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { FRAME_SAMPLES, FramePacer, MAX_ROUNDS, WARMUP_FRAMES, frameMedian, framesTooSlow } from '../framePacing'

const at = (ms: number, n = FRAME_SAMPLES) => Array.from({ length: n }, () => ms)

describe('framesTooSlow', () => {
  it('waits for enough frames', () => {
    expect(frameMedian(at(50, FRAME_SAMPLES - 1))).toBeNull()
    expect(framesTooSlow(at(50, FRAME_SAMPLES - 1))).toBe(false)
  })

  it('passes 60 Hz and 120 Hz, and fails below about 33 fps', () => {
    expect(framesTooSlow(at(16.7))).toBe(false)
    expect(framesTooSlow(at(8.3))).toBe(false)
    expect(framesTooSlow(at(41))).toBe(true)
  })

  it('leaves out gaps and judges by the median, not a few hitches', () => {
    const smooth = [...at(16.7), 400, 900, 120, 90, 80]
    expect(framesTooSlow(smooth)).toBe(false)
    expect(frameMedian([...at(16.7), 5000])).toBeCloseTo(16.7)
  })
})

describe('FramePacer', () => {
  let callbacks: FrameRequestCallback[] = []
  let now = 0
  beforeEach(() => {
    callbacks = []
    now = 0
    vi.stubGlobal('requestAnimationFrame', (cb: FrameRequestCallback) => callbacks.push(cb))
    vi.stubGlobal('cancelAnimationFrame', () => {
      callbacks = []
    })
  })
  afterEach(() => vi.unstubAllGlobals())

  function run(frames: number, step: number) {
    for (let i = 0; i < frames && callbacks.length; i++) {
      now += step
      callbacks.shift()!(now)
    }
  }

  it('reports slow once, after the warm-up, and stops', () => {
    const verdicts: Array<[boolean, number]> = []
    const pacer = new FramePacer(() => true, (slow, ms) => verdicts.push([slow, ms]))
    pacer.start()
    run(WARMUP_FRAMES + FRAME_SAMPLES + 5, 45)
    expect(verdicts).toEqual([[true, 45]])
    expect(callbacks).toHaveLength(0)
    pacer.start() // a slow verdict is final
    expect(callbacks).toHaveLength(0)
  })

  it('stops sampling a fast PC after a few rounds', () => {
    const verdicts: boolean[] = []
    const pacer = new FramePacer(() => true, (slow) => verdicts.push(slow))
    pacer.start()
    run((WARMUP_FRAMES + FRAME_SAMPLES) * (MAX_ROUNDS + 1), 16)
    expect(verdicts).toEqual(Array(MAX_ROUNDS).fill(false))
    expect(callbacks).toHaveLength(0)
  })

  it('counts nothing while inactive (hidden, in the background)', () => {
    let active = false
    const verdicts: boolean[] = []
    const pacer = new FramePacer(() => active, (slow) => verdicts.push(slow))
    pacer.start()
    run(FRAME_SAMPLES * 3, 100)
    expect(verdicts).toEqual([])
    active = true
    run(WARMUP_FRAMES + FRAME_SAMPLES + 1, 16)
    expect(verdicts).toEqual([false])
  })
})
