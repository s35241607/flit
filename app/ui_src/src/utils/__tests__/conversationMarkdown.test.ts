import { describe, expect, it } from 'vitest'
import { conversationToMarkdown, exportFileName } from '../conversationMarkdown'

describe('conversationToMarkdown', () => {
  const ts = new Date(2026, 11, 13, 9, 5).getTime()

  it('quotes questions and keeps answers as markdown', () => {
    const md = conversationToMarkdown('標題', [
      { user: '第一行\n\n第三行', assistant: '**粗體**\n\n```js\nx()\n```', ts, model: 'capi:claude-haiku-5-5' },
    ], '閒聊')
    expect(md).toContain('# 標題\n\n_閒聊 · 2026-12-13 09:05_')
    expect(md).toContain('**問** · 2026-12-13 09:05 · `capi:claude-haiku-5-5`')
    expect(md).toContain('> 第一行\n>\n> 第三行')
    expect(md).toContain('**答**\n\n**粗體**\n\n```js\nx()\n```\n')
  })

  it('strips translation tags and marks attachment-only questions', () => {
    const md = conversationToMarkdown('t', [
      { user: '', assistant: '[MAIN lang=en]Hello[/MAIN]', attachments: ['a.png', 'b.pdf'] },
    ])
    expect(md).toContain('> （附件）')
    expect(md).toContain('附件：a.png、b.pdf')
    expect(md).toContain('\nHello\n')
    expect(md).not.toContain('[MAIN')
  })
})

describe('exportFileName', () => {
  it('removes characters Windows refuses and trailing dots', () => {
    const ts = new Date(2026, 0, 2).getTime()
    expect(exportFileName('a/b:c*d?  "e".', ts)).toBe('Flit-2026-01-02-a b c d e.md')
    expect(exportFileName('', ts)).toBe('Flit-2026-01-02.md')
  })
})

describe('an exported answer', () => {
  it('keeps the blank lines of its code', () => {
    const code = '```py\na = 1\n\n\ndef b(): ...\n```'
    expect(conversationToMarkdown('t', [{ user: 'q', assistant: code }])).toContain(code)
  })

  it('has a file name without half an emoji', () => {
    expect(exportFileName('字'.repeat(39) + '😀😀')).toMatch(/字😀\.md$/)
    expect(exportFileName('a\ud83d')).not.toMatch(/[\ud800-\udfff]/)
  })
})

describe('a reply the API cut short', () => {
  it('says so in the export', () => {
    const md = conversationToMarkdown('t', [{ user: 'q', assistant: '一半', incomplete: 'length' }])
    expect(md).toContain('一半\n\n_（回覆不完整：已達單次回覆的長度上限。')
    expect(conversationToMarkdown('t', [{ user: 'q', assistant: '全部' }])).not.toContain('不完整')
  })
})
