import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { QUOTA_STALE_MS, useQuota } from '../../composables/useQuota'
import type { QuotaGroup } from '../../types'

const groups = [{ engine: 'claude-code', name: 'Claude', status: 'ok', description: '', buckets: [] }] as QuotaGroup[]
const api = {
  refresh_quota: vi.fn(async () => groups),
  refresh_models: vi.fn(async () => groups),
  reload_changed_models: vi.fn(async () => undefined),
}

describe('refreshing when the model picker opens', () => {
  beforeEach(() => {
    vi.useFakeTimers()
    vi.clearAllMocks()
    vi.stubGlobal('window', { pywebview: { api } })
  })
  afterEach(() => {
    vi.useRealTimers()
    vi.unstubAllGlobals()
  })

  it('asks for the quota only when it is out of date', async () => {
    const { handleRefreshModels, setQuota } = useQuota()
    setQuota(groups)
    await handleRefreshModels('opened')
    expect(api.refresh_quota).not.toHaveBeenCalled()
    vi.advanceTimersByTime(QUOTA_STALE_MS + 1)
    await handleRefreshModels('opened')
    await handleRefreshModels('opened')
    expect(api.refresh_quota).toHaveBeenCalledTimes(1)
    expect(api.reload_changed_models).toHaveBeenCalledTimes(3)
    expect(api.refresh_models).not.toHaveBeenCalled()
  })

  it('the reload button always asks for both', async () => {
    const { handleRefreshModels, setQuota } = useQuota()
    setQuota(groups)
    await handleRefreshModels()
    expect(api.refresh_models).toHaveBeenCalledTimes(1)
  })
})
