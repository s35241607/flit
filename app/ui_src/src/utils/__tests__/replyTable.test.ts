import { describe, expect, it } from 'vitest'
import { renderMarkdownBlocks } from '../markdown'
import {
  TABLE_FILTER_MIN_ROWS,
  cellNumber,
  compareCells,
  dropIndex,
  rowMatches,
  sheetCell,
  sortOrder,
  tableCount,
  toCsv,
  toMarkdownTable,
  toTsv,
} from '../replyTable'

describe('cell values', () => {
  it('reads a whole cell that is one number', () => {
    expect(cellNumber('1,234')).toBe(1234)
    expect(cellNumber('-5')).toBe(-5)
    expect(cellNumber('−2.5')).toBe(-2.5)
    expect(cellNumber('12.5%')).toBe(12.5)
    expect(cellNumber('NT$300')).toBe(300)
    expect(cellNumber('0～20%')).toBeNull()
    expect(cellNumber('約 100%')).toBeNull()
    expect(cellNumber('12/18')).toBeNull()
  })

  it('orders numbers by value, text naturally', () => {
    expect(compareCells('9', '10')).toBeLessThan(0)
    expect(compareCells('1,000', '999')).toBeGreaterThan(0)
    expect(compareCells('12/9', '12/18')).toBeLessThan(0)
    expect(compareCells('5', 'abc')).toBeLessThan(0)
  })

  it('sorts stably, blank cells last both ways', () => {
    const col = ['20%', '—', '5%', '', '100%', '5%']
    expect(sortOrder(col, 'ascending')).toEqual([2, 5, 0, 4, 1, 3])
    expect(sortOrder(col, 'descending')).toEqual([4, 0, 2, 5, 1, 3])
  })
})

describe('filtering', () => {
  it('needs every word, folding case and full width', () => {
    const row = ['12/20（日）', 'Rain 約 100%']
    expect(rowMatches(row, '')).toBe(true)
    expect(rowMatches(row, 'rain')).toBe(true)
    expect(rowMatches(row, 'ＲＡＩＮ 12/20')).toBe(true)
    expect(rowMatches(row, 'rain 12/21')).toBe(false)
  })

  it('counts shown rows', () => {
    expect(tableCount(3, 7)).toBe('3 / 7')
  })
})

describe('moving columns', () => {
  it('lands where the pointer passed the other headers\' middles', () => {
    const centers = [50, 150, 250] // the other three headers
    expect(dropIndex(centers, 10)).toBe(0)
    expect(dropIndex(centers, 160)).toBe(2)
    expect(dropIndex(centers, 400)).toBe(3)
  })
})

describe('copy and export', () => {
  const rows = [
    ['日期', '降雨'],
    ['12/18', '0～20%, 多為晴'],
    ['12/19', 'say "hi"\nthere'],
  ]

  it('makes tab-separated lines for spreadsheets', () => {
    expect(toTsv(rows)).toBe('日期\t降雨\n12/18\t0～20%, 多為晴\n12/19\tsay "hi" there')
  })

  it('quotes CSV fields that need it', () => {
    expect(toCsv(rows)).toBe('日期,降雨\r\n12/18,"0～20%, 多為晴"\r\n12/19,"say ""hi"" there"\r\n')
  })

  it('escapes pipes in a markdown table', () => {
    expect(toMarkdownTable([['a', 'b|c'], ['1']])).toBe('| a | b\\|c |\n| --- | --- |\n| 1 |  |')
  })

  it('never lets a cell become a spreadsheet formula', () => {
    expect(sheetCell('=HYPERLINK("x")')).toBe(`'=HYPERLINK("x")`)
    expect(sheetCell('@SUM(A1)')).toBe("'@SUM(A1)")
    expect(sheetCell('+cmd|x')).toBe("'+cmd|x")
    expect(sheetCell('-5')).toBe('-5')
    expect(sheetCell('—')).toBe('—')
    expect(toCsv([['=1+1']])).toBe("'=1+1\r\n")
  })
})

describe('rendered tables', () => {
  const md = (n: number) =>
    `| 日期 | 值 |\n| :-- | --: |\n${Array.from({ length: n }, (_, i) => `| d${i} | ${i} |`).join('\n')}\n`

  it('frames a finished table with its bar', () => {
    const [html] = renderMarkdownBlocks(md(3))
    expect(html).toContain('class="md-table"')
    expect(html).toContain('data-table-act="copy"')
    expect(html).toContain('aria-sort="none"')
    expect(html).toContain('class="md-col-resize"')
    expect(html).toContain('align="right"')
    expect(html).not.toContain('md-table-q') // too short to filter
    expect(renderMarkdownBlocks(md(TABLE_FILTER_MIN_ROWS))[0]).toContain(`placeholder="篩選 ${TABLE_FILTER_MIN_ROWS} 列"`)
  })

  it('shows a table still streaming without its bar', () => {
    const blocks = renderMarkdownBlocks(md(3), true)
    expect(blocks[0]).toContain('md-table writing')
    expect(blocks[0]).not.toContain('md-table-bar')
    expect(blocks[0]).not.toContain('aria-sort')
    expect(blocks[0]).not.toContain('md-col-resize')
  })

  it('escapes cell contents', () => {
    const [html] = renderMarkdownBlocks('| a |\n| - |\n| <img src=x onerror=alert(1)> [x](javascript:alert(1)) |\n')
    expect(html).not.toMatch(/<img/i)
    expect(html).not.toMatch(/href="javascript:/i)
  })
})
