import { describe, expect, it } from 'vitest'
import {
  analyzeJson,
  base64Decode,
  base64Encode,
  convertTimestamp,
  decodeJwt,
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
