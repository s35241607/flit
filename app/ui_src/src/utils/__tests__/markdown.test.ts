import { describe, expect, it } from 'vitest'
import { fenceClosed, renderMarkdown, renderMarkdownBlocks } from '../markdown'

describe('renderMarkdown XSS hardening', () => {
  it('escapes raw HTML blocks and inline HTML', () => {
    const html = renderMarkdown('<script>alert(1)</script>\n\nhi <img src=x onerror=alert(1)>')
    expect(html).not.toMatch(/<script/i)
    expect(html).not.toMatch(/<img[^>]*onerror/i)
  })

  it('neutralizes javascript: and data: links', () => {
    for (const href of ['javascript:alert(1)', 'JaVaScRiPt:alert(1)', 'data:text/html,<b>x</b>']) {
      const html = renderMarkdown(`[x](${href})`)
      expect(html).not.toMatch(/href="(?:javascript|data):/i)
    }
  })

  it('keeps http(s) links', () => {
    expect(renderMarkdown('[ok](https://example.com)')).toContain('href="https://example.com"')
  })

  it('escapes HTML inside link labels', () => {
    const html = renderMarkdown('[<img src=x onerror=alert(1)>](https://example.com)')
    expect(html).not.toMatch(/<img/i)
  })

  it('never emits images from markdown', () => {
    expect(renderMarkdown('![x](https://example.com/a.png)')).not.toMatch(/<img/i)
  })
})

describe('renderMarkdownBlocks', () => {
  const doc = '# Title\n\nA paragraph with **bold**.\n\n- one\n- two\n\n```js\nconst x = 1\n```\n\nThe end.'

  it('renders one string per top-level block, joined the same as renderMarkdown', () => {
    const blocks = renderMarkdownBlocks(doc)
    expect(blocks).toHaveLength(5)
    expect(blocks[0]).toContain('<h1>Title</h1>')
    expect(blocks[1]).toContain('<strong>bold</strong>')
    expect(blocks[2]).toContain('<li>one</li>')
    expect(blocks[3]).toContain('class="code-block"')
    expect(blocks.join('')).toBe(renderMarkdown(doc))
  })

  it('keeps earlier blocks identical while the last one grows', () => {
    const a = renderMarkdownBlocks('First paragraph.\n\nSecond, still wri', true)
    const b = renderMarkdownBlocks('First paragraph.\n\nSecond, still writing.', true)
    expect(a[0]).toBe(b[0])
    expect(a[1]).not.toBe(b[1])
  })

  it('does not highlight a code block whose fence is still open while streaming', () => {
    const open = renderMarkdownBlocks('```js\nconst answer = 42\n', true)
    expect(open[0]).not.toContain('hljs-')
    expect(open[0]).toContain('const answer = 42')
    const closed = renderMarkdownBlocks('```js\nconst answer = 42\n```', true)
    expect(closed[0]).toContain('hljs-keyword')
    // The same unfinished text, once the reply has ended, is highlighted.
    expect(renderMarkdownBlocks('```js\nconst answer = 42\n')[0]).toContain('hljs-keyword')
  })

  it('escapes an open code block like a highlighted one would', () => {
    const html = renderMarkdownBlocks('```html\n<script>alert(1)</script>\n', true)[0]
    expect(html).not.toContain('<script>')
    expect(html).toContain('&lt;script&gt;')
  })

  it('highlights PowerShell and batch files instead of guessing', () => {
    expect(renderMarkdown('```powershell\nGet-ChildItem -Path $env:TEMP\n```')).toContain('hljs-built_in')
    expect(renderMarkdown('```bat\n@echo off\nset X=1\n```')).toContain('hljs-')
  })
})

describe('fenceClosed', () => {
  it.each([
    ['```js\nx\n```', true],
    ['```js\nx\n```\n', true],
    ['~~~\nx\n~~~', true],
    ['````\nx\n```', false],
    ['```js\nx\n', false],
    ['```js', false],
    ['```\nx\n~~~', false],
    ['    indented code', true],
  ])('%j -> %s', (raw, closed) => {
    expect(fenceClosed(raw)).toBe(closed)
  })
})
