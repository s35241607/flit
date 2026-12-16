import { describe, expect, it } from 'vitest'
import type { SearchActivity, ToolCall } from '../../types'
import { placeStep, replyParts, stepFailed, stepLive, stepsSummary, type StepItem } from '../replySteps'
import { linkHost, searchLinksFrom } from '../webSearch'

const search = (id: string, status: SearchActivity['status'] = 'done'): SearchActivity => ({
  id,
  status,
  query: `q ${id}`,
  resultCount: 3,
})

const tool = (id: string, kind: ToolCall['kind'], status: ToolCall['status'] = 'done'): ToolCall => ({
  id,
  name: 'X',
  kind,
  summary: id,
  status,
  labels: [],
  block: '',
  remembered: false,
})

describe('placeStep', () => {
  it('keeps the place where a step started', () => {
    const one = placeStep(undefined, { kind: 'search', id: 's1', at: 6 })
    expect(placeStep(one, { kind: 'search', id: 's1', at: 40 })).toBe(one)
    expect(placeStep(one, { kind: 'tool', id: 't1', at: 6 })).toHaveLength(2)
  })
})

describe('replyParts', () => {
  it('puts each group of steps between the paragraphs where it happened', () => {
    const content = '我先查一下。\n\n今天晴，26 度。'
    const parts = replyParts({
      content,
      searchSteps: [search('s1'), search('s2')],
      steps: [
        { kind: 'search', id: 's1', at: 6 },
        { kind: 'search', id: 's2', at: 6 },
      ],
    })
    expect(parts.map((p) => p.type)).toEqual(['text', 'steps', 'text'])
    expect(parts[0]).toMatchObject({ key: 't0', text: '我先查一下。' })
    expect(parts[1].type === 'steps' && parts[1].items.map((i) => i.id)).toEqual(['s1', 's2'])
    expect(parts[2]).toMatchObject({ key: 't6', text: '\n\n今天晴，26 度。' })
  })

  it('starts with the steps when the reply searched before writing', () => {
    const parts = replyParts({
      content: '\n\n答案。',
      searchSteps: [search('s1')],
      steps: [{ kind: 'search', id: 's1', at: 0 }],
    })
    expect(parts.map((p) => p.type)).toEqual(['steps', 'text'])
  })

  it('keeps a text key while the reply streams on, and a trailing group stays last', () => {
    const before = replyParts({ content: '開頭', steps: [], searchSteps: [] })
    const after = replyParts({
      content: '開頭',
      searchSteps: [search('s1', 'searching')],
      steps: [{ kind: 'search', id: 's1', at: 2 }],
    })
    expect(before[0].key).toBe(after[0].key)
    expect(after[after.length - 1].type).toBe('steps')
  })

  it('groups steps with only blank text between them', () => {
    const parts = replyParts({
      content: 'A\n\n  \n\nB',
      tools: [tool('t1', 'read'), tool('t2', 'command')],
      steps: [
        { kind: 'tool', id: 't1', at: 1 },
        { kind: 'tool', id: 't2', at: 5 },
      ],
    })
    expect(parts.map((p) => p.type)).toEqual(['text', 'steps', 'text'])
  })

  it('puts tool calls without a place first (a conversation reopened from history)', () => {
    const parts = replyParts({ content: '完成了。', tools: [tool('t1', 'write')] })
    expect(parts.map((p) => p.type)).toEqual(['steps', 'text'])
  })

  it('clamps a place past the text and skips steps it cannot find', () => {
    const parts = replyParts({
      content: 'AB',
      searchSteps: [search('s1')],
      steps: [
        { kind: 'search', id: 's1', at: 99 },
        { kind: 'search', id: 'gone', at: 1 },
      ],
    })
    expect(parts.map((p) => p.type)).toEqual(['text', 'steps'])
  })
})

describe('step summaries', () => {
  const items: StepItem[] = [
    { kind: 'search', id: 's1', search: search('s1') },
    { kind: 'search', id: 's2', search: search('s2', 'failed') },
    { kind: 'tool', id: 't1', tool: tool('t1', 'read') },
    { kind: 'tool', id: 't2', tool: tool('t2', 'read', 'asking') },
    { kind: 'tool', id: 't3', tool: tool('t3', 'command', 'blocked') },
  ]

  it('counts by kind in a fixed order', () => {
    expect(stepsSummary(items)).toBe('搜尋網路 2 次、執行 1 個指令、讀取 2 個檔案')
    expect(stepsSummary(items.slice(0, 1))).toBe('搜尋網路')
  })

  it('tells live and failed steps apart', () => {
    expect(items.map(stepLive)).toEqual([false, false, false, true, false])
    expect(items.map(stepFailed)).toEqual([false, true, false, false, true])
  })
})

describe('search links', () => {
  it('keeps http(s) links only, titles on one line', () => {
    const links = searchLinksFrom([
      { title: ' A\n page ', url: 'https://www.example.com/a' },
      { title: 'x', url: 'javascript:alert(1)' },
      { url: 'http://b.example' },
      'nope',
    ])
    expect(links).toEqual([
      { title: 'A page', url: 'https://www.example.com/a' },
      { title: '', url: 'http://b.example' },
    ])
    expect(searchLinksFrom('x')).toEqual([])
  })

  it('names a link by its site', () => {
    expect(linkHost('https://www.example.com/a?b')).toBe('example.com')
    expect(linkHost('not a url')).toBe('')
  })
})
