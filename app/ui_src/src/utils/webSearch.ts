import {
  engineOfModel,
  type ModelOption,
  type SearchActivity,
  type SearchResultLink,
  type StreamEventPayload,
} from '../types'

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
  const results = searchLinksFrom(content.results)
  if (results.length) activity.results = results
  return activity
}

/** At most this many links of one search are kept (the host sends no more). */
export const SEARCH_LINKS_MAX = 10

/** The links of a search event: http(s) addresses only, titles on one line. */
export function searchLinksFrom(value: unknown): SearchResultLink[] {
  if (!Array.isArray(value)) return []
  const links: SearchResultLink[] = []
  for (const item of value) {
    if (!item || typeof item !== 'object') continue
    const { title, url } = item as { title?: unknown; url?: unknown }
    if (typeof url !== 'string' || !/^https?:\/\//i.test(url) || url.length > 2000) continue
    links.push({ title: typeof title === 'string' ? title.replace(/\s+/g, ' ').trim().slice(0, 200) : '', url })
    if (links.length >= SEARCH_LINKS_MAX) break
  }
  return links
}

/** A link's site, for its row: `docs.python.org` (no `www.`); '' when it does not parse. */
export function linkHost(url: string): string {
  try {
    return new URL(url).hostname.replace(/^www\./i, '')
  } catch {
    return ''
  }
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
