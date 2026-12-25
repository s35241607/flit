import { describe, expect, it } from 'vitest'
import { QUOTE_MAX, splitQuote, tidyQuote, withQuote } from '../quote'

describe('quoted follow-ups', () => {
  it('survive the trip through the message text', () => {
    for (const quote of ['one line', 'a\n\nb\n  indented', '> already quoted', '- x\n- y']) {
      for (const question of ['why?', 'first\n\nsecond', '> not mine']) {
        expect(splitQuote(withQuote(quote, question))).toEqual({ quote, question })
      }
    }
  })

  it('leave ordinary messages alone', () => {
    for (const text of ['hello', '> just a quote', '>_< hi\n\nthere', '> a\nb', '', 'x\n\n> a\n\nb']) {
      expect(splitQuote(text)).toEqual({ quote: '', question: text })
    }
  })

  it('tidy what the browser selected', () => {
    expect(tidyQuote('\n a  \r\n\n\n\nb\t\n')).toBe(' a\n\nb')
    expect(Array.from(tidyQuote('😀'.repeat(QUOTE_MAX + 5)))).toHaveLength(QUOTE_MAX + 1)
  })
})
