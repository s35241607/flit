/// <reference types="vite/client" />
import { describe, expect, it } from 'vitest'

// DESIGN.md as checks on the source itself, so a second way of doing the same thing fails
// here instead of showing up as two screens that differ a little.
const sources = import.meta.glob(['../../**/*.{vue,ts,css}', '!../../**/__tests__/**'], {
  query: '?raw',
  import: 'default',
  eager: true,
}) as Record<string, string>

// Still thumbnails with timings and shapes of their own.
const PREVIEW = /(MotionPreview|GlassPreview|ThemeAmbience)\.vue$/

const styleOf = (file: string, text: string) =>
  file.endsWith('.css') ? text : [...text.matchAll(/<style[^>]*>([\s\S]*?)<\/style>/g)].map((m) => m[1]).join('\n')

function hits(pattern: RegExp, pick: (file: string, text: string) => string, skip?: RegExp): string[] {
  return Object.entries(sources)
    .filter(([file]) => !skip?.test(file))
    .flatMap(([file, text]) => [...pick(file, text).matchAll(pattern)].map((m) => `${file}: ${m[0]}`))
}

const withoutComments = (_file: string, text: string) =>
  text.replace(/\/\*[\s\S]*?\*\/|<!--[\s\S]*?-->|(^|\s)\/\/.*$/gm, '$1')

