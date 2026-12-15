import { engineOfModel, type ModelOption, type SearchActivity, type StreamEventPayload } from '../types'

/** Web search needs this Claude Code version or later (checked by the host too). */
export const WEB_SEARCH_MIN_VERSION = '2.1.259'

/**
 * Whether a preset's web search can take effect with a model:
 * - `none`: the model's engine never searches (only Claude Code does), so there is
 *   nothing to switch;
 * - `outdated`: Claude Code, but the installed CLI is too old;
 * - `ready`: searches when the preset's switch is on.
 *
 * Every Claude Code model runs on the same CLI, so any of them answers for the rest
 * (a slug with an effort suffix, or one missing from the list, included). Before the
 * host has said (no `webSearch` on any entry) it counts as ready: the host drops the
 * capability itself when the CLI cannot search.
 */
export type WebSearchAvailability = 'none' | 'outdated' | 'ready'

/** The same three states for any Claude Code capability the host reports per model. */
export function capabilityAvailability(
  slug: string,
  models: ModelOption[],
  key: 'webSearch' | 'computerAccess'
): WebSearchAvailability {
  if (engineOfModel(slug || '') !== 'claude-code') return 'none'
  const known = models.filter(
    (m) => (m.engine ?? engineOfModel(m.slug)) === 'claude-code' && typeof m[key] === 'boolean'
  )
  if (known.length === 0) return 'ready'
  const base = slug.split('@')[0]
  const own = known.find((m) => m.slug.split('@')[0] === base)
  return (own ?? known[0])[key] ? 'ready' : 'outdated'
}

export function webSearchAvailability(slug: string, models: ModelOption[]): WebSearchAvailability {
  return capabilityAvailability(slug, models, 'webSearch')
}

/** Why the switch has no effect, for its description; '' when it can take effect. */
export function webSearchInertReason(availability: WebSearchAvailability): string {
  if (availability === 'none') return '只有 Claude Code 模型能搜尋網路'
  if (availability === 'outdated') {
    return `需要 Claude Code ${WEB_SEARCH_MIN_VERSION} 以上`
  }
  return ''
}

/** A host `activity` event as the reply's search state; null when it is not a search. */
export function searchActivityFrom(payload: StreamEventPayload): SearchActivity | null {
  if (payload.type !== 'activity' || payload.activityType !== 'SEARCH' || !payload.activityId) return null
  const content = payload.content || {}
  const status = content.status === 'done' || content.status === 'failed' ? content.status : 'searching'
  const activity: SearchActivity = {
    id: payload.activityId,
    status,
    query: typeof content.query === 'string' ? content.query : '',
  }
  if (typeof content.resultCount === 'number' && Number.isFinite(content.resultCount)) {
    activity.resultCount = Math.max(0, Math.round(content.resultCount))
  }
  return activity
}

/** The line shown in the reply while it searches (or right after a search). */
export function searchActivityLabel(activity: SearchActivity): string {
  const query = activity.query.trim()
  if (activity.status === 'searching') return query ? `搜尋中「${query}」` : '搜尋中'
  if (activity.status === 'failed') return '無法搜尋，改用已知的資訊回答'
  if (activity.resultCount === 0) return '沒有找到結果'
  if (typeof activity.resultCount === 'number') return `整理 ${activity.resultCount} 筆結果`
  return '整理搜尋結果'
}
