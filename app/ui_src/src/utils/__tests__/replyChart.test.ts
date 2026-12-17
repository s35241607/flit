import { describe, expect, it } from 'vitest'
import { renderMarkdownBlocks } from '../markdown'
import {
  chartable,
  formatValue,
  isNumericColumn,
  labelColumn,
  lineRuns,
  niceTicks,
  scalesApart,
  seriesColumns,
  textWidth,
  timeLike,
  xLabelIndexes,
} from '../replyChart'

describe('what a chart draws', () => {
  it('finds columns of numbers, blanks aside', () => {
    expect(isNumericColumn(['12', '9.5', '—', '8'])).toBe(true)
    expect(isNumericColumn(['NT$300', '1,200', '15%'])).toBe(true)
    expect(isNumericColumn(['0～20%，多為晴', '約 100%', '0～29%'])).toBe(false)
    expect(isNumericColumn(['12', '—', '—'])).toBe(false) // one number is no series
  })

  it('names the rows by the leftmost column without numbers', () => {
    expect(labelColumn([true, false, true])).toBe(1)
    expect(labelColumn([true, true])).toBe(0)
    expect(seriesColumns([false, false, true, true])).toEqual([2, 3])
    expect(seriesColumns([true, true])).toEqual([1])
  })

  it('offers a chart from the markdown source', () => {
    expect(chartable(['日期', '最高溫'], [['12/18', '**12**'], ['12/19', '9.5']])).toBe(true)
    expect(chartable(['日期', '天氣'], [['12/18', '晴'], ['12/19', '雨']])).toBe(false)
    expect(chartable(['日期', '最高溫'], [['12/18', '12']])).toBe(false) // one row
  })

  it('opens dates and times as a line', () => {
    expect(timeLike(['12/18（五）', '12/19（六）', '12/20（日）'])).toBe(true)
    expect(timeLike(['2024', '2025', '2026'])).toBe(true)
    expect(timeLike(['Q1', 'Q2', 'Q3', 'Q4'])).toBe(true)
    expect(timeLike(['東京', '大阪', '京都'])).toBe(false)
  })
})

describe('axes', () => {
  it('rounds ticks', () => {
    expect(niceTicks(8, 13)).toEqual([8, 10, 12, 14])
    expect(niceTicks(0, 95)).toEqual([0, 25, 50, 75, 100])
    expect(niceTicks(-3, 7)).toEqual([-5, -2.5, 0, 2.5, 5, 7.5])
    expect(niceTicks(5, 5)).toEqual([2, 4, 6, 8]) // one value: some room around it
  })

  it('formats values in zh-TW, compact past 10,000', () => {
    expect(formatValue(1234.5, false, false)).toBe('1,234.5')
    expect(formatValue(25, false, true)).toBe('25%')
    expect(formatValue(120000, true, false)).toBe('12萬')
  })

  it('thins x labels and keeps the last', () => {
    expect(xLabelIndexes(5)).toEqual([0, 1, 2, 3, 4])
    const many = xLabelIndexes(30)
    expect(many.length).toBeLessThanOrEqual(6)
    expect(many[0]).toBe(0)
    expect(many[many.length - 1]).toBe(29)
  })

  it('counts wide characters twice for the room of end labels', () => {
    expect(textWidth('NT$1,720,000')).toBe(12)
    expect(textWidth('12萬')).toBe(4)
  })

  it('notices columns too different in size for one axis', () => {
    expect(scalesApart([[2.3, -1.8], [35210, 22004]])).toBe(true)
    expect(scalesApart([[12, 11], [4, 5]])).toBe(false)
    expect(scalesApart([[12, 11]])).toBe(false)
  })

  it('breaks a line at blank cells', () => {
    expect(lineRuns([1, 2, null, 4, null, null, 7, 8])).toEqual([[0, 1], [3], [6, 7]])
  })
})

describe('rendered tables', () => {
  it('gives a table of numbers a chart button, and each header its column', () => {
    const [html] = renderMarkdownBlocks('| 日期 | 最高溫 |\n| - | -: |\n| 12/18 | 12 |\n| 12/19 | 9.5 |\n')
    expect(html).toContain('data-table-act="chart"')
    expect(html).toContain('data-col="1"')
    const [words] = renderMarkdownBlocks('| 日期 | 天氣 |\n| - | - |\n| 12/18 | 晴 |\n| 12/19 | 雨 |\n')
    expect(words).not.toContain('data-table-act="chart"')
  })
})
