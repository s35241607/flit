import { Marked, type Token, type Tokens } from 'marked'
import { TABLE_FILTER_MIN_ROWS } from './replyTable'
import { chartable } from './replyChart'
import { FOLD_MIN_LINES, LINE_NUMBERS_MIN, codeExtension, lineCount, lineNumbers } from './codeBlock'
import { wellFormed } from './webShortcuts'
// highlight.js core with the languages registered below, instead of its "common" build
// (37) or the full import (190): a smaller single-file bundle. A block that names no
// language is detected among AUTO_LANGUAGES only (detection tries every grammar it is
// given, on every block while a reply streams); the others colour a block that names them.
import hljs from 'highlight.js/lib/core'
import bash from 'highlight.js/lib/languages/bash'
import c from 'highlight.js/lib/languages/c'
import cpp from 'highlight.js/lib/languages/cpp'
import csharp from 'highlight.js/lib/languages/csharp'
import css from 'highlight.js/lib/languages/css'
import diff from 'highlight.js/lib/languages/diff'
import dockerfile from 'highlight.js/lib/languages/dockerfile'
import dos from 'highlight.js/lib/languages/dos'
import go from 'highlight.js/lib/languages/go'
import ini from 'highlight.js/lib/languages/ini'
import java from 'highlight.js/lib/languages/java'
import javascript from 'highlight.js/lib/languages/javascript'
import json from 'highlight.js/lib/languages/json'
import kotlin from 'highlight.js/lib/languages/kotlin'
import lua from 'highlight.js/lib/languages/lua'
import makefile from 'highlight.js/lib/languages/makefile'
import markdown from 'highlight.js/lib/languages/markdown'
import php from 'highlight.js/lib/languages/php'
import plaintext from 'highlight.js/lib/languages/plaintext'
import powershell from 'highlight.js/lib/languages/powershell'
import python from 'highlight.js/lib/languages/python'
import r from 'highlight.js/lib/languages/r'
import ruby from 'highlight.js/lib/languages/ruby'
import rust from 'highlight.js/lib/languages/rust'
import scss from 'highlight.js/lib/languages/scss'
import shell from 'highlight.js/lib/languages/shell'
import sql from 'highlight.js/lib/languages/sql'
import swift from 'highlight.js/lib/languages/swift'
import typescript from 'highlight.js/lib/languages/typescript'
import xml from 'highlight.js/lib/languages/xml'
import yaml from 'highlight.js/lib/languages/yaml'

hljs.registerLanguage('bash', bash)
hljs.registerLanguage('c', c)
hljs.registerLanguage('cpp', cpp)
hljs.registerLanguage('csharp', csharp)
hljs.registerLanguage('css', css)
hljs.registerLanguage('diff', diff)
hljs.registerLanguage('dockerfile', dockerfile)
hljs.registerLanguage('dos', dos)
hljs.registerLanguage('go', go)
hljs.registerLanguage('ini', ini)
hljs.registerLanguage('java', java)
hljs.registerLanguage('javascript', javascript)
hljs.registerLanguage('json', json)
hljs.registerLanguage('markdown', markdown)
hljs.registerLanguage('php', php)
hljs.registerLanguage('plaintext', plaintext)
hljs.registerLanguage('powershell', powershell)
hljs.registerLanguage('python', python)
hljs.registerLanguage('rust', rust)
hljs.registerLanguage('scss', scss)
hljs.registerLanguage('sql', sql)
hljs.registerLanguage('typescript', typescript)
hljs.registerLanguage('xml', xml)
hljs.registerLanguage('yaml', yaml)
const AUTO_LANGUAGES = hljs.listLanguages()
// Only for a block that names them (```kotlin): never guessed.
hljs.registerLanguage('kotlin', kotlin)
hljs.registerLanguage('lua', lua)
hljs.registerLanguage('makefile', makefile)
hljs.registerLanguage('r', r)
hljs.registerLanguage('ruby', ruby)
hljs.registerLanguage('shell', shell)
hljs.registerLanguage('swift', swift)

