/**
 * Charts of reply tables (DESIGN.md "Reply Tables"). The bar's 圖表 button opens a chart
 * of the table as shown (filtered, sorted, moved): horizontal bars, or a line when the
 * labels are dates or times. The table stays under it as its table view. Cells are model
 * output: every label is set with textContent, never parsed as HTML. The chart is built
 * only in a finished reply (its text no longer changes), so its text cannot disturb the
 * ink offsets of ReplyMarkdown.
 */
import { cellNumber, isBlankCell } from './replyTable'

/** Rows drawn at most (the rest stay in the table; a filter narrows them). */
export const CHART_MAX_ROWS = 60
/** Colours in the series palette (main.css --series-1..8). */
export const CHART_MAX_SERIES = 8
export type ChartKind = 'bar' | 'line'

const PERCENT = /[%％]\s*$/

/** A column holds numbers: at least two, and at least 70% of its cells that are not blank. */
export function isNumericColumn(cells: string[]): boolean {
  let filled = 0
  let numbers = 0
  for (const cell of cells) {
    if (isBlankCell(cell)) continue
    filled++
    if (cellNumber(cell) !== null) numbers++
  }
  return numbers >= 2 && numbers >= filled * 0.7
}

/** The column that names the rows: the leftmost without numbers, else the leftmost. */
export function labelColumn(numeric: boolean[]): number {
  const i = numeric.indexOf(false)
  return i >= 0 ? i : 0
}

/** The columns a chart can draw: the numeric ones, the label column left out. */
export function seriesColumns(numeric: boolean[]): number[] {
  const label = labelColumn(numeric)
  return numeric.flatMap((n, i) => (n && i !== label ? [i] : []))
}

