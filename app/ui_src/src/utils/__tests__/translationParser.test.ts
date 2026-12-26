import { describe, expect, it } from 'vitest'
import { parseTranslation, parseWord, pasteTerm, stripStreamingTags } from '../translationParser'

const WORD = `[WORD lang=en-US]arrogant[/WORD] — /ˈærəɡənt/
[MEAN]傲慢的、自大的[/MEAN] — 形容詞
[EX]He was too arrogant to listen.[/EX] — 他太傲慢，聽不進別人的話。
[SYN]haughty、conceited, haughty[/SYN]
[ANT]humble、modest[/ANT]
[FORM]arrogance（名詞）、arrogantly (副詞)[/FORM]
[USE]語氣負面；想說有自信用 confident。[/USE]`

describe('word entries', () => {
  it('reads every field, as word_card.py does', () => {
    const res = parseTranslation(WORD)
    expect(res.structured).toBe(true)
    expect(res.notes).toBe('')
    expect(res.word).toEqual({
      word: 'arrogant',
      lang: 'en-US',
      sound: '/ˈærəɡənt/',
      means: [{ text: '傲慢的、自大的', pos: '形容詞' }],
      examples: [{ text: 'He was too arrogant to listen.', translation: '他太傲慢，聽不進別人的話。' }],
      synonyms: ['haughty', 'conceited'],
      antonyms: ['humble', 'modest'],
      forms: [{ word: 'arrogance', note: '名詞' }, { word: 'arrogantly', note: '副詞' }],
      usage: '語氣負面；想說有自信用 confident。',
    })
    expect(pasteTerm(res.word!)).toBe('傲慢的')
  })

  it('only grows while it streams and never shows a tag', () => {
    let rows = 0
    for (let end = 0; end <= WORD.length; end++) {
      const got = parseWord(WORD.slice(0, end))
      if (!got) continue
      expect(JSON.stringify(got)).not.toContain('[/')
      expect(got.notes).toBe('')
      const e = got.entry
      const now = e.means.length + e.examples.length + e.synonyms.length + e.antonyms.length + e.forms.length
      expect(now).toBeGreaterThanOrEqual(rows)
      rows = now
    }
    expect(rows).toBe(8)
  })

  it('leaves an entry inside a code block, and other replies, alone', () => {
    expect(parseWord('```\n' + WORD + '\n```')).toBeNull()
    expect(parseWord('[WORD]...[/WORD]')).toBeNull()
    expect(parseTranslation('[ITEM lang=en-US]pride[/ITEM] — 名詞').word).toBeNull()
  })

  it('names the rows in an export', () => {
    const text = stripStreamingTags(WORD)
    expect(text).not.toMatch(/\[\/?[A-Z]/)
    expect(text).toContain('同義：haughty、conceited')
  })
})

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
