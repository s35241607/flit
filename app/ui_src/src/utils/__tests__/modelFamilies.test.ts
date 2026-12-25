import { describe, expect, it } from 'vitest'
import { ref } from 'vue'
import { resolveAlias, useModelFamilies } from '../../composables/useModelFamilies'
import type { ModelOption } from '../../types'

const models: ModelOption[] = [
  { slug: 'cc:claude-opus-9-1', label: 'Claude · Opus 9.1', engine: 'claude-code', efforts: ['low', 'high'], defaultEffort: 'low' },
  { slug: 'cc:claude-sonnet-9', label: 'Claude · Sonnet 9', engine: 'claude-code' },
]

describe('bare Claude names in saved settings', () => {
  it('follow the version in the list', () => {
    expect(resolveAlias('cc:opus', models)).toBe('cc:claude-opus-9-1')
    expect(resolveAlias('cc:opus@high', models)).toBe('cc:claude-opus-9-1@high')
  })

  it('leave everything else alone', () => {
    expect(resolveAlias('cc:claude-opus-8', models)).toBe('cc:claude-opus-8')
    expect(resolveAlias('cc:fable', models)).toBe('cc:fable')
    expect(resolveAlias('codex:gpt', models)).toBe('codex:gpt')
    const bare: ModelOption[] = [{ slug: 'cc:opus', label: 'Claude · Opus', engine: 'claude-code' }]
    expect(resolveAlias('cc:opus', bare)).toBe('cc:opus')
  })

  it('show as that model in the picker', () => {
    const { activeFamily, activeEffort } = useModelFamilies(ref(models), ref('cc:opus@high'))
    expect(activeFamily.value?.label).toBe('Opus 9.1')
    expect(activeEffort.value).toBe('high')
  })
})
