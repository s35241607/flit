import { describe, expect, it } from 'vitest'
import {
  INK_SETTLE_MS,
  ROLL_CELLS,
  ambienceEnabled,
  ambienceKind,
  clusterStart,
  nextInkRuns,
  resolveMotion,
  revealStep,
  rollDigit,
  takeChars,
} from '../motion'
import { THEME_SKINS } from '../../types'

describe('resolveMotion', () => {
  it('keeps the chosen level when nothing lowers it', () => {
    expect(resolveMotion('full', 'midnight', false)).toBe('full')
    expect(resolveMotion('reduced', 'midnight', false)).toBe('reduced')
    expect(resolveMotion('off', 'midnight', false)).toBe('off')
  })

  it('lowers full to reduced for the system preference and the contrast theme', () => {
    expect(resolveMotion('full', 'midnight', true)).toBe('reduced')
    expect(resolveMotion('full', 'contrast', false)).toBe('reduced')
  })

  it('lowers full to reduced when the WebView draws without the GPU', () => {
    expect(resolveMotion('full', 'midnight', false, true)).toBe('reduced')
    expect(resolveMotion('off', 'midnight', false, true)).toBe('off')
  })

  it('never raises off', () => {
    expect(resolveMotion('off', 'contrast', true)).toBe('off')
  })

  it('treats an unknown value as full', () => {
    expect(resolveMotion(undefined, 'midnight', false)).toBe('full')
    expect(resolveMotion('wild', 'midnight', false)).toBe('full')
  })
})

describe('takeChars', () => {
  it('cuts plain text at n', () => {
    expect(takeChars('hello', 2)).toBe('he')
    expect(takeChars('翻譯結果', 3)).toBe('翻譯結')
  })

  it('returns everything or nothing at the bounds', () => {
    expect(takeChars('abc', 10)).toBe('abc')
    expect(takeChars('abc', 0)).toBe('')
  })

  it('never splits a surrogate pair', () => {
    const text = 'a😀b'
    expect(takeChars(text, 2)).toBe('a😀')
    expect(takeChars(text, 3)).toBe('a😀')
  })
})

describe('revealStep', () => {
  it('shows small backlogs in a few steps', () => {
    expect(revealStep(1)).toBe(1)
    expect(revealStep(3)).toBe(3)
    expect(revealStep(5)).toBe(3)
  })

  it('takes about a third of a large backlog', () => {
    expect(revealStep(100)).toBe(30)
    expect(revealStep(1001)).toBe(301)
  })

  it('drains a large chunk in a bounded number of steps', () => {
    let backlog = 10000
    let steps = 0
    while (backlog > 0) {
      backlog -= revealStep(backlog)
      steps++
    }
    // At ~30 steps a second this is well under a second.
    expect(steps).toBeLessThan(30)
  })
})

describe('rollDigit', () => {
  const digitAt = (cell: number) => ((cell % 10) + 10) % 10

  it('rolls up on a rising number, wrapping 9 on to the next 0', () => {
    expect(rollDigit(13, 13, 7, 1)).toEqual({ from: 3, to: 7 })
    expect(rollDigit(19, 19, 0, 1)).toEqual({ from: 9, to: 10 })
    expect(rollDigit(17, 17, 3, 1)).toEqual({ from: 7, to: 13 })
  })

  it('rolls down on a falling number, wrapping 0 back to 9', () => {
    expect(rollDigit(17, 17, 3, -1)).toEqual({ from: 7, to: 3 })
    expect(rollDigit(10, 10, 9, -1)).toEqual({ from: 10, to: 9 })
    expect(rollDigit(13, 13, 7, -1)).toEqual({ from: 13, to: 7 })
  })

  it('stays put when the digit is unchanged', () => {
    expect(rollDigit(15, 15, 5, 1)).toEqual({ from: 5, to: 5 })
  })

  it('carries on from the cell shown mid-roll', () => {
    // Rolling 2 -> 6 (cells 12 -> 16), at 14.5 when the number rises to 8.
    expect(rollDigit(14.5, 16, 8, 1)).toEqual({ from: 4.5, to: 8 })
  })

  it('starts nine cells away when rolls pile up far behind', () => {
    expect(rollDigit(0.5, 18, 7, 1)).toEqual({ from: 8, to: 17 })
  })

  it('treats an unknown position as already there', () => {
    expect(rollDigit(Number.NaN, 12, 4, 1)).toEqual({ from: 4, to: 4 })
  })

  it('keeps every roll inside the strip and ends on the new digit', () => {
    let seed = 42
    const rand = () => (seed = (seed * 48271) % 2147483647) / 2147483647
    let target = 10
    let at = 10
    const bad: string[] = []
    for (let i = 0; i < 5000; i++) {
      const digit = Math.floor(rand() * 10)
      const dir = rand() < 0.5 ? -1 : 1
      const { from, to } = rollDigit(at, target, digit, dir)
      const inStrip = Math.min(from, to) >= 0 && Math.max(from, to) <= ROLL_CELLS - 1
      if (!inStrip || digitAt(to) !== digit || Math.abs(to - from) > 18) {
        bad.push(`${at} ${target} ${digit} ${dir} -> ${from} ${to}`)
      }
      // The next change arrives somewhere along this roll.
      at = from + (to - from) * rand()
      target = to
    }
    expect(bad).toEqual([])
  })
})

