import { ref } from 'vue'
import type { QuotaGroup } from '../types'
import { callApi, hasBridge } from '../utils/bridge'

/** Quota of every engine; ModelSelect picks the group that applies to its model. */
export function useQuota() {
  const quotaGroups = ref<QuotaGroup[]>([])
  const refreshingQuota = ref(false)
  let lastFetchAt = 0

  function setQuota(groups: QuotaGroup[]) {
    quotaGroups.value = groups
    lastFetchAt = Date.now()
  }

  /** Milliseconds since the quota was last refreshed. */
  function quotaAgeMs(): number {
    return Date.now() - lastFetchAt
  }

  async function refresh(method: 'refresh_quota' | 'refresh_models') {
    if (!hasBridge() || refreshingQuota.value) return
    refreshingQuota.value = true
    try {
      const groups = await callApi(method)
      if (groups && groups.length) setQuota(groups)
    } finally {
      refreshingQuota.value = false
    }
  }

  const handleRefreshQuota = () => refresh('refresh_quota')
  /** The picker's reload button: models too (they arrive as a `models` event). */
  const handleRefreshModels = () => refresh('refresh_models')

  return {
    quotaGroups,
    refreshingQuota,
    handleRefreshQuota,
    handleRefreshModels,
    setQuota,
    quotaAgeMs,
  }
}
