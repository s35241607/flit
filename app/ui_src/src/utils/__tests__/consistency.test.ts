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

  it('words things one way', () => {
    expect(hits(/／|思考程度|釘選|外部外掛|[\u4e00-\u9fff：]\.\.\./g, withoutComments)).toEqual([])
    // Keys in a hint are written "Ctrl + Shift + C".
    expect(hits(/\((?:Ctrl|Alt|Shift)\+[^)\n]*\)/g, withoutComments)).toEqual([])
  })
})
