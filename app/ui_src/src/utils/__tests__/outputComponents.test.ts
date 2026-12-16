import { describe, expect, it } from 'vitest'
import { OUTPUT_COMPONENTS, snippetState, toggleSnippet } from '../outputComponents'

const table = OUTPUT_COMPONENTS.find((c) => c.id === 'table')!
const card = OUTPUT_COMPONENTS.find((c) => c.id === 'card')!

describe('prompt component lines', () => {
  it('adds a line at the end and takes it out again', () => {
    const base = '你是一位簡潔的助手。\n'
    const on = toggleSnippet(base, table.snippet)
    expect(on).toBe(`你是一位簡潔的助手。\n${table.snippet}`)
    expect(snippetState(on, table)).toBe('on')
    expect(toggleSnippet(on, table.snippet)).toBe('你是一位簡潔的助手。')
  })

  it('starts an empty prompt with the line', () => {
    expect(toggleSnippet('', card.snippet)).toBe(card.snippet)
    expect(toggleSnippet(card.snippet, card.snippet)).toBe('')
  })

  it('takes a line out of the middle with its own line break', () => {
    const prompt = `A\n${table.snippet}\nB`
    expect(toggleSnippet(prompt, table.snippet)).toBe('A\nB')
  })

  it('sees a prompt that asks for a component its own way', () => {
    expect(snippetState('請用 [MAIN lang=en-US]...[/MAIN] 輸出', card)).toBe('covered')
    expect(snippetState('你是助手。', card)).toBe('off')
  })

  it('never lets one line count as another component', () => {
    for (const c of OUTPUT_COMPONENTS)
      for (const other of OUTPUT_COMPONENTS)
        if (other !== c) expect(snippetState(c.snippet, other)).toBe('off')
  })
})