function escapeHtml(str: string): string {
  return str
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;')
    .replace(/'/g, '&#39;')
}

// Inline Lucide icons (12px) for the code-block copy button, which is rendered as an
// HTML string and so can't use the Vue icon components.
const SVG_ATTRS =
  'xmlns="http://www.w3.org/2000/svg" width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"'
export const COPY_ICON = `<svg ${SVG_ATTRS}><rect width="14" height="14" x="8" y="8" rx="2" ry="2"/><path d="M4 16c-1.1 0-2-.9-2-2V4c0-1.1.9-2 2-2h10c1.1 0 2 .9 2 2"/></svg>`
export const CHECK_ICON = `<svg ${SVG_ATTRS}><path d="M20 6 9 17l-5-5"/></svg>`
const SEARCH_ICON = `<svg ${SVG_ATTRS}><circle cx="11" cy="11" r="8"/><path d="m21 21-4.3-4.3"/></svg>`
const DOWNLOAD_ICON = `<svg ${SVG_ATTRS}><path d="M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4"/><path d="m7 10 5 5 5-5"/><path d="M12 15V3"/></svg>`
const X_ICON = `<svg ${SVG_ATTRS}><path d="M18 6 6 18"/><path d="m6 6 12 12"/></svg>`
const CHART_ICON = `<svg ${SVG_ATTRS}><path d="M3 3v16a2 2 0 0 0 2 2h16"/><path d="M18 17V9"/><path d="M13 17V5"/><path d="M8 17v-3"/></svg>`
const CHEVRON_ICON = `<svg ${SVG_ATTRS}><path d="m6 9 6 6 6-6"/></svg>`
const TABLE_ALIGN = new Set(['left', 'center', 'right'])

/** A Map kept to its newest `max` entries (a read counts as use). */
class Lru<V> {
  private map = new Map<string, V>()
  constructor(private readonly max: number) {}
  get(key: string): V | undefined {
    const hit = this.map.get(key)
    if (hit !== undefined) {
      this.map.delete(key)
      this.map.set(key, hit)
    }
    return hit
  }
  set(key: string, value: V): void {
    this.map.delete(key)
    if (this.map.size >= this.max) this.map.delete(this.map.keys().next().value as string)
    this.map.set(key, value)
  }
}

// Finished code blocks only (one still being written is not highlighted, see plainCode).
const highlightCache = new Lru<string>(200)
/** Unlabelled code longer than this is not auto-detected: it tries every language. */
const AUTO_DETECT_MAX = 20_000

function highlight(text: string, language: string): string {
  const key = `${language}\0${text}`
  const hit = highlightCache.get(key)
  if (hit !== undefined) return hit
  let html: string
  try {
    if (language && hljs.getLanguage(language)) html = hljs.highlight(text, { language }).value
    else if (text.length <= AUTO_DETECT_MAX) html = hljs.highlightAuto(text, AUTO_LANGUAGES).value
    else html = escapeHtml(text)
  } catch {
    html = escapeHtml(text)
  }
  highlightCache.set(key, html)
  return html
}

// Set while the code block a reply is still writing is rendered: its text is escaped,
// not highlighted. Highlighting it again at every step cost a 5 KB PowerShell block
// ~23 ms a step (auto-detection over every language, as nothing matched its label).
let plainCode = false
// The block being rendered is still streaming (renderMarkdownBlocks): a table shows bare.
let writingBlock = false

/** False for a fenced code block whose closing fence has not arrived yet. */
export function fenceClosed(raw: string): boolean {
  const open = /^ {0,3}(`{3,}|~{3,})/.exec(raw)
  if (!open) return true // indented code: nothing to wait for
  const body = raw.slice(open[0].length).replace(/\s+$/, '')
  const nl = body.lastIndexOf('\n')
  if (nl < 0) return false
  const last = body.slice(nl + 1).trim()
  return last.length >= open[1].length && /^(`+|~+)$/.test(last) && last[0] === open[1][0]
}

/** True when `token` (or the trailing nested block of a list / blockquote) is an unclosed fence. */
function hasOpenFence(token: Token): boolean {
  if (token.type === 'code') return !fenceClosed(token.raw)
  if (token.type === 'blockquote' && 'tokens' in token && Array.isArray(token.tokens) && token.tokens.length) {
    return hasOpenFence(token.tokens[token.tokens.length - 1])
  }
  if (token.type === 'list' && 'items' in token && Array.isArray(token.items) && token.items.length) {
    const lastItem = token.items[token.items.length - 1]
    if (lastItem?.tokens?.length) return hasOpenFence(lastItem.tokens[lastItem.tokens.length - 1])
  }
  return false
}

// Defense-in-depth HTML allowlist sanitizer (runs in browser / WebView2 on newly rendered blocks).
const SAFE_TAGS = new Set([
  'p', 'br', 'hr', 'h1', 'h2', 'h3', 'h4', 'h5', 'h6',
  'ul', 'ol', 'li', 'blockquote', 'pre', 'code', 'span', 'strong', 'em', 'del',
  'a', 'table', 'thead', 'tbody', 'tr', 'th', 'td', 'div', 'label', 'input', 'button',
  'svg', 'path', 'rect', 'circle', 'line', 'polyline',
])
const DROP_WITH_BODY = new Set(['script', 'style', 'iframe', 'object', 'embed', 'template', 'noscript'])
const SAFE_ATTRS = new Set([
  'class', 'title', 'href', 'target', 'rel', 'align', 'start', 'type', 'disabled', 'checked',
  'tabindex', 'aria-sort', 'aria-hidden', 'aria-label', 'placeholder', 'spellcheck', 'autocomplete',
  'aria-pressed', 'data-code', 'data-table-act', 'data-count', 'data-col', 'data-ext', 'data-ln',
  'xmlns', 'width', 'height', 'viewbox', 'fill', 'stroke', 'stroke-width', 'stroke-linecap', 'stroke-linejoin',
  'd', 'x', 'y', 'rx', 'ry', 'cx', 'cy', 'r', 'x1', 'y1', 'x2', 'y2', 'points',
])

let domParser: DOMParser | null = null

function sanitizeBlockHtml(html: string): string {
  if (typeof DOMParser === 'undefined' || !html.includes('<')) return html
  domParser ??= new DOMParser()
  const doc = domParser.parseFromString(html, 'text/html')
  const cleanNode = (parent: Element) => {
    for (const child of Array.from(parent.childNodes)) {
      if (child.nodeType === 8) {
        child.remove()
        continue
      }
      if (child.nodeType !== 1) continue
      const el = child as Element
      const tag = el.tagName.toLowerCase()
      if (DROP_WITH_BODY.has(tag)) {
        el.remove()
        continue
      }
      if (!SAFE_TAGS.has(tag)) {
        const txt = doc.createTextNode(el.textContent || '')
        el.replaceWith(txt)
        continue
      }
      for (const attr of Array.from(el.attributes)) {
        const name = attr.name.toLowerCase()
        if (name.startsWith('on') || !SAFE_ATTRS.has(name)) {
          el.removeAttribute(attr.name)
          continue
        }
        if (name === 'href') {
          const val = attr.value.trim()
          if (val !== '#' && !/^https?:\/\//i.test(val)) {
            el.setAttribute('href', '#')
          }
        }
      }
      if (tag === 'input') {
        const t = (el.getAttribute('type') || '').toLowerCase()
        if (t !== 'checkbox' && !(t === 'text' && el.classList.contains('md-table-q'))) {
          el.remove()
          continue
        }
      }
      cleanNode(el)
    }
  }
  cleanNode(doc.body)
  return doc.body.innerHTML
}

/** A longer address is cut at its end in a link's hint; its host always shows whole. */
const LINK_HINT_MAX = 200

/**
 * What a reply's link says under the pointer: the address a click opens, as the browser
 * resolves it (the same parser gives `link.href`), so a host in other scripts shows in
 * its `xn--` form. An address with a user name before its host (`https://name@host/`)
 * gets a first line with the host alone. Empty for what cannot be opened.
 */
export function linkHint(href: string): string {
  if (!/^https?:\/\//i.test(href)) return ''
  let url: URL
  try {
    url = new URL(href)
  } catch {
    return ''
  }
  // What follows the host starts at its path, and a path is the first "/" after "//".
  const hostEnd = url.href.indexOf('/', url.protocol.length + 2)
  const max = Math.max(LINK_HINT_MAX, hostEnd)
  const address = url.href.length > max ? `${url.href.slice(0, max)}…` : url.href
  return url.username || url.password ? `連到 ${url.host}\n${address}` : address
}

const marked = new Marked({
  gfm: true,
  breaks: true,
})

marked.use({
  tokenizer: {
    // Prevent marked@15's Tokenizer.tag from setting lexer.state.inRawBlock = true on
    // <kbd>/<pre>/<script>/<style>, which otherwise lets malformed tags like
    // `<img/src=x/onerror=...>` bypass HTML escaping inside inlineText().
    tag(src: string) {
      const cap = this.rules.inline.tag.exec(src)
      if (cap) {
        this.lexer.state.inRawBlock = false
        return {
          type: 'html',
          raw: cap[0],
          inLink: this.lexer.state.inLink,
          inRawBlock: false,
          block: false,
          text: cap[0],
        }
      }
      return undefined
    },
    inlineText(src: string) {
      const cap = this.rules.inline.text.exec(src)
      if (cap) {
        return {
          type: 'text',
          raw: cap[0],
          text: cap[0],
          escaped: false,
        }
      }
      return undefined
    },
  },
  renderer: {
    // Prevent raw HTML injection (XSS -> pywebview bridge hardening)
    html({ text }: { text: string }) {
      // Models write <br> for a second line in a table cell: the one tag let through,
      // as our own constant and never with what was written in it.
      if (/^<br\s*\/?>$/i.test(text.trim())) return '<br>'
      return escapeHtml(text)
    },
    image({ text }: { href: string; title?: string | null; text: string }) {
      return escapeHtml(text || '[image]')
    },
    // A code block (DESIGN.md "Code Blocks"): line numbers from LINE_NUMBERS_MIN lines,
    // drawn by CSS from an attribute; once its fence closes, a save button and, past
    // FOLD_MIN_LINES, a fold (utils/codeBlock.ts).
    code({ text, lang }: { text: string; lang?: string }) {
      const language = (lang || '').trim().split(/\s+/)[0]
      const highlighted = plainCode ? escapeHtml(text) : highlight(text, language)
      const displayLang = escapeHtml(language || 'text')
      const encodedRaw = encodeURIComponent(wellFormed(text))
      const lines = lineCount(text)
      const gutter = lines >= LINE_NUMBERS_MIN ? ` data-ln="${lineNumbers(lines)}"` : ''
      const long = !plainCode && lines > FOLD_MIN_LINES
      const ext = codeExtension(language)
      const save = plainCode
        ? ''
        : `<button type="button" class="code-save-btn act-btn ghost" title="存成 .${ext} 檔" data-ext="${ext}">${DOWNLOAD_ICON}<span class="act-label">存檔</span></button>`
      const fold = long
        ? `<button type="button" class="code-fold-btn">${CHEVRON_ICON}<span class="when-folded">展開全部 ${lines} 行</span><span class="when-open">收合</span></button>`
        : ''
      return `
        <div class="code-block${long ? ' long' : ''}">
          <div class="code-block-header">
            <span class="code-lang">${displayLang}</span>
            <span class="code-acts">${save}<button type="button" class="code-copy-btn act-btn ghost" title="複製程式碼" data-code="${encodedRaw}">${COPY_ICON}<span class="act-label">複製</span></button></span>
          </div>
          <pre${gutter}><code class="hljs">${highlighted}</code></pre>${fold}
        </div>
      `
    },
    // A table (DESIGN.md "Reply Tables"): cells through parseInline like every other
    // text. Once it is written it gets a frame, a bar (filter, copy, CSV) and headers that
    // sort, move and size (utils/replyTable.ts); one still streaming is the bare table.
    table(this: { parser: { parseInline(tokens: unknown[]): string } }, token: Tokens.Table) {
      const cell = (c: Tokens.TableCell, tag: 'th' | 'td', attrs = '', end = '') => {
        const align = c.align && TABLE_ALIGN.has(c.align) ? ` align="${c.align}"` : ''
        return `<${tag}${attrs}${align}>${this.parser.parseInline(c.tokens)}${end}</${tag}>`
      }
      // data-col: the column's place in the reply, which stays with it when it moves
      // (a chart keeps each column's colour by it).
      const head = token.header
        .map((c, i) =>
          writingBlock
            ? cell(c, 'th')
            : cell(
                c,
                'th',
                ` data-col="${i}" tabindex="0" aria-sort="none" title="點一下排序，左右拖曳移動欄位"`,
                '<span class="md-col-resize" title="拖曳調整欄寬，連按兩下還原"></span>'
              )
        )
        .join('')
      const body = token.rows.map((row) => `<tr>${row.map((c) => cell(c, 'td')).join('')}</tr>`).join('')
      const table = `<table><thead><tr>${head}</tr></thead>${body ? `<tbody>${body}</tbody>` : ''}</table>`
      if (writingBlock) return `<div class="md-table writing"><div class="md-table-scroll">${table}</div></div>`
      const rows = token.rows.length
      const filter =
        rows >= TABLE_FILTER_MIN_ROWS
          ? `<label class="md-table-filter">${SEARCH_ICON}<input class="md-table-q" type="text" placeholder="篩選 ${rows} 列" aria-label="篩選表格" spellcheck="false" autocomplete="off"><span class="md-table-count" data-count=""></span><button type="button" class="md-table-clear" data-table-act="clear" title="清除篩選 (Esc)">${X_ICON}</button></label>`
          : ''
      // Its numbers can be drawn: decided from the cells' source text (never shown).
      const chart = chartable(
        token.header.map((c) => c.text),
        token.rows.map((row) => row.map((c) => c.text))
      )
        ? `<button type="button" class="md-table-btn act-btn ghost" data-table-act="chart" aria-pressed="false" title="畫成圖表（長條或折線）">${CHART_ICON}<span class="act-label">圖表</span></button>`
        : ''
      return `<div class="md-table"><div class="md-table-bar">${filter}<span class="md-table-acts">${chart}<button type="button" class="md-table-btn act-btn ghost" data-table-act="copy" title="複製表格：貼到 Excel 或試算表會分成儲存格">${COPY_ICON}<span class="act-label">複製</span></button><button type="button" class="md-table-btn act-btn ghost" data-table-act="markdown" title="複製為 Markdown 表格"><span class="act-label">MD</span></button><button type="button" class="md-table-btn act-btn ghost" data-table-act="csv" title="存成 CSV 檔（Excel 可開啟）">${DOWNLOAD_ICON}<span class="act-label">CSV</span></button></span></div><div class="md-table-scroll">${table}</div></div>`
    },
    // `tokens` are rendered through this same hardened renderer; the raw `text` field is
    // unescaped markdown source and must never be interpolated (XSS via link labels).
    link(
      this: { parser: { parseInline(tokens: unknown[]): string } },
      { href, tokens }: { href: string; tokens: unknown[] }
    ) {
      // The hint is always the address; a title written in the reply is never shown.
      const hint = linkHint(href)
      const safeHref = hint ? escapeHtml(href) : '#'
      const titleAttr = hint ? ` title="${escapeHtml(hint)}"` : ''
      return `<a href="${safeHref}" target="_blank" rel="noopener noreferrer"${titleAttr}>${this.parser.parseInline(tokens)}</a>`
    },
  },
})

// Rendered top-level blocks by type and source: a streaming reply renders only its
// last block again, and a list mounted again (switching topics, a theme change) reuses
// every block it had.
const blockCache = new Lru<string>(600)

// Streaming prefix lex cache: avoids re-lexing the entire document from byte 0 on every
// 30 ms chunk when a long reply grows at the end. Only used while streaming === true;
// finished renders always perform a full marked.lexer(raw) pass.
const STREAM_PREFIX_SAFE_TAIL = new Set(['paragraph', 'heading', 'hr', 'code'])
let streamPrefixCache: { prefix: string; blocks: string[] } | null = null

function serializeLinks(links: Record<string, { href: string | null; title: string | null }> | undefined): string {
  if (!links) return ''
  const entries = Object.entries(links)
  if (!entries.length) return ''
  entries.sort((a, b) => (a[0] < b[0] ? -1 : a[0] > b[0] ? 1 : 0))
  return entries.map(([k, v]) => `${k}\x1f${v.href ?? ''}\x1f${v.title ?? ''}`).join('\x1e')
}

function renderTokenGroups(
  tokens: Token[],
  linksKey: string,
  streaming: boolean
): string[] {
  // Consecutive top-level text tokens render as one paragraph (marked's parser joins
  // them), so they stay one block.
  const groups: Token[][] = []
  for (const token of tokens) {
    if (token.type === 'space' || token.type === 'def') continue // render nothing
    const prev = groups[groups.length - 1]
    if (token.type === 'text' && prev?.[0].type === 'text') prev.push(token)
    else groups.push([token])
  }
  return groups.map((group, i) => {
    const writing = streaming && i === groups.length - 1
    const open = writing && hasOpenFence(group[group.length - 1])
    // A table still being written renders without its bar, so it never takes a finished one's.
    const kind = open ? 'open' : writing && group[0].type === 'table' ? 'table-writing' : group[0].type
    const rawGroup = group.map((t) => t.raw).join('')
    const key = linksKey ? `${kind}\0${linksKey}\0${rawGroup}` : `${kind}\0${rawGroup}`
    const hit = blockCache.get(key)
    if (hit !== undefined) return hit
    let html: string
    plainCode = open
    writingBlock = writing
    try {
      html = sanitizeBlockHtml(marked.parser(group))
    } catch {
      html = `<p>${escapeHtml(rawGroup)}</p>`
    } finally {
      plainCode = false
      writingBlock = false
    }
    if (!writing) blockCache.set(key, html)
    return html
  })
}

/**
 * The markdown as HTML, one string per top-level block (paragraph, list, code block...),
 * so a caller can replace only the blocks that changed. `streaming`: the last block is
 * still being written; it is never cached, and a code block whose fence is still open
 * is shown escaped, without highlighting. Joined, the blocks equal `marked.parse(raw)`.
 */
export function renderMarkdownBlocks(raw: string, streaming = false): string[] {
  if (!raw) return []

  if (
    streaming &&
    streamPrefixCache &&
    raw.length > streamPrefixCache.prefix.length &&
    raw.startsWith(streamPrefixCache.prefix)
  ) {
    const tail = raw.slice(streamPrefixCache.prefix.length)
    // Fall back to a full lex if a reference-link definition appears in the tail.
    if (!/^ {0,3}\[[^\]]+\]:/m.test(tail)) {
      try {
        const tailTokens = marked.lexer(tail)
        const tailLinks = serializeLinks((tailTokens as unknown as { links?: Record<string, { href: string | null; title: string | null }> }).links)
        if (!tailLinks) {
          const tailBlocks = renderTokenGroups(tailTokens, '', true)
          const combined = [...streamPrefixCache.blocks, ...tailBlocks]
          // Advance the frozen prefix if more completed blocks have settled in the tail.
          updateStreamPrefixCache(streamPrefixCache.prefix, streamPrefixCache.blocks, tailTokens, tailBlocks)
          return combined
        }
      } catch {
        // fall through to full lex
      }
    }
  }

  let tokens: Token[]
  try {
    tokens = marked.lexer(raw)
  } catch {
    return [`<p>${escapeHtml(raw)}</p>`]
  }
  const linksKey = serializeLinks(
    (tokens as unknown as { links?: Record<string, { href: string | null; title: string | null }> }).links
  )
  const blocks = renderTokenGroups(tokens, linksKey, streaming)
  if (streaming && !linksKey) {
    updateStreamPrefixCache('', [], tokens, blocks)
  } else if (!streaming) {
    streamPrefixCache = null
  }
  return blocks
}

function updateStreamPrefixCache(
  basePrefix: string,
  baseBlocks: string[],
  tokens: Token[],
  blocks: string[]
): void {
  // Freeze everything up to the last safe `space` token that leaves at least 2 tokens
  // mutable at the tail (never freezing after a list/blockquote/table/open code block).
  let cutTokenIdx = -1
  let blockCount = 0
  let cutBlockCount = 0
  for (let i = 0; i < tokens.length - 2; i++) {
    const tok = tokens[i]
    const prev = i > 0 ? tokens[i - 1] : null
    if (tok.type === 'space') {
      // Fenced code only: an indented block goes on after a blank line (its next lines
      // would be lexed as a second block if the text were cut here).
      if (
        prev &&
        STREAM_PREFIX_SAFE_TAIL.has(prev.type) &&
        (prev.type !== 'code' || (/^ {0,3}(`{3,}|~{3,})/.test(prev.raw) && fenceClosed(prev.raw)))
      ) {
        cutTokenIdx = i
        cutBlockCount = blockCount
      }
      continue
    }
    if (tok.type === 'def') continue
    if (tok.type === 'text' && prev?.type === 'text') continue
    blockCount++
  }
  if (cutTokenIdx >= 0 && cutBlockCount > 0) {
    let added = ''
    for (let i = 0; i <= cutTokenIdx; i++) added += tokens[i].raw
    if (added.endsWith('\n\n')) {
      streamPrefixCache = {
        prefix: basePrefix + added,
        blocks: [...baseBlocks, ...blocks.slice(0, cutBlockCount)],
      }
    }
  }
}

export function renderMarkdown(raw: string): string {
  return renderMarkdownBlocks(raw).join('')
}