describe('one way of doing each thing', () => {
  it('reads the sources', () => {
    expect(Object.keys(sources).length).toBeGreaterThan(40)
    // vitest blanks stylesheets unless vite.config.ts turns `test.css` on.
    expect(Object.entries(sources).filter(([f, t]) => f.endsWith('.css') && t.length < 1000)).toEqual([])
  })

  it('takes colours from the theme tokens (#000 only inside a mask)', () => {
    const colours = (file: string, text: string) => styleOf(file, text).replace(/#000\b/g, '')
    expect(hits(/#[0-9a-fA-F]{3,8}\b|rgba?\(\s*\d[^)]*\)/g, colours, /main\.css$|(Motion|Glass)Preview\.vue$/)).toEqual([])
  })

  it('times transitions with the motion tokens', () => {
    const declared = (file: string, text: string) =>
      (styleOf(file, text).match(/(?<![\w-])transition:[^;}]+/g) ?? []).join('\n')
    expect(hits(/(?<![\d.])0\.(1\d?|2[0-2]?|3)s/g, declared, PREVIEW)).toEqual([])
  })

  it('shares the modal, spinner, copy and zoom code', () => {
    expect(hits(/background: var\(--scrim\)/g, styleOf)).toHaveLength(1)
    expect(hits(/@keyframes \w*[sS]pin\w*|@keyframes qc-spin/g, styleOf)).toHaveLength(1)
    expect(hits(/classList\.add\('copied'\)/g, withoutComments)).toHaveLength(1)
    expect(hits(/offsetWidth \?/g, withoutComments)).toHaveLength(1)
  })

  // DESIGN.md "Steady Width": pressing something never makes it wider or pushes its neighbours.
  it('keeps the width of a label that changes when pressed', () => {
    // Text swapped in a label (`? '收合' : '展開原文'`) of different lengths needs label-w4.
    const swaps = Object.entries(sources).flatMap(([file, text]) =>
      [...text.matchAll(/<span([^>]*)>\{\{[^}]*\? '([^']*)' : '([^']*)' \}\}<\/span>/g)]
        .filter(([, , a, b]) => a.length !== b.length)
        .filter(([, attrs]) => !/label-w4|key-w/.test(attrs))
        .map((m) => `${file}: ${m[0]}`)
    )
    // Captions of a field or a row, not a control's own label.
    expect(swaps.filter((s) => !/'Prompt' : '內容'|'Python'/.test(s))).toEqual([])
    // A copy button keeps its word and its size: only its icon turns into a check.
    expect(hits(/<span[^>]*>(?:\{\{[^}]*)?已複製/g, withoutComments)).toEqual([])
  })

  it('keeps the room of a scrollbar that can appear', () => {
    // Otherwise the text beside it wraps anew the moment it does. Left out: popups and
    // help whose content is fixed while they are up, and a strip whose bar is hidden.
    const FIXED = /preset-strip|nav-list|skin-menu|tpl-dropdown|(ComputerAccessIntro|ShortcutsHelp|CustomSelect)\.vue/
    const scrollers = Object.entries(sources).flatMap(([file, text]) =>
      [...styleOf(file, text).matchAll(/([^{}]*)\{([^{}]*overflow-y: *auto;[^{}]*)\}/g)]
        .filter(([, , body]) => !body.includes('scrollbar-gutter: stable'))
        .map(([, selector]) => `${file} ${selector.trim().split('\n').pop()}`)
    )
    expect(scrollers.filter((s) => !FIXED.test(s))).toEqual([])
  })

  it('does not animate width-changing properties on hover or press', () => {
    // A size only moves where something opens; a control never does under the pointer.
    const sized = /(?<![\w-])[^{}]*:(?:hover|active)[^{}]*\{[^}]*(?<![\w-])(?:padding|width|font-weight|font-size|letter-spacing|border-width|gap):[^}]*\}/g
    expect(hits(sized, styleOf, PREVIEW)).toEqual([])
  })

  it('names every button for a screen reader', () => {
    const nameless = Object.entries(sources).flatMap(([file, text]) =>
      [...text.split('<style')[0].matchAll(/<button\b((?:[^>"]|"[^"]*")*)>([\s\S]*?)<\/button>/g)]
        .filter(([, attrs, inner]) => !/title=|aria-label=/.test(attrs) && !inner.replace(/<!--[\s\S]*?-->|<[^>]*>/g, '').trim())
        .map(([, attrs]) => `${file}:${attrs.replace(/\s+/g, ' ').slice(0, 80)}`)
    )
    expect(nameless).toEqual([])
  })

  it('words things one way', () => {
    expect(hits(/／|思考程度|釘選|外部外掛|[\u4e00-\u9fff：]\.\.\./g, withoutComments)).toEqual([])
    // Keys in a hint are written "Ctrl + Shift + C".
    expect(hits(/\((?:Ctrl|Alt|Shift)\+[^)\n]*\)/g, withoutComments)).toEqual([])
  })
})

// DESIGN.md "Contrast": every theme's small text can be read on every fill it is drawn on.
describe('contrast of the text colours', () => {
  type Rgb = [number, number, number]
  const css = Object.entries(sources).find(([f]) => f.endsWith('main.css'))![1]
  const themes = [...css.matchAll(/\[data-theme='([\w-]+)'\] \{([^}]*--bg-root:[^}]*)\}/g)].map(([, name, body]) => ({
    name,
    token: (key: string) => body.match(new RegExp(`--${key}:\\s*([^;]+);`))![1],
  }))

  const hex = (v: string) => [1, 3, 5].map((i) => parseInt(v.slice(i, i + 2), 16)) as Rgb
  /** A see-through fill (`rgba()`) laid over a solid one. */
  const over = (fill: string, ground: Rgb) => {
    const [r, g, b, a] = fill.match(/[\d.]+/g)!.map(Number)
    return [r, g, b].map((c, i) => c * a + ground[i] * (1 - a)) as Rgb
  }
  const luminance = (c: Rgb) => {
    const [r, g, b] = c.map((v) => (v / 255 <= 0.04045 ? v / 255 / 12.92 : ((v / 255 + 0.055) / 1.055) ** 2.4))
    return 0.2126 * r + 0.7152 * g + 0.0722 * b
  }
  const contrast = (a: Rgb, b: Rgb) => {
    const [x, y] = [luminance(a), luminance(b)]
    return (Math.max(x, y) + 0.05) / (Math.min(x, y) + 0.05)
  }

  it('finds every theme', () => expect(themes).toHaveLength(18))

  it.each(themes)('$name', ({ token }) => {
    const bg = (key: string) => hex(token(`bg-${key}`))
    const solid = ['root', 'surface', 'elevated', 'popover', 'user-bubble', 'code', 'code-header'].map(bg)
    const lit = ['root', 'surface', 'elevated', 'popover'].flatMap((key) =>
      ['bg-hover', 'bg-active'].map((fill) => over(token(fill), bg(key)))
    )
    const [primary, secondary, muted] = ['primary', 'secondary', 'muted'].map((key) => hex(token(`text-${key}`)))
    const worst = (text: Rgb, grounds: Rgb[]) => Math.min(...grounds.map((g) => contrast(text, g)))

    expect(worst(muted, [...solid, over(token('bg-hover'), bg('surface'))])).toBeGreaterThanOrEqual(4.5)
    expect(worst(secondary, [...solid, ...lit])).toBeGreaterThanOrEqual(4.5)
    // Three levels that can still be told apart.
    const [p, s, m] = [primary, secondary, muted].map((text) => contrast(text, bg('surface')))
    expect(s / m).toBeGreaterThanOrEqual(1.35)
    expect(p / s).toBeGreaterThanOrEqual(1.25)
  })
})
