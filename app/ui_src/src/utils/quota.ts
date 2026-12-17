import type { ModelEngine, QuotaBucket, QuotaGroup } from '../types'

/** Lowest remaining percent across a group's buckets. */
export function groupPercent(grp: QuotaGroup | null | undefined): number | null {
  const vals = (grp?.buckets ?? []).map((b) => b.percent).filter((p): p is number => p != null)
  return vals.length ? Math.min(...vals) : null
}

export function quotaTone(pct: number | null | undefined): string {
  if (pct == null) return 'var(--skin-accent)'
  if (pct <= 20) return 'var(--danger)'
  if (pct <= 50) return 'var(--warning)'
  return 'var(--success)'
}

export function formatResetTime(iso: string): string {
  if (!iso || iso.startsWith('1970-')) return '未開始消耗'
  const diffMs = new Date(iso).getTime() - Date.now()
  if (Number.isNaN(diffMs)) return ''
  if (diffMs <= 0) return '即將重置'
  const mins = Math.max(1, Math.round(diffMs / 60000))
  if (mins < 60) return `${mins} 分後重置`
  const hrs = Math.floor(mins / 60)
  if (hrs < 24) return `${hrs}h ${mins % 60}m 後重置`
  return `${Math.floor(hrs / 24)} 天 ${hrs % 24}h 後重置`
}

/** "2h 47m" / "3 天 11h": the reset countdown without the trailing verb. */
export function shortReset(iso: string): string {
  return iso ? formatResetTime(iso).replace(/\s*後重置$/, '') : ''
}

export function bucketLabel(b: Pick<QuotaBucket, 'window' | 'name'>): string {
  if (b.window === '5h') return '5 小時'
  if (b.window === 'weekly') return '每週'
  if (b.window === 'monthly') return '每月'
  return (b.name || '額度').replace(/額度$/, '')
}

/** Antigravity groups (one per model family: Gemini / Claude…). */
export function agyGroups(groups: QuotaGroup[]): QuotaGroup[] {
  return groups.filter((g) => (g.engine ?? 'agy') === 'agy')
}

/** Quota group that applies to a model slug / engine. */
export function quotaFor(groups: QuotaGroup[], engine: ModelEngine, slug = ''): QuotaGroup | null {
  if (engine !== 'agy') return groups.find((g) => g.engine === engine) ?? null
  const agy = agyGroups(groups)
  if (!agy.length) return null
  const wantClaude = /claude|gpt/i.test(slug)
  return agy.find((g) => (wantClaude ? /claude|gpt/i.test(g.name) : /gemini/i.test(g.name))) ?? agy[0]
}

/** Short badge for a group: plan name, pool name, or connection state. */
export function quotaBadge(grp: QuotaGroup | null): { text: string; tone: 'ok' | 'off' | 'muted' } {
  if (!grp) return { text: '讀取中…', tone: 'muted' }
  if (grp.status === 'disconnected') return { text: '未連接', tone: 'off' }
  if (grp.status === 'payg') return { text: '按用量計費', tone: 'muted' }
  const plan = grp.name.match(/（(.+?)）/)?.[1]
  return { text: plan || '已連接', tone: 'ok' }
}

/** Header meter value: the tighter of the 5h / weekly windows, else the lowest bucket. */
export function headlinePercent(grp: QuotaGroup | null): number | null {
  if (!grp || grp.status === 'disconnected' || grp.status === 'payg') return null
  const fiveH = grp.buckets.find((b) => b.window === '5h')?.percent
  const weekly = grp.buckets.find((b) => b.window === 'weekly')?.percent
  if (fiveH != null && weekly != null) return Math.min(fiveH, weekly)
  return fiveH ?? weekly ?? groupPercent(grp)
}
