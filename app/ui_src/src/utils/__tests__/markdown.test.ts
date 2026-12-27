import { describe, expect, it } from 'vitest'
import { fenceClosed, linkHint, renderMarkdown, renderMarkdownBlocks } from '../markdown'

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

  // marked's own tag tokenizer switches to "raw block" at <kbd>, <pre>, <script> or
  // <style>, and text inside one is emitted unescaped: a tag written so that it is not
  // a CommonMark tag (no space after the name) then reached the page as markup.
  it.each([
    'x <kbd><img/src=x/onerror="alert(1)"></kbd>',
    'x <pre><img/src=x/onerror=alert(1)>',
    'x <script><img/src=x/onerror=alert(1)>',
    'x <style><svg/onload=alert(1)>',
    'x <KBD><iframe/src="javascript:alert(1)">',
    '- item <kbd><img/src=x/onerror=alert(1)>',
    '| a |\n|---|\n| <kbd><img/src=x/onerror=alert(1)> |',
    '> quote <pre><img/src=x/onerror=alert(1)>',
    '**bold <kbd><img/src=x/onerror=alert(1)>**',
  ])('escapes markup after a raw-block tag: %j', (src) => {
    for (const html of [renderMarkdown(src), renderMarkdownBlocks(src, true).join('')]) {
      expect(html).not.toMatch(/<(img|iframe|script|style|kbd)\b|<svg\//i) // (a table has <svg> icons of its own)
      expect(html).toMatch(/&lt;(img|svg|iframe)/i)
    }
  })

  it('takes a link only with a full http(s):// address', () => {
    expect(renderMarkdown('[x](http:evil)')).toContain('href="#"')
    expect(renderMarkdown('[x](https:/evil)')).toContain('href="#"')
    expect(renderMarkdown('[x](HTTPS://Example.com/a)')).toContain('href="HTTPS://Example.com/a"')
  })
})

describe('link hints', () => {
  const titles = (src: string) => [...renderMarkdown(src).matchAll(/<a [^>]*?title="([^"]*)"/g)].map((m) => m[1])

  it('are the address, whatever the link says', () => {
    expect(titles('[文件](https://example.com/a)')).toEqual(['https://example.com/a'])
    expect(titles('[文件](https://example.com/a "說明")')).toEqual(['https://example.com/a'])
    expect(titles('[文件][r]\n\n[r]: https://example.com/a "說明"')).toEqual(['https://example.com/a'])
    expect(titles('https://example.com/a')).toEqual(['https://example.com/a'])
  })

  it('are escaped', () => {
    expect(renderMarkdown('[x](<https://example.com/?a=1&b="onmouseover=x>)')).toContain(
      'title="https://example.com/?a=1&amp;b=%22onmouseover=x"'
    )
  })

  it('show the address as the browser resolves it', () => {
    expect(linkHint('HTTPS://Example.com')).toBe('https://example.com/')
    expect(linkHint('https://例子.example/')).toBe('https://xn--fsqu00a.example/')
    expect(linkHint('https://example.com/\u202Ea')).toBe('https://example.com/%E2%80%AEa')
    expect(linkHint('https://example.com\\@example.org/')).toBe('https://example.com/@example.org/')
  })

  it('say the host first when a user name stands before it', () => {
    expect(linkHint('https://name@example.org/a')).toBe('連到 example.org\nhttps://name@example.org/a')
  })

  it('cut a long address after its host', () => {
    const cut = linkHint(`https://example.com/${'a'.repeat(500)}`)
    expect(cut).toHaveLength(201)
    expect(cut.endsWith('…')).toBe(true)
    const host = `${'a.'.repeat(120)}example.org`
    expect(linkHint(`https://${host}/path`)).toBe(`https://${host}…`)
  })

  it('leave a link that cannot be opened without one', () => {
    for (const src of ['[x](javascript:alert(1) "說明")', '[x](https:// "說明")', '[x](/a "說明")']) {
      expect(renderMarkdown(src)).toContain('href="#"')
      expect(titles(src)).toEqual([])
    }
  })
})

describe('streaming in steps', () => {
  // What a fresh render of the same text gives (a finished render forgets the prefix
  // kept from the last streaming one).
  const fresh = (text: string) => {
    renderMarkdownBlocks('reset')
    return renderMarkdownBlocks(text, true)
  }
  const docs = [
    '# Title\n\nFirst paragraph with **bold**.\n\nSecond one.\n\n- a\n- b\n\nAfter the list.\n\n```js\nconst x = 1\n\nconst y = 2\n```\n\nLast words.',
    'Intro.\n\n    indented code\n\n    more of the same block\n\nText.\n\n---\n\n| a | b |\n|---|---|\n| 1 | 2 |\n\nDone.',
    'One.\n\nTwo with a [link][ref].\n\nThree.\n\n[ref]: https://example.com\n\nFour.',
    '> quote\n\n1. one\n\n   ```py\n   x = 1\n   ```\n\n2. two\n\nTail paragraph.\n\nSetext\n======\n\nEnd.',
    'A\r\n\r\nB\r\n\r\n```\r\ncode\r\n```\r\n\r\nC',
  ]

  it.each(docs.map((d, i) => [i, d] as const))('gives the same blocks as a fresh render: doc %i', (_i, doc) => {
    for (const step of [1, 3, 7]) {
      renderMarkdownBlocks('reset')
      const grown: string[][] = []
      const cuts: number[] = []
      for (let end = step; end < doc.length + step; end += step) {
        const cut = Math.min(end, doc.length)
        cuts.push(cut)
        grown.push(renderMarkdownBlocks(doc.slice(0, cut), true))
      }
      cuts.forEach((cut, k) => expect(grown[k], `step ${step}, cut at ${cut}`).toEqual(fresh(doc.slice(0, cut))))
    }
    expect(renderMarkdownBlocks(doc).join('')).toBe(renderMarkdown(doc))
  })

  it('renders another reply right after one that was streaming', () => {
    renderMarkdownBlocks('Shared start.\n\nSecond block.\n\nThird', true)
    const other = 'Shared start.\n\nSomething else entirely.\n\nMore'
    expect(renderMarkdownBlocks(other, true)).toEqual(fresh(other))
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

  it('highlights languages that are only used when a block names them', () => {
    expect(renderMarkdown('```kotlin\nfun main() { val x = 1 }\n```')).toContain('hljs-keyword')
    expect(renderMarkdown('```swift\nlet x = 1\nfunc f() -> Int { return x }\n```')).toContain('hljs-keyword')
    expect(renderMarkdown('```ruby\ndef hello\n  puts "hi"\nend\n```')).toContain('hljs-keyword')
    expect(renderMarkdown('```lua\nlocal x = 1\n```')).toContain('hljs-keyword')
    expect(renderMarkdown('```r\nx <- function(a) a + 1\n```')).toContain('hljs-')
    expect(renderMarkdown('```makefile\nall: build\n\techo done\n```')).toContain('hljs-')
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

describe('a reply cut through an emoji', () => {
  it('still renders its code block', () => {
    expect(renderMarkdown('```js\nx \ud83d\n```')).toContain('code-block')
  })
})

describe('<br>', () => {
  it('breaks the line, in a table cell too, and lets nothing else through', () => {
    expect(renderMarkdown('| a |\n|---|\n| x<br>y<BR/>z |')).toContain('x<br>y<br>z')
    expect(renderMarkdown('`<br>`')).toContain('&lt;br&gt;')
    expect(renderMarkdown('a<br onclick=alert(1)>b')).not.toMatch(/<br onclick/i)
  })
})
