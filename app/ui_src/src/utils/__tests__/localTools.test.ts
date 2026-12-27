import { describe, expect, it } from 'vitest'
import {
  analyzeJson,
  base64Decode,
  base64Encode,
  calcExpression,
  convertColor,
  convertTimestamp,
  countChars,
  decodeJwt,
  detectInstantSuggestions,
  evaluateMathExpr,
  expandPluginTemplate,
} from '../localTools'

describe('evaluateMathExpr', () => {
  it('follows operator precedence and parentheses', () => {
    expect(evaluateMathExpr('1 + 2 * 3')).toBe(7)
    expect(evaluateMathExpr('(1 + 2) * 3')).toBe(9)
    expect(evaluateMathExpr('10 / 4')).toBe(2.5)
    expect(evaluateMathExpr('-3 + 5')).toBe(2)
  })

  it('rejects anything that is not arithmetic instead of executing it', () => {
    ;(globalThis as Record<string, unknown>).__pwned = false
    for (const evil of [
      'globalThis.__pwned = true',
      'alert(1)',
      'constructor.constructor("return 1")()',
      '1; __pwned = true',
      '`${1}`',
    ]) {
      expect(evaluateMathExpr(evil)).toBeNull()
    }
    expect((globalThis as Record<string, unknown>).__pwned).toBe(false)
  })

  it('returns null for empty or unbalanced input', () => {
    expect(evaluateMathExpr('')).toBeNull()
    expect(evaluateMathExpr('(1 + 2')).toBeNull()
  })

  it('reads full-width characters and printed operators', () => {
    expect(evaluateMathExpr('１＋２')).toBe(3)
    expect(evaluateMathExpr('3×4÷2')).toBe(6)
    expect(evaluateMathExpr('（１，２８０\u3000－\u300080）×１．０５')).toBe(1260)
    expect(evaluateMathExpr('５ − 7')).toBe(-2)
    expect(evaluateMathExpr('２＊＊３')).toBe(8)
    expect(evaluateMathExpr('ｍａｘ（1，2）')).toBe(2)
  })

  it('does not guess at characters that mean something else', () => {
    expect(evaluateMathExpr('3²')).toBeNull()
    expect(evaluateMathExpr('３×')).toBeNull()
    expect(evaluateMathExpr('ａｌｅｒｔ（１）')).toBeNull()
  })

  it('starts at a half-width or a full-width equals sign', () => {
    expect(calcExpression('= 1+2')).toBe(' 1+2')
    expect(calcExpression('＝１＋２')).toBe('１＋２')
    expect(calcExpression('=')).toBeNull()
    expect(calcExpression('1+2')).toBeNull()
    expect(detectInstantSuggestions('＝３×４', [])[0]?.copyValue).toBe('12')
    expect(detectInstantSuggestions('＝３×４', [], ['calc'])).toEqual([])
  })
})

describe('convertColor', () => {
  const values = (raw: string) => convertColor(raw)?.items.map((i) => i.value)

  it('keeps every transparency, through the hex, rgba and hsla it gives', () => {
    for (let alpha = 0; alpha < 255; alpha++) {
      const hex = `#112233${alpha.toString(16).padStart(2, '0').toUpperCase()}`
      const [asHex, asRgb, asHsl] = values(hex)!
      expect(asHex).toBe(hex)
      expect(values(asRgb)![0]).toBe(hex)
      expect(values(asHsl)![0].slice(7)).toBe(hex.slice(7))
    }
  })

  it('writes the alpha as short as it can be', () => {
    expect(values('#11223344')![1]).toBe('rgba(17, 34, 51, 0.267)')
    expect(values('#11223380')![1]).toBe('rgba(17, 34, 51, 0.5)')
    expect(values('#112233FF')).toEqual(values('#112233'))
  })
})

describe('base64', () => {
  it('round-trips UTF-8 text', () => {
    const text = '你好 world ✓'
    expect(base64Decode(base64Encode(text))).toBe(text)
  })

  it('returns null for invalid input', () => {
    expect(base64Decode('***not base64***')).toBeNull()
  })
})

describe('decodeJwt', () => {
  it('decodes header and payload without verifying', () => {
    const b64url = (o: object) =>
      btoa(JSON.stringify(o)).replace(/=+$/, '').replace(/\+/g, '-').replace(/\//g, '_')
    const token = `${b64url({ alg: 'HS256', typ: 'JWT' })}.${b64url({ sub: 'abc', exp: 2000000000 })}.sig`
    const res = decodeJwt(token)
    expect(res).not.toBeNull()
    const text = JSON.stringify(res)
    expect(text).toContain('HS256')
    expect(text).toContain('abc')
  })

  it('ignores text that is not a JWT', () => {
    expect(decodeJwt('hello world')).toBeNull()
  })
})

describe('convertTimestamp', () => {
  it('understands seconds and milliseconds', () => {
    expect(JSON.stringify(convertTimestamp('1700000000'))).toContain('2023')
    expect(JSON.stringify(convertTimestamp('1700000000000'))).toContain('2023')
  })
})

describe('expandPluginTemplate', () => {
  it('substitutes the input', () => {
    expect(expandPluginTemplate('翻譯：{input}', 'abc')).toContain('abc')
  })
})

describe('analyzeJson', () => {
  it('keeps numbers JavaScript would round', () => {
    const source = '{"id":12345678901234567890,"big":1e400,"n":1.50}'
    const items = analyzeJson(source)?.items ?? []
    expect(items[1].value).toBe('{"id":12345678901234567890,"big":1e400,"n":1.5}')
    expect(items[2].value).toContain('id: number')
  })
})

describe('convertTimestamp', () => {
  it('refuses a day that does not exist', () => {
    expect(convertTimestamp('2026-02-30')).toBeNull()
    expect(convertTimestamp('2028-02-29')).not.toBeNull()
  })
})

describe('countChars', () => {
  // The same texts and numbers as test_count_chars in app/tests/test_capture_edit.py.
  it.each([
    ['The deployment rolled back.', 27],
    ['請把 API 調成 30 秒，謝謝。', 18],
    ['two\nlines\r\n', 8],
    ['', 0],
    ['，。!', 3],
    ['𠮷😀', 2],
  ])('counts characters, spaces and punctuation, no line breaks: %j', (text, count) => {
    expect(countChars(text)).toBe(count)
  })
})
