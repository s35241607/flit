import { describe, expect, it } from 'vitest'
import { HINT_GAP, HINT_MARGIN, formatHint, placeHint } from '../tooltip'

const keys = (title: string) => formatHint(title).map((row) => row.keys.map((k) => k.text))

describe('formatHint', () => {
  it('turns a trailing shortcut into keycaps', () => {
    expect(formatHint('複製並貼回原本視窗 (Ctrl + Shift + V)')).toEqual([
      {
        label: '複製並貼回原本視窗',
        keys: [
          { kind: 'key', text: 'Ctrl' },
          { kind: 'key', text: 'Shift' },
          { kind: 'key', text: 'V' },
        ],
      },
    ])
    expect(keys('允許 (Ctrl+Shift+Y)')).toEqual([['Ctrl', 'Shift', 'Y']])
    expect(keys('關閉 (Esc)')).toEqual([['Esc']])
    expect(keys('展開使用額度 (Q)')).toEqual([['Q']])
  })

  it('reads + and - as keys after a joining +', () => {
    expect(keys('放大介面 (Ctrl + +)')).toEqual([['Ctrl', '+']])
    expect(keys('縮小介面 (Ctrl + -)')).toEqual([['Ctrl', '-']])
    expect(formatHint('重設縮放為 100% (Ctrl + 0)')[0].label).toBe('重設縮放為 100%')
  })

  it('keeps 或 between alternatives', () => {
    expect(formatHint('所有快捷鍵 (F1 或 Ctrl + /)')[0].keys).toEqual([
      { kind: 'key', text: 'F1' },
      { kind: 'sep', text: '或' },
      { kind: 'key', text: 'Ctrl' },
      { kind: 'key', text: '/' },
    ])
  })

  it('leaves parentheses that are not a shortcut as text', () => {
    for (const title of [
      '切換風格主題（目前：Midnight）',
      '清空對話 (/clear)',
      '放大（也可雙擊標題列）',
      '附加檔案（也可拖放或 Ctrl+V 貼上）',
      '(Esc)',
    ]) {
      expect(formatHint(title)).toEqual([{ label: title, keys: [] }])
    }
  })

  it('gives each line its own row', () => {
    const rows = formatHint('切換模型 (Ctrl + M)\n切換思考程度 (Ctrl + Shift + E)\n')
    expect(rows.map((r) => r.label)).toEqual(['切換模型', '切換思考程度'])
    expect(rows.map((r) => r.keys.length)).toEqual([2, 3])
  })

  it('passes markup through untouched (it is set as text)', () => {
    const title = '<img src=x onerror=alert(1)> (Ctrl + C)'
    expect(formatHint(title)[0].label).toBe('<img src=x onerror=alert(1)>')
  })
})

describe('an address as a hint', () => {
  it('keeps a trailing "(C)" as part of the address', () => {
    const url = 'https://en.wikipedia.org/wiki/Vitamin_(C)'
    expect(formatHint(url)).toEqual([{ label: url, keys: [] }])
  })
})

describe('placeHint', () => {
  const viewport = { width: 600, height: 400 }
  const size = { width: 120, height: 28 }

  it('centres the bubble above the element', () => {
    const p = placeHint({ left: 280, top: 200, right: 320, bottom: 226 }, size, viewport)
    expect(p.side).toBe('top')
    expect(p.y).toBe(200 - HINT_GAP - size.height)
    expect(p.x).toBe(300 - size.width / 2)
    expect(p.arrowX).toBe(size.width / 2)
  })

  it('goes below an element at the top of the window (the title bar)', () => {
    const p = placeHint({ left: 280, top: 6, right: 307, bottom: 33 }, size, viewport)
    expect(p.side).toBe('bottom')
    expect(p.y).toBe(33 + HINT_GAP)
  })

  it('stays inside the window and still points at the element', () => {
    const right = placeHint({ left: 570, top: 200, right: 597, bottom: 226 }, size, viewport)
    expect(right.x).toBe(viewport.width - HINT_MARGIN - size.width)
    expect(right.x + right.arrowX).toBeCloseTo(583.5)
    const left = placeHint({ left: 0, top: 200, right: 12, bottom: 226 }, size, viewport)
    expect(left.x).toBe(HINT_MARGIN)
    expect(left.arrowX).toBe(10) // the arrow keeps clear of the rounded corner
  })

  it('opens to the right of a rail button, centred on it', () => {
    const p = placeHint({ left: 7, top: 100, right: 39, bottom: 132 }, size, viewport, 'right')
    expect(p.side).toBe('right')
    expect(p.x).toBe(39 + HINT_GAP)
    expect(p.y).toBe(116 - size.height / 2)
    expect(p.arrowY).toBe(size.height / 2)
    // Near the bottom it slides up, and the arrow still points at the button.
    const low = placeHint({ left: 7, top: 380, right: 39, bottom: 396 }, size, viewport, 'right')
    expect(low.y).toBe(viewport.height - HINT_MARGIN - size.height)
    expect(low.y + low.arrowY).toBe(low.y + size.height - 10)
  })

  it('falls back to above or below when there is no room to the right', () => {
    const p = placeHint({ left: 500, top: 200, right: 532, bottom: 232 }, size, viewport, 'right')
    expect(p.side).toBe('top')
  })

  it('takes the roomier side when neither fits', () => {
    const tall = { width: 200, height: 300 }
    expect(placeHint({ left: 0, top: 120, right: 20, bottom: 140 }, tall, viewport).side).toBe('bottom')
    expect(placeHint({ left: 0, top: 290, right: 20, bottom: 310 }, tall, viewport).side).toBe('top')
  })
})