// Emphasis marks of a cell's markdown source (**12**).
const MARKUP = /[*_`~]/g

/** Whether a table has something to draw, from its cells' markdown source (the renderer
 *  decides with it whether the bar gets a 圖表 button; the text is never shown). */
export function chartable(header: string[], rows: string[][]): boolean {
  if (rows.length < 2) return false
  const numeric = header.map((_, i) => isNumericColumn(rows.map((r) => (r[i] ?? '').replace(MARKUP, '').trim())))
  return seriesColumns(numeric).length > 0
}

const TIME_LABELS = [
  /^\d{1,4}\s*[/\-.]\s*\d{1,2}/, // 12/18, 2026-12-18
  /^\d{4}\s*年/,
  /^\d{1,2}\s*月/,
  /^(?:19|20)\d{2}$/,
  /^Q[1-4]\b/i,
  /^第?\s*[一二三四1-4]\s*季/,
  /^\d{1,2}:\d{2}/,
  /^(?:週|周|星期|禮拜)[一二三四五六日天]/,
  /^(?:mon|tue|wed|thu|fri|sat|sun)/i,
  /^(?:jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)/i,
]

/** Labels that are points in time (dates, months, years, quarters, hours, weekdays):
 *  their chart opens as a line. */
export function timeLike(labels: string[]): boolean {
  const filled = labels.map((l) => l.trim()).filter((l) => !isBlankCell(l))
  if (filled.length < 3) return false
  return filled.filter((l) => TIME_LABELS.some((re) => re.test(l))).length >= filled.length * 0.8
}

/** Round axis values (1, 2, 2.5 or 5 times a power of ten) covering lo..hi. */
export function niceTicks(lo: number, hi: number, target = 4): number[] {
  if (!Number.isFinite(lo) || !Number.isFinite(hi)) return [0, 1]
  if (lo === hi) {
    const pad = Math.abs(lo) / 2 || 1
    lo -= pad
    hi += pad
  }
  const raw = (hi - lo) / target
  const mag = 10 ** Math.floor(Math.log10(raw))
  const step = [1, 2, 2.5, 5, 10].map((m) => m * mag).find((s) => raw <= s * (1 + 1e-9)) ?? 10 * mag
  const start = Math.floor(lo / step + 1e-9) * step
  const end = Math.ceil(hi / step - 1e-9) * step
  const ticks: number[] = []
  for (let v = start; v <= end + step / 2; v += step) ticks.push(Number(v.toFixed(10)))
  return ticks
}

/** An axis value: compact from 10,000 on (1.2萬), a % when the column's cells had one. */
export function formatValue(v: number, compact: boolean, percent: boolean): string {
  const text = new Intl.NumberFormat('zh-TW', {
    maximumFractionDigits: compact ? 1 : 2,
    notation: compact ? 'compact' : 'standard',
  }).format(v)
  return percent ? `${text}%` : text
}

/** The x labels a line chart writes: at most `max`, evenly spaced, always the last. */
export function xLabelIndexes(n: number, max = 6): number[] {
  if (n <= max) return Array.from({ length: n }, (_, i) => i)
  const step = Math.ceil((n - 1) / (max - 1))
  const picked: number[] = []
  for (let i = 0; i < n - 1; i += step) picked.push(i)
  if (n - 1 - picked[picked.length - 1] < step / 2) picked.pop()
  picked.push(n - 1)
  return picked
}

/** Runs of consecutive values a line joins (a blank cell breaks it). */
export function lineRuns(values: (number | null)[]): number[][] {
  const runs: number[][] = []
  let run: number[] = []
  values.forEach((v, i) => {
    if (v === null) {
      if (run.length) runs.push(run)
      run = []
    } else run.push(i)
  })
  if (run.length) runs.push(run)
  return runs
}

// ---- Reading the table ----

interface Column {
  /** The column's place in the reply (th data-col): its colour follows it. */
  id: number
  name: string
  /** All its cells: whether it holds numbers does not change with a filter. */
  numeric: boolean
}

interface Series {
  id: number
  name: string
  slot: number
  cells: string[]
  values: (number | null)[]
  percent: boolean
}

function text(cell: Element | undefined): string {
  return (cell?.textContent ?? '').replace(/\s+/g, ' ').trim()
}

function readColumns(table: HTMLTableElement): { columns: Column[]; rows: HTMLTableRowElement[] } {
  const heads = [...(table.tHead?.rows[0]?.cells ?? [])]
  const rows = [...(table.tBodies[0]?.rows ?? [])]
  const columns = heads.map((th, i) => ({
    id: Number(th.dataset.col ?? i),
    name: text(th) || `第 ${i + 1} 欄`,
    numeric: isNumericColumn(rows.map((r) => text(r.cells[i]))),
  }))
  return { columns, rows }
}

// ---- Drawing ----

function el<K extends keyof HTMLElementTagNameMap>(tag: K, className: string): HTMLElementTagNameMap[K] {
  const node = document.createElement(tag)
  node.className = className
  return node
}

function svg<K extends keyof SVGElementTagNameMap>(tag: K, attrs: Record<string, string>): SVGElementTagNameMap[K] {
  const node = document.createElementNS('http://www.w3.org/2000/svg', tag)
  for (const [k, v] of Object.entries(attrs)) node.setAttribute(k, v)
  return node
}

/** Columns drawn on one axis whose sizes differ this much flatten the smaller one. */
const SCALE_GAP = 20

/** Whether the drawn columns are of such different sizes that one axis hides the small
 *  one (a chart never gets a second axis: the note suggests drawing them apart). */
export function scalesApart(series: (number | null)[][]): boolean {
  const peaks = series
    .map((values) => Math.max(0, ...values.map((v) => (v === null ? 0 : Math.abs(v)))))
    .filter((peak) => peak > 0)
  return peaks.length > 1 && Math.max(...peaks) / Math.min(...peaks) > SCALE_GAP
}

/** A label's width in `ch`: CJK and other wide characters take two. */
export function textWidth(text: string): number {
  let w = 0
  for (const ch of text) w += /[\u1100-\u115f\u2e80-\ua4cf\uac00-\ud7a3\uf900-\ufaff\ufe30-\ufe4f\uff00-\uff60\uffe0-\uffe6]/.test(ch) ? 2 : 1
  return w
}

function readout(label: string, row: number, series: Series[]): string {
  return [label || `第 ${row + 1} 列`, ...series.map((s) => `${s.name}：${s.cells[row] || '—'}`)].join('\n')
}

function tools(kind: ChartKind, candidates: Series[], selected: Set<number>): HTMLElement {
  const row = el('div', 'md-chart-tools')
  const kinds = el('span', 'md-chart-kinds')
  kinds.setAttribute('role', 'group')
  kinds.setAttribute('aria-label', '圖表類型')
  for (const [k, label] of [
    ['bar', '長條'],
    ['line', '折線'],
  ] as const) {
    const b = el('button', 'md-chart-kind')
    b.type = 'button'
    b.dataset.chartKind = k
    b.setAttribute('aria-pressed', String(kind === k))
    b.textContent = label
    kinds.append(b)
  }
  const chips = el('span', 'md-chart-series')
  for (const s of candidates) {
    const on = selected.has(s.id)
    const b = el('button', 'md-chart-chip')
    b.type = 'button'
    b.dataset.chartSeries = String(s.id)
    b.setAttribute('aria-pressed', String(on))
    b.style.setProperty('--c', `var(--series-${s.slot})`)
    b.title = on ? (selected.size > 1 ? '從圖表拿掉' : '圖表至少要畫一欄') : '加入圖表'
    const name = el('span', 'md-chart-chip-name')
    name.textContent = s.name
    b.append(el('i', `md-chart-key ${kind}`), name)
    chips.append(b)
  }
  row.append(kinds, chips)
  return row
}

function bars(labels: string[], series: Series[]): HTMLElement | null {
  const all = series.flatMap((s) => s.values).filter((v): v is number => v !== null)
  if (!all.length) return null
  const lo = Math.min(0, ...all)
  let hi = Math.max(0, ...all)
  if (lo === hi) hi = 1
  const span = hi - lo
  const zero = (-lo / span) * 100
  const root = el('div', `md-bars${series.length > 1 ? ' multi' : ''}${lo < 0 ? ' has-negative' : ''}`)
  root.style.setProperty('--zero', `${zero}%`)
  // Room beside the bars for the longest value written at a tip.
  const tip = Math.min(Math.max(...series.flatMap((s) => s.cells.map(textWidth))), 16)
  root.style.setProperty('--tip-room', `calc(${tip}ch + 10px)`)
  labels.forEach((label, r) => {
    const row = el('div', 'md-bar-row')
    row.title = readout(label, r, series)
    const name = el('span', 'md-bar-label')
    name.textContent = label || '—'
    const track = el('span', 'md-bar-track')
    for (const s of series) {
      const lane = el('span', 'md-bar-lane')
      lane.style.setProperty('--c', `var(--series-${s.slot})`)
      const v = s.values[r]
      if (v !== null) {
        const width = (Math.abs(v) / span) * 100
        const start = v >= 0 ? zero : zero - width
        const bar = el('span', v >= 0 ? 'md-bar' : 'md-bar neg')
        bar.style.left = `${start}%`
        bar.style.width = `${width}%`
        const value = el('span', v >= 0 ? 'md-bar-value' : 'md-bar-value neg')
        value.textContent = s.cells[r]
        if (v >= 0) value.style.left = `${start + width}%`
        else value.style.right = `${100 - start}%`
        lane.append(bar, value)
      }
      track.append(lane)
    }
    row.append(name, track)
    root.append(row)
  })
  return root
}

function line(labels: string[], series: Series[]): HTMLElement | null {
  const all = series.flatMap((s) => s.values).filter((v): v is number => v !== null)
  if (!all.length) return null
  const ticks = niceTicks(Math.min(...all), Math.max(...all))
  const lo = ticks[0]
  const hi = ticks[ticks.length - 1]
  const n = labels.length
  const xAt = (i: number) => (n === 1 ? 50 : (i / (n - 1)) * 100)
  const yAt = (v: number) => (1 - (v - lo) / (hi - lo)) * 100
  const compact = Math.max(Math.abs(lo), Math.abs(hi)) >= 10_000
  const percent = series.every((s) => s.percent)

  const root = el('div', 'md-line')
  const yAxis = el('div', 'md-line-y')
  const yIn = el('div', 'md-line-in')
  for (const t of ticks) {
    const tick = el('span', 'md-line-tick')
    tick.style.top = `${yAt(t)}%`
    tick.textContent = formatValue(t, compact, percent)
    yIn.append(tick)
  }
  yAxis.append(yIn)

  const plot = el('div', 'md-line-plot')
  const area = el('div', 'md-line-in')
  // The marks stretch with the plot (viewBox 1000 x 1000, no aspect ratio) and keep
  // their stroke width (vector-effect); dots and text are HTML, placed in percent.
  const drawing = svg('svg', { viewBox: '0 0 1000 1000', preserveAspectRatio: 'none', 'aria-hidden': 'true' })
  drawing.classList.add('md-line-svg')
  for (const t of ticks) {
    const y = String(yAt(t) * 10)
    drawing.append(svg('line', { x1: '0', x2: '1000', y1: y, y2: y, class: 'md-line-grid', 'vector-effect': 'non-scaling-stroke' }))
  }
  const dot = (s: Series, i: number, cls: string) => {
    const d = el('span', `md-line-dot ${cls}`)
    d.style.setProperty('--c', `var(--series-${s.slot})`)
    d.style.left = `${xAt(i)}%`
    d.style.top = `${yAt(s.values[i]!)}%`
    return d
  }
  const ends: { s: Series; i: number }[] = []
  for (const s of series) {
    for (const run of lineRuns(s.values)) {
      if (run.length === 1) {
        area.append(dot(s, run[0], 'solo'))
        continue
      }
      const path = svg('polyline', {
        points: run.map((i) => `${xAt(i) * 10},${yAt(s.values[i]!) * 10}`).join(' '),
        class: 'md-line-path',
        'vector-effect': 'non-scaling-stroke',
      })
      path.style.setProperty('--c', `var(--series-${s.slot})`)
      drawing.append(path)
    }
    const last = s.values.reduce<number>((at, v, i) => (v === null ? at : i), -1)
    if (last >= 0) ends.push({ s, i: last })
  }
  area.prepend(drawing)
  for (const { s, i } of ends) area.append(dot(s, i, 'end'))
  // The value at each line's end, unless ends crowd (then the readout and table carry it).
  const tops = ends.map(({ s, i }) => yAt(s.values[i]!)).sort((a, b) => a - b)
  const apart = tops.every((t, k) => k === 0 || t - tops[k - 1] >= 9)
  if (ends.length <= 3 && apart) {
    // Room right of the plot for the longest of them (a wide character counts twice).
    const room = Math.min(Math.max(...ends.map(({ s, i }) => textWidth(s.cells[i]))), 16)
    root.style.setProperty('--end-room', `calc(${room}ch + 12px)`)
    for (const { s, i } of ends) {
      const value = el('span', 'md-line-end')
      value.style.left = `${xAt(i)}%`
      value.style.top = `${yAt(s.values[i]!)}%`
      value.textContent = s.cells[i]
      area.append(value)
    }
  }
  // Hover: one column per label, the crosshair and every series' dot at that label.
  for (let i = 0; i < n; i++) {
    const left = i === 0 ? 0 : (xAt(i - 1) + xAt(i)) / 2
    const right = i === n - 1 ? 100 : (xAt(i) + xAt(i + 1)) / 2
    const hit = el('div', 'md-line-hit')
    hit.style.left = `${left}%`
    hit.style.width = `${Math.max(right - left, 0.5)}%`
    hit.style.setProperty('--x', `${right > left ? ((xAt(i) - left) / (right - left)) * 100 : 50}%`)
    hit.title = readout(labels[i], i, series)
    for (const s of series) {
      const v = s.values[i]
      if (v === null) continue
      const d = el('span', 'md-line-dot hover')
      d.style.setProperty('--c', `var(--series-${s.slot})`)
      d.style.top = `${yAt(v)}%`
      hit.append(d)
    }
    area.append(hit)
  }
  plot.append(area)

  const xAxis = el('div', 'md-line-x')
  const xIn = el('div', 'md-line-in')
  const picked = xLabelIndexes(n)
  for (const i of picked) {
    const label = el('span', `md-line-label${i === 0 && n > 1 ? ' first' : ''}${i === n - 1 && n > 1 ? ' last' : ''}`)
    label.style.left = `${xAt(i)}%`
    label.textContent = labels[i]
    xIn.append(label)
  }
  xAxis.append(xIn)
  root.append(yAxis, plot, el('span', 'md-line-corner'), xAxis)
  return root
}

function note(textContent: string): HTMLElement {
  const p = el('p', 'md-chart-note')
  p.textContent = textContent
  return p
}

/** Draw the chart in `panel` from its table as shown now, with the panel's choices. */
export function drawChart(panel: HTMLElement, entering = false): void {
  const table = panel.parentElement?.querySelector('table')
  if (!table) return
  const { columns, rows } = readColumns(table)
  const numeric = columns.map((c) => c.numeric)
  const label = labelColumn(numeric)
  const shown = rows.filter((r) => !r.hidden)
  const drawn = shown.slice(0, CHART_MAX_ROWS)
  // Each numeric column's colour follows the column (its place in the reply), never its
  // position or the choice of the others.
  const slots = new Map(
    columns
      .filter((c) => c.numeric)
      .map((c) => c.id)
      .sort((a, b) => a - b)
      .map((id, k) => [id, (k % CHART_MAX_SERIES) + 1])
  )
  const candidates: Series[] = seriesColumns(numeric).map((i) => {
    const cells = drawn.map((r) => text(r.cells[i]))
    const values = cells.map(cellNumber)
    return {
      id: columns[i].id,
      name: columns[i].name,
      slot: slots.get(columns[i].id) ?? 1,
      cells,
      values,
      percent: cells.some((c) => cellNumber(c) !== null) && cells.every((c) => cellNumber(c) === null || PERCENT.test(c)),
    }
  })
  if (!candidates.length) {
    panel.replaceChildren(note('這個表格沒有可以畫的數字'))
    return
  }
  const labels = drawn.map((r) => text(r.cells[label]))
  const known = new Set(candidates.map((s) => s.id))
  let ids = (panel.dataset.series ?? '').split(',').filter(Boolean).map(Number).filter((id) => known.has(id))
  if (!ids.length) ids = [candidates[0].id]
  panel.dataset.series = ids.join(',')
  const kind: ChartKind =
    panel.dataset.kind === 'bar' || panel.dataset.kind === 'line' ? panel.dataset.kind : timeLike(labels) ? 'line' : 'bar'
  panel.dataset.kind = kind
  const selected = new Set(ids)
  const series = candidates.filter((s) => selected.has(s.id))
  const body = !drawn.length ? null : kind === 'line' ? line(labels, series) : bars(labels, series)
  const parts: HTMLElement[] = [tools(kind, candidates, selected)]
  parts.push(body ?? note(drawn.length ? '這些列沒有數字可以畫' : '沒有符合篩選的列'))
  if (body && scalesApart(series.map((s) => s.values))) parts.push(note('這幾欄的數字大小差很多，分開畫比較看得清楚'))
  if (shown.length > drawn.length) parts.push(note(`只畫出前 ${CHART_MAX_ROWS} 列，可以先篩選`))
  panel.replaceChildren(...parts)
  if (entering) {
    panel.classList.add('entering')
    window.setTimeout(() => panel.classList.remove('entering'), 700)
  }
}

/** The bar's 圖表 button: open the chart above the table, or close it. */
export function toggleChart(btn: HTMLElement): void {
  const wrap = btn.closest<HTMLElement>('.md-table')
  if (!wrap?.querySelector('table')) return
  const open = wrap.querySelector(':scope > .md-chart')
  if (open) {
    open.remove()
    btn.setAttribute('aria-pressed', 'false')
    return
  }
  const panel = el('div', 'md-chart')
  panel.setAttribute('role', 'group')
  panel.setAttribute('aria-label', '表格的圖表')
  wrap.querySelector(':scope > .md-table-bar')?.after(panel)
  btn.setAttribute('aria-pressed', 'true')
  // Sorting, filtering and moving columns (utils/replyTable.ts) redraw it.
  if (!wrap.dataset.charted) {
    wrap.dataset.charted = ''
    wrap.addEventListener('md-table-change', () => {
      const shown = wrap.querySelector<HTMLElement>(':scope > .md-chart')
      if (shown) drawChart(shown)
    })
  }
  drawChart(panel, true)
}

/** A chart's own buttons: its kind, or a column in or out (the last one stays). */
export function chartControl(btn: HTMLElement): void {
  const panel = btn.closest<HTMLElement>('.md-chart')
  if (!panel) return
  let again = ''
  if (btn.dataset.chartKind) {
    panel.dataset.kind = btn.dataset.chartKind
    again = `[data-chart-kind="${btn.dataset.chartKind}"]`
  } else if (btn.dataset.chartSeries) {
    const id = btn.dataset.chartSeries
    const ids = (panel.dataset.series ?? '').split(',').filter(Boolean)
    const next = ids.includes(id) ? ids.filter((x) => x !== id) : [...ids, id]
    if (!next.length) return
    panel.dataset.series = next.join(',')
    again = `[data-chart-series="${id}"]`
  }
  const focused = document.activeElement === btn
  drawChart(panel)
  if (focused && again) panel.querySelector<HTMLElement>(again)?.focus()
}
