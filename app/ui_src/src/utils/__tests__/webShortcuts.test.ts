import { describe, expect, it } from 'vitest'
import type { WebShortcut } from '../../types'
import { isRawHttpUrl, matchAutoPatternShortcut, resolveShortcutUrl, wellFormed } from '../webShortcuts'

const sc = (over: Partial<WebShortcut>): WebShortcut => ({
  id: 'x',
  keyword: 'x',
  name: 'x',
  urlTemplate: 'https://example.com/search?q={q}',
  homeUrl: '',
  autoPattern: '',
  ...over,
})

describe('resolveShortcutUrl', () => {
  it('URL-encodes {q}', () => {
    expect(resolveShortcutUrl(sc({}), 'a b&c')).toBe('https://example.com/search?q=a%20b%26c')
  })

  it('keeps path characters for {raw} and drops a leading # for issue links', () => {
    const issue = sc({ urlTemplate: 'https://git.example.com/repo/issues/{raw}' })
    expect(resolveShortcutUrl(issue, '#42')).toBe('https://git.example.com/repo/issues/42')
  })

  it('opens the home page, or the origin, for an empty query', () => {
    expect(resolveShortcutUrl(sc({ homeUrl: 'https://example.com/home' }), '  ')).toBe(
      'https://example.com/home'
    )
    expect(resolveShortcutUrl(sc({}), '')).toBe('https://example.com')
  })
})

describe('matchAutoPatternShortcut', () => {
  const jira = sc({ urlTemplate: 'https://jira.example.com/browse/{raw}', autoPattern: '^[A-Z]+-\\d+$' })

  it('matches the auto pattern', () => {
    expect(matchAutoPatternShortcut('ABC-123', [jira])?.url).toBe('https://jira.example.com/browse/ABC-123')
  })

  it('ignores multi-line text and invalid user regexes', () => {
    expect(matchAutoPatternShortcut('ABC-1\nABC-2', [jira])).toBeNull()
    expect(matchAutoPatternShortcut('ABC-1', [sc({ autoPattern: '([' })])).toBeNull()
  })
})

describe('isRawHttpUrl', () => {
  it('accepts only http(s) URLs', () => {
    expect(isRawHttpUrl('https://example.com/x')).toBe(true)
    expect(isRawHttpUrl('javascript:alert(1)')).toBe(false)
    expect(isRawHttpUrl('file:///C:/x')).toBe(false)
    expect(isRawHttpUrl('see https://example.com')).toBe(false)
  })
})

describe('odd text in a query', () => {
  const raw = { id: 'r', keyword: 'r', name: 'r', urlTemplate: 'https://a.b/{raw}', homeUrl: '', autoPattern: '' }

  it('encodes text cut through an emoji instead of throwing', () => {
    expect(wellFormed('a😀\ud83d')).toBe('a😀\ufffd')
    expect(resolveShortcutUrl(raw, 'x\ud83d')).toBe('https://a.b/x%EF%BF%BD')
  })

  it('takes $& in a raw query as it is', () => {
    expect(resolveShortcutUrl(raw, '$&1')).toBe('https://a.b/$&1')
  })
})