describe('ambienceKind', () => {
  it('gives the signature themes their own effect', () => {
    expect(ambienceKind('aurora')).toBe('aurora')
    expect(ambienceKind('sakura-night')).toBe('petals')
    expect(ambienceKind('sakura-light')).toBe('petals')
    expect(ambienceKind('terminal')).toBe('scanlines')
    expect(ambienceKind('cyberpunk')).toBe('neon')
    expect(ambienceKind('midnight')).toBe('stars')
    expect(ambienceKind('oled')).toBe('stars')
  })

  it('keeps the contrast theme still and lets every other theme breathe', () => {
    expect(ambienceKind('contrast')).toBeNull()
    for (const skin of THEME_SKINS) {
      if (skin.id === 'contrast') continue
      expect(ambienceKind(skin.id)).not.toBeNull()
    }
    expect(ambienceKind('matcha')).toBe('breathe')
    expect(ambienceKind('paper')).toBe('breathe')
  })
})

describe('ambienceEnabled', () => {
  it('needs the switch on and full motion', () => {
    expect(ambienceEnabled(true, 'full')).toBe(true)
    expect(ambienceEnabled(true, 'reduced')).toBe(false)
    expect(ambienceEnabled(true, 'off')).toBe(false)
    expect(ambienceEnabled(false, 'full')).toBe(false)
    expect(ambienceEnabled('true', 'full')).toBe(false)
    expect(ambienceEnabled(undefined, 'full')).toBe(false)
  })
})

describe('clusterStart', () => {
  it('keeps plain offsets and clamps at the ends', () => {
    expect(clusterStart('abc', 1)).toBe(1)
    expect(clusterStart('abc', -2)).toBe(0)
    expect(clusterStart('abc', 9)).toBe(3)
  })

  it('never splits a surrogate pair, a skin tone or a ZWJ sequence', () => {
    const thumb = 'ok \u{1F44D}\u{1F3FB}!'
    expect(clusterStart(thumb, 4)).toBe(3)
    expect(clusterStart(thumb, 5)).toBe(3)
    expect(clusterStart(thumb, 7)).toBe(7)
    const family = 'a\u{1F468}\u200D\u{1F469}\u200D\u{1F467}b'
    for (let i = 2; i < family.length - 1; i++) expect(clusterStart(family, i)).toBe(1)
    expect(clusterStart(family, family.length - 1)).toBe(family.length - 1)
  })
})

describe('nextInkRuns', () => {
  it('starts a run for text added after the last render', () => {
    expect(nextInkRuns([], '', 'Hello', 100)).toEqual([{ start: 0, end: 5, at: 100 }])
    const runs = nextInkRuns([{ start: 0, end: 5, at: 100 }], 'Hello', 'Hello world', 130)
    expect(runs).toEqual([
      { start: 0, end: 5, at: 100 },
      { start: 5, end: 11, at: 130 },
    ])
  })

  it('drops runs once they have settled', () => {
    const runs = nextInkRuns([{ start: 0, end: 5, at: 0 }], 'Hello', 'Hello!', INK_SETTLE_MS)
    expect(runs).toEqual([{ start: 5, end: 6, at: INK_SETTLE_MS }])
  })

  it('re-inks from the first change when earlier text changed shape', () => {
    // "**bold" rendered literally, then the closing ** turns it into bold text.
    const prev = 'say **bold'
    const next = 'say bold!'
    const runs = nextInkRuns(
      [
        { start: 0, end: 4, at: 10 },
        { start: 4, end: 10, at: 40 },
      ],
      prev,
      next,
      70
    )
    expect(runs).toEqual([
      { start: 0, end: 4, at: 10 },
      { start: 4, end: 9, at: 70 },
    ])
  })

  it('adds nothing when the text did not grow or change', () => {
    const runs = [{ start: 0, end: 3, at: 5 }]
    expect(nextInkRuns(runs, 'abc', 'abc', 20)).toEqual(runs)
    expect(nextInkRuns([], 'abc', 'ab', 20)).toEqual([])
  })

  it('moves a boundary inside an emoji back to its start', () => {
    const prev = 'hi \u{1F44D}'
    const next = 'hi \u{1F44D}\u{1F3FB} there'
    expect(nextInkRuns([{ start: 0, end: 5, at: 1 }], prev, next, 30)).toEqual([
      { start: 0, end: 3, at: 1 },
      { start: 3, end: next.length, at: 30 },
    ])
  })
})

