import { zoomOf } from './dom'

/**
 * Tables in a reply (DESIGN.md "Reply Tables"). utils/markdown.ts renders each finished
 * GFM table in a frame with a bar (filter, copy, CSV); MessageBubble hands their clicks,
 * keys and pointer presses here. Sorting and moving columns move the rendered cells,
 * filtering hides rows, sizing sets column widths: the reply's own text never changes.
 * Cells are model output, read as text only.
 */

/** A table with at least this many rows gets a filter box. */
export const TABLE_FILTER_MIN_ROWS = 6

export type SortDir = 'ascending' | 'descending'

const collator = new Intl.Collator('zh-Hant', { numeric: true, sensitivity: 'base' })

// A whole cell that is one number: 1,234 · -5 · 12.5% · NT$300 · NT$-300 · .5
// Requires valid thousands grouping so port lists like "80,443" are not parsed as numbers.
const NUMBER = /^([-+−]?)\s*(?:NT\$|US\$|HK\$|[$¥￥€£])?\s*([-+−]?)\s*((?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?|\.\d+)\s*[%％]?$/
// Cells that say "nothing here".
const BLANK = /^(?:[-–—·.…\s]*|n\/?a|無)$/i

/** The cell's value when the whole cell is one number, else null. */
export function cellNumber(text: string): number | null {
  const m = NUMBER.exec(text.trim())
  if (!m) return null
  if (m[1] && m[2]) return null // reject double sign like "-NT$-300"
  const n = Number(m[3].replace(/,/g, ''))
  if (!Number.isFinite(n)) return null
  const sign = m[1] || m[2]
  return sign === '-' || sign === '−' ? -n : n
}

export function isBlankCell(text: string): boolean {
  return BLANK.test(text.trim())
}

/** Two cells in ascending order: numbers by value and before text, text in natural order
 *  (12/9 before 12/18, 第2 before 第10). */
export function compareCells(a: string, b: string): number {
  const x = cellNumber(a)
  const y = cellNumber(b)
  if (x !== null && y !== null) return x - y
  if (x !== null) return -1
  if (y !== null) return 1
  return collator.compare(a.trim(), b.trim())
}

/** The rows' indexes sorted by one column's cells (stable); blank cells stay last in
 *  both directions. */
export function sortOrder(column: string[], dir: SortDir): number[] {
  const sign = dir === 'ascending' ? 1 : -1
  return column
    .map((_, i) => i)
    .sort((i, j) => {
      const bi = isBlankCell(column[i])
      const bj = isBlankCell(column[j])
      if (bi !== bj) return bi ? 1 : -1
      if (bi) return i - j
      return sign * compareCells(column[i], column[j]) || i - j
    })
}

function fold(text: string): string {
  return text.normalize('NFKC').toLowerCase()
}

/** Whether a row holds every word of the query (case and full-width folded). */
export function rowMatches(cells: string[], query: string): boolean {
  const words = fold(query).split(/\s+/).filter(Boolean)
  if (!words.length) return true
  const text = fold(cells.join('\t'))
  return words.every((w) => text.includes(w))
}

function oneLine(text: string): string {
  return text.replace(/\s+/g, ' ').trim()
}

/** A cell a spreadsheet would run as a formula (=, @, or + / - not starting a number)
 *  gets a leading apostrophe: model output must not become a formula (CSV injection). */
export function sheetCell(text: string): string {
  if (/^[=@\t\r]/.test(text)) return `'${text}`
  if (/^[+-]/.test(text) && cellNumber(text) === null && !/^[-–—]+$/.test(text)) return `'${text}`
  return text
}

/** Rows as tab-separated lines: Excel and Google Sheets paste them as cells. */
export function toTsv(rows: string[][]): string {
  const field = (c: string) => {
    const v = sheetCell(oneLine(c))
    // Excel enters quoted-field mode on a leading quote or merges columns across an
    // unmatched quote; quote those cells so pasted rows keep exact columns.
    const quotes = (v.match(/"/g) || []).length
    if (v.startsWith('"') || quotes % 2 === 1 || /[\t\r\n]/.test(v)) {
      return `"${v.replace(/"/g, '""')}"`
    }
    return v
  }
  return rows.map((row) => row.map(field).join('\t')).join('\n')
}

/** Rows as CSV (RFC 4180, CRLF). */
export function toCsv(rows: string[][]): string {
  const field = (c: string) => {
    const v = sheetCell(oneLine(c))
    return /[",]/.test(v) ? `"${v.replace(/"/g, '""')}"` : v
  }
  return rows.map((row) => row.map(field).join(',')).join('\r\n') + '\r\n'
}

/** Rows as a Markdown table, the first row its header. */
export function toMarkdownTable(rows: string[][]): string {
  if (!rows.length) return ''
  const width = Math.max(...rows.map((r) => r.length))
  const line = (row: string[]) =>
    `| ${Array.from({ length: width }, (_, i) => oneLine(row[i] ?? '').replace(/\\(?=\|)/g, '\\\\').replace(/\|/g, '\\|')).join(' | ')} |`
  return [line(rows[0]), `| ${Array(width).fill('---').join(' | ')} |`, ...rows.slice(1).map(line)].join('\n')
}

// ---- The rendered table (DOM) ----

function cellText(cell: Element | undefined): string {
  if (!cell?.querySelector('br')) return oneLine(cell?.textContent ?? '')
  const copy = cell.cloneNode(true) as Element
  for (const br of copy.querySelectorAll('br')) br.replaceWith(' ') // (textContent joins the lines)
  return oneLine(copy.textContent ?? '')
}

/** The table as shown: its header row and its visible rows, in their current order. */
export function shownRows(table: HTMLTableElement): string[][] {
  const rows: string[][] = []
  const head = table.tHead?.rows[0]
  if (head) rows.push([...head.cells].map(cellText))
  for (const body of table.tBodies)
    for (const tr of body.rows) if (!tr.hidden) rows.push([...tr.cells].map(cellText))
  return rows
}

export function tableIn(el: Element): HTMLTableElement | null {
  return el.closest('.md-table')?.querySelector('table') ?? null
}

/** A header was clicked: ascending, then descending, then the reply's own order. */
export function sortTable(th: HTMLTableCellElement): void {
  const table = th.closest('table')
  const body = table?.tBodies[0]
  const head = table?.tHead?.rows[0]
  if (!table || !body || !head) return
  const now = th.getAttribute('aria-sort')
  const next = now === 'ascending' ? 'descending' : now === 'descending' ? 'none' : 'ascending'
  for (const cell of head.cells) cell.setAttribute('aria-sort', 'none')
  th.setAttribute('aria-sort', next)
  const rows = [...body.rows]
  rows.forEach((tr, i) => {
    if (!tr.dataset.i) tr.dataset.i = String(i) // the first sort sees the reply's order
  })
  const order =
    next === 'none'
      ? rows.map((_, i) => i).sort((i, j) => Number(rows[i].dataset.i) - Number(rows[j].dataset.i))
      : sortOrder(
          rows.map((tr) => cellText(tr.cells[th.cellIndex])),
          next
        )
  body.append(...order.map((i) => rows[i]))
  changed(table)
}

/** The rows or columns shown changed: an open chart draws them again (utils/replyChart.ts). */
function changed(el: Element): void {
  el.closest('.md-table')?.dispatchEvent(new Event('md-table-change'))
}

/** The filter box changed: hide the rows without its words, count the rest. */
export function filterTable(input: HTMLInputElement): void {
  const wrap = input.closest('.md-table')
  const table = wrap?.querySelector('table')
  if (!wrap || !table) return
  let shown = 0
  let total = 0
  for (const body of table.tBodies)
    for (const tr of body.rows) {
      total++
      const ok = rowMatches([...tr.cells].map(cellText), input.value)
      tr.hidden = !ok
      if (ok) shown++
    }
  // The count is drawn from an attribute (CSS content), so the reply's text stays as
  // rendered (ReplyMarkdown keeps text offsets for its ink).
  const filtering = input.value.trim() !== ''
  wrap.querySelector('.md-table-count')?.setAttribute('data-count', filtering ? tableCount(shown, total) : '')
  wrap.classList.toggle('filtering', filtering)
  wrap.classList.toggle('no-match', total > 0 && shown === 0)
  changed(wrap)
}

/** The filter's count while it filters. */
export function tableCount(shown: number, total: number): string {
  return `${shown} / ${total}`
}

/** The filter's ✕: empty it and keep typing there. */
export function clearFilter(wrap: Element): void {
  const input = wrap.querySelector<HTMLInputElement>('.md-table-q')
  if (!input) return
  input.value = ''
  filterTable(input)
  input.focus()
}

// ---- Moving and sizing columns ----

/** Narrowest a column can be dragged to (layout px). */
export const MIN_COLUMN_WIDTH = 48
/** How far a header press moves before it drags its column instead of sorting it. */
const DRAG_START_PX = 5

/** The page's zoom (html { zoom }) as seen by this element: pointer positions are
 *  viewport px, widths layout px. */
/** Where `to` lands a column dragged from `from` among the others: every column moves
 *  in every row, its <col> (width) with it; the header keeps its sort state. */
export function moveColumn(table: HTMLTableElement, from: number, to: number): void {
  if (from === to) return
  const shift = (parent: Element, items: HTMLCollection) => {
    const item = items[from]
    if (!item) return
    item.remove()
    parent.insertBefore(item, items[to] ?? null)
  }
  for (const row of table.rows) shift(row, row.cells)
  const group = table.querySelector(':scope > colgroup')
  if (group) shift(group, group.children)
  changed(table)
}

/** The final place of a column dragged to clientX: how many of the other headers have
 *  their middle to its left. */
export function dropIndex(centers: number[], x: number): number {
  return centers.filter((c) => c < x).length
}

function capture(el: HTMLElement, pointerId: number): boolean {
  try {
    el.setPointerCapture(pointerId)
    return true
  } catch {
    // A pointer already gone or synthetic event: fall back to window listeners.
    return false
  }
}

function headerCells(table: HTMLTableElement): HTMLTableCellElement[] {
  return [...(table.tHead?.rows[0]?.cells ?? [])]
}

/** Fixed column widths from what is shown now, once: a <colgroup> the drags then change. */
function sizedColumns(table: HTMLTableElement): HTMLElement[] {
  const heads = headerCells(table)
  let group = table.querySelector<HTMLElement>(':scope > colgroup')
  if (!group || group.children.length !== heads.length) {
    group?.remove()
    group = document.createElement('colgroup')
    for (let i = 0; i < heads.length; i++) group.append(document.createElement('col'))
    table.prepend(group)
  }
  const cols = [...group.children] as HTMLElement[]
  if (!table.classList.contains('sized')) {
    const z = zoomOf(table)
    heads.forEach((th, i) => (cols[i].style.width = `${Math.round(th.getBoundingClientRect().width / z)}px`))
    table.classList.add('sized')
    fitTableWidth(table, cols)
  }
  return cols
}

function fitTableWidth(table: HTMLTableElement, cols: HTMLElement[]): void {
  table.style.width = `${cols.reduce((sum, col) => sum + (parseFloat(col.style.width) || 0), 0)}px`
}

/** A double click on a column's edge: every column back to its own width. */
export function resetColumnWidths(table: HTMLTableElement): void {
  table.querySelector(':scope > colgroup')?.remove()
  table.classList.remove('sized')
  table.style.width = ''
}

/** A press on a column's edge: drag it wider or narrower. */
export function beginColumnResize(e: PointerEvent, handle: HTMLElement): void {
  const th = handle.closest('th')
  const table = th?.closest('table')
  if (!th || !table || e.button !== 0) return
  e.preventDefault()
  const startX = e.clientX
  const z = zoomOf(table)
  const captured = capture(handle, e.pointerId)
  const target: EventTarget = captured ? handle : window
  table.classList.add('resizing')
  // Widths are fixed on the first move only: a click on the edge changes nothing.
  let cols: HTMLElement[] = []
  let col: HTMLElement | undefined
  let startWidth = 0
  let ended = false
  const move = (ev: Event) => {
    const pe = ev as PointerEvent
    if (!col) {
      cols = sizedColumns(table)
      col = cols[th.cellIndex]
      if (!col) return
      startWidth = parseFloat(col.style.width) || th.offsetWidth
    }
    col.style.width = `${Math.round(Math.max(MIN_COLUMN_WIDTH, startWidth + (pe.clientX - startX) / z))}px`
    fitTableWidth(table, cols)
  }
  const end = () => {
    if (ended) return
    ended = true
    target.removeEventListener('pointermove', move)
    target.removeEventListener('pointerup', end)
    target.removeEventListener('pointercancel', end)
    handle.removeEventListener('lostpointercapture', end)
    window.removeEventListener('blur', end)
    table.classList.remove('resizing')
  }
  target.addEventListener('pointermove', move)
  target.addEventListener('pointerup', end)
  target.addEventListener('pointercancel', end)
  handle.addEventListener('lostpointercapture', end)
  window.addEventListener('blur', end)
}

/** A press on a header: a click sorts (MessageBubble), a drag sideways carries the
 *  column to a new place, its cells following the pointer. */
export function beginColumnDrag(e: PointerEvent, th: HTMLTableCellElement): void {
  const table = th.closest('table')
  if (!table || e.button !== 0) return
  e.preventDefault() // no text selection, no focus ring from a press
  const startX = e.clientX
  const captured = capture(th, e.pointerId)
  const target: EventTarget = captured ? th : window
  let cells: HTMLElement[] = []
  let z = 1
  let from = th.cellIndex
  let heads: HTMLTableCellElement[] = []
  let otherCenters: number[] = []
  let to = -1
  let marked: HTMLElement | null = null
  let ended = false
  const mark = (el: HTMLElement | null, side: 'before' | 'after') => {
    marked?.classList.remove('drop-before', 'drop-after')
    marked = el
    el?.classList.add(`drop-${side}`)
  }
  const move = (ev: Event) => {
    const pe = ev as PointerEvent
    const dx = pe.clientX - startX
    if (!cells.length) {
      if (Math.abs(dx) < DRAG_START_PX) return
      from = th.cellIndex
      z = zoomOf(table)
      heads = headerCells(table)
      otherCenters = heads
        .filter((h) => h !== th)
        .map((h) => {
          const r = h.getBoundingClientRect()
          return r.left + r.width / 2
        })
      cells = [...table.rows].map((row) => row.cells[from]).filter(Boolean)
      for (const cell of cells) cell.classList.add('col-dragged')
      table.classList.add('col-moving')
    }
    for (const cell of cells) cell.style.transform = `translateX(${dx / z}px)`
    to = dropIndex(otherCenters, pe.clientX)
    if (to === from) mark(null, 'before')
    else mark(heads[to], to < from ? 'before' : 'after')
  }
  const end = () => {
    if (ended) return
    ended = true
    target.removeEventListener('pointermove', move)
    target.removeEventListener('pointerup', end)
    target.removeEventListener('pointercancel', end)
    th.removeEventListener('lostpointercapture', end)
    window.removeEventListener('blur', end)
    if (!cells.length) return
    mark(null, 'before')
    for (const cell of cells) {
      cell.classList.remove('col-dragged')
      cell.style.transform = ''
    }
    table.classList.remove('col-moving')
    if (to >= 0) moveColumn(table, th.cellIndex, to)
    // The click that ends a drag is not a sort.
    table.dataset.dragged = '1'
    window.setTimeout(() => delete table.dataset.dragged, 0)
  }
  target.addEventListener('pointermove', move)
  target.addEventListener('pointerup', end)
  target.addEventListener('pointercancel', end)
  th.addEventListener('lostpointercapture', end)
  window.addEventListener('blur', end)
}
