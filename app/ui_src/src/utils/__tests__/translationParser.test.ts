import { describe, expect, it } from 'vitest'
import { parseTranslation, stripStreamingTags } from '../translationParser'

describe('parseTranslation', () => {
  it('parses a main translation with notes', () => {
    const res = parseTranslation('[MAIN lang=en-US]Hello there[/MAIN]\n- 語氣自然')
    expect(res.structured).toBe(true)
    expect(res.main).toMatchObject({ kind: 'main', text: 'Hello there', lang: 'en-US' })
    expect(res.notes).toContain('語氣自然')
  })

  it('parses word items and alternatives with their notes', () => {
    const res = parseTranslation(
      '[ITEM lang=zh-TW]蘋果[/ITEM] — 水果\n[ALT lang=en-US]Hi[/ALT] — casual'
    )
    expect(res.items).toHaveLength(1)
    expect(res.items[0]).toMatchObject({ text: '蘋果', note: '水果' })
    expect(res.alts[0]).toMatchObject({ text: 'Hi', note: 'casual' })
  })

  it('ignores a placeholder in place of a translation', () => {
    const parsed = parseTranslation('[MAIN lang=en-US]...[/MAIN]\n我還沒有收到要翻譯的內容。')
    expect(parsed.structured).toBe(false)
    expect(parseTranslation('[MAIN lang=en-US]…[/MAIN]').structured).toBe(false)
    expect(parseTranslation('[MAIN lang=ja-JP]了解[/MAIN]').main?.text).toBe('了解')
  })

  it('treats replies without closing tags as plain text', () => {
    expect(parseTranslation('[MAIN lang=en-US]unterminated').structured).toBe(false)
    expect(parseTranslation('just text').structured).toBe(false)
  })

  it('stays fast on huge replies full of unclosed tags', () => {
    const big = '[MAIN '.repeat(5000) + '[/MAIN]'
    const t0 = performance.now()
    parseTranslation(big)
    expect(performance.now() - t0).toBeLessThan(200)
  })
})

describe('stripStreamingTags', () => {
  it('removes tags but keeps the text', () => {
    expect(stripStreamingTags('[MAIN lang=en-US]Hi[/MAIN]')).toBe('Hi')
  })
})
