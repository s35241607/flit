import { Marked, type Token, type Tokens } from 'marked'
import { TABLE_FILTER_MIN_ROWS } from './replyTable'
import { chartable } from './replyChart'
import { FOLD_MIN_LINES, LINE_NUMBERS_MIN, codeExtension, lineCount, lineNumbers } from './codeBlock'
// The "common" build (~37 languages) keeps the single-file bundle ~half the size of
// the full 190-language import and makes highlightAuto far cheaper while streaming.
import hljs from 'highlight.js/lib/common'
// Not in the common build, and common on Windows: a ```powershell block was detected
// as Perl by highlightAuto (wrong colours, and the slowest path).
import powershell from 'highlight.js/lib/languages/powershell'
import dos from 'highlight.js/lib/languages/dos'
import dockerfile from 'highlight.js/lib/languages/dockerfile'

hljs.registerLanguage('powershell', powershell)
hljs.registerLanguage('dos', dos)
hljs.registerLanguage('dockerfile', dockerfile)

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
    else if (text.length <= AUTO_DETECT_MAX) html = hljs.highlightAuto(text).value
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

const marked = new Marked({
  gfm: true,
  breaks: true,
})

marked.use({
  renderer: {
    // Prevent raw HTML injection (XSS -> pywebview bridge hardening)
    html({ text }: { text: string }) {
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
      const encodedRaw = encodeURIComponent(text)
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
      { href, title, tokens }: { href: string; title?: string | null; tokens: unknown[] }
    ) {
      const safeHref = /^https?:/i.test(href) ? escapeHtml(href) : '#'
      const titleAttr = title ? ` title="${escapeHtml(title)}"` : ''
      return `<a href="${safeHref}" target="_blank" rel="noopener noreferrer"${titleAttr}>${this.parser.parseInline(tokens)}</a>`
    },
  },
})

// Rendered top-level blocks by type and source: a streaming reply renders only its
// last block again, and a list mounted again (switching topics, a theme change) reuses
// every block it had.
const blockCache = new Lru<string>(600)

/**
 * The markdown as HTML, one string per top-level block (paragraph, list, code block...),
 * so a caller can replace only the blocks that changed. `streaming`: the last block is
 * still being written; it is never cached, and a code block whose fence is still open
 * is shown escaped, without highlighting. Joined, the blocks equal `marked.parse(raw)`.
 */
export function renderMarkdownBlocks(raw: string, streaming = false): string[] {
  if (!raw) return []
  let tokens: Token[]
  try {
    tokens = marked.lexer(raw)
  } catch {
    return [`<p>${escapeHtml(raw)}</p>`]
  }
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
    const open = writing && group[0].type === 'code' && !fenceClosed(group[0].raw)
    // A table still being written renders without its bar, so it never takes a finished one's.
    const kind = open ? 'open' : writing && group[0].type === 'table' ? 'table-writing' : group[0].type
    const key = `${kind}\0${group.map((t) => t.raw).join('')}`
    const hit = blockCache.get(key)
    if (hit !== undefined) return hit
    let html: string
    plainCode = open
    writingBlock = writing
    try {
      html = marked.parser(group)
    } catch {
      html = `<p>${escapeHtml(group.map((t) => t.raw).join(''))}</p>`
    } finally {
      plainCode = false
      writingBlock = false
    }
    if (!writing) blockCache.set(key, html)
    return html
  })
}

export function renderMarkdown(raw: string): string {
  return renderMarkdownBlocks(raw).join('')
}
