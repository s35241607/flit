import { describe, expect, it } from 'vitest'
import type { ModelOption, StreamEventPayload } from '../../types'
import {
  WEB_SEARCH_MIN_VERSION,
  searchActivityFrom,
  searchActivityLabel,
  webSearchAvailability,
  webSearchInertReason,
} from '../webSearch'

const cc = (slug: string, webSearch?: boolean): ModelOption => ({
  slug,
  label: slug,
  engine: 'claude-code',
  ...(webSearch === undefined ? {} : { webSearch }),
})

describe('webSearchAvailability', () => {
  it('is only for Claude Code models', () => {
    const models = [cc('cc:claude-haiku-5-5', true)]
    expect(webSearchAvailability('gemini-4-hydrogen-low', models)).toBe('none')
    expect(webSearchAvailability('capi:claude-opus-5-5', models)).toBe('none')
    expect(webSearchAvailability('gapi:gemini-2.5-flash', models)).toBe('none')
    expect(webSearchAvailability('', models)).toBe('none')
    expect(webSearchAvailability('cc:claude-haiku-5-5', models)).toBe('ready')
  })

  it('follows the installed CLI for every Claude Code model, effort suffix included', () => {
    const old = [cc('cc:claude-haiku-5-5', false), cc('cc:claude-sonnet-5-5', false)]
    expect(webSearchAvailability('cc:claude-sonnet-5-5@high', old)).toBe('outdated')
    // A model missing from the list answers like the others (one CLI runs them all).
    expect(webSearchAvailability('cc:claude-opus-5-5', old)).toBe('outdated')
    expect(webSearchAvailability('cc:claude-opus-5-5', [cc('cc:claude-haiku-5-5', true)])).toBe('ready')
  })

  it('counts as ready until the host has said', () => {
    expect(webSearchAvailability('cc:claude-haiku-5-5', [])).toBe('ready')
    expect(webSearchAvailability('cc:claude-haiku-5-5', [cc('cc:claude-haiku-5-5')])).toBe('ready')
  })
})

describe('webSearchInertReason', () => {
  it('says why the switch does nothing, and nothing when it works', () => {
    expect(webSearchInertReason('ready')).toBe('')
    expect(webSearchInertReason('none')).toContain('Claude')
    expect(webSearchInertReason('outdated')).toContain(WEB_SEARCH_MIN_VERSION)
  })
})

describe('searchActivityFrom', () => {
  const event = (content: StreamEventPayload['content'], extra: Partial<StreamEventPayload> = {}) =>
    ({
      type: 'activity',
      presetId: 'casual',
      messageId: 'm1',
      activityType: 'SEARCH',
      activityId: 'toolu_1',
      content,
      ...extra,
    }) as StreamEventPayload

  it('reads a search step', () => {
    expect(searchActivityFrom(event({ status: 'searching', query: '台北 天氣' }))).toEqual({
      id: 'toolu_1',
      status: 'searching',
      query: '台北 天氣',
    })
    expect(searchActivityFrom(event({ status: 'done', query: 'q', resultCount: 3 }))).toEqual({
      id: 'toolu_1',
      status: 'done',
      query: 'q',
      resultCount: 3,
    })
  })

  it('ignores other activities and repairs odd values', () => {
    expect(searchActivityFrom(event({ status: 'done' }, { activityType: 'OTHER' }))).toBeNull()
    expect(searchActivityFrom(event({ status: 'done' }, { activityId: '' }))).toBeNull()
    expect(searchActivityFrom({ type: 'delta', presetId: 'p' })).toBeNull()
    const odd = searchActivityFrom(
      event({ status: 'weird', query: 5 as unknown as string, resultCount: Number.NaN })
    )
    expect(odd).toEqual({ id: 'toolu_1', status: 'searching', query: '' })
  })
})

describe('searchActivityLabel', () => {
  const a = (status: 'searching' | 'done' | 'failed', query = '', resultCount?: number) => ({
    id: 'x',
    status,
    query,
    ...(resultCount === undefined ? {} : { resultCount }),
  })

  it('names the step', () => {
    expect(searchActivityLabel(a('searching'))).toBe('搜尋中')
    expect(searchActivityLabel(a('searching', ' 台北 天氣 '))).toBe('搜尋中「台北 天氣」')
    expect(searchActivityLabel(a('done', 'q', 4))).toBe('整理 4 筆結果')
    expect(searchActivityLabel(a('done', 'q', 0))).toBe('沒有找到結果')
    expect(searchActivityLabel(a('done', 'q'))).toBe('整理搜尋結果')
    expect(searchActivityLabel(a('failed', 'q'))).toContain('無法搜尋')
  })
})
