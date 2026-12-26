/// <reference types="vite/client" />
import { describe, expect, it } from 'vitest'
import { ENTRIES } from '../../components/settings/nav'

const panes = import.meta.glob('../../components/settings/*.vue', { query: '?raw', import: 'default', eager: true }) as Record<string, string>
const inPanes = new Set(Object.values(panes).flatMap((text) => [...text.matchAll(/data-set="([^"]+)"/g)].map((m) => m[1])))

describe('settings search', () => {
  it('leads to a row that exists, and finds every marked row', () => {
    expect(ENTRIES.filter((e) => !inPanes.has(e.key)).map((e) => e.key)).toEqual([])
    const known = new Set(ENTRIES.map((e) => e.key))
    expect([...inPanes].filter((key) => !known.has(key))).toEqual([])
  })

  it('finds every switch', () => {
    const switches = Object.values(panes).flatMap((text) => text.match(/<SetSwitch\b[^>]*>/g) ?? [])
    expect(switches.length).toBeGreaterThan(8)
    expect(switches.filter((s) => !s.includes('data-set='))).toEqual([])
  })

  it('names a setting once', () => {
    const labels = ENTRIES.map((e) => e.label)
    expect(labels.filter((l, i) => labels.indexOf(l) !== i)).toEqual([])
  })
})
