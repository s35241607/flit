import { computed, type Ref } from 'vue'
import { engineOfModel, type ModelEngine, type ModelOption } from '../types'

const EFFORT_ORDER = ['minimal', 'low', 'medium', 'high', 'xhigh', 'max', 'ultra']
const EFFORT_LABEL: Record<string, string> = {
  minimal: 'Minimal',
  low: 'Low',
  medium: 'Medium',
  high: 'High',
  xhigh: 'XHigh',
  max: 'Max',
  ultra: 'Ultra',
}

export function effortLabel(effort: string): string {
  return EFFORT_LABEL[effort] ?? effort
}

export interface EffortOption {
  effort: string
  slug: string
}

/** One row of the model picker: a model with its thinking-effort variants. */
export interface ModelFamily {
  key: string
  engine: ModelEngine
  label: string
  description?: string
  options: EffortOption[]
  defaultEffort: string
}

const AGY_EFFORT_RE = /^(.*?)\s*\((minimal|low|medium|high|xhigh|max|ultra)\)\s*$/i
const ENGINE_PREFIX_RE = /^(Claude Code|Claude|API|Codex) · /

/** "cc:sonnet" (saved by earlier builds) as the Sonnet in the list; any other slug unchanged. */
export function resolveAlias(slug: string, models: ModelOption[]): string {
  const [base, effort] = slug.split('@')
  if (!/^cc:[a-z]+$/.test(base) || models.some((m) => m.slug === base)) return slug
  const current = models.find((m) => m.slug.startsWith(`cc:claude-${base.slice(3)}-`))
  if (!current) return slug
  return effort ? `${current.slug}@${effort}` : current.slug
}

function sortOptions(options: EffortOption[]): EffortOption[] {
  return [...options].sort((a, b) => EFFORT_ORDER.indexOf(a.effort) - EFFORT_ORDER.indexOf(b.effort))
}

/**
 * Antigravity bakes effort into separate slugs ("Gemini 4 Neon (High)");
 * the other engines take "@effort" on one slug. Both become one family per model.
 */
export function useModelFamilies(models: Ref<ModelOption[]>, activeModelSlug: Ref<string>) {
  const families = computed<ModelFamily[]>(() => {
    const out: ModelFamily[] = []
    const byKey = new Map<string, ModelFamily>()
    for (const m of models.value) {
      const engine = m.engine ?? engineOfModel(m.slug)
      if (engine === 'agy') {
        const match = m.label.match(AGY_EFFORT_RE)
        const base = match ? match[1] : m.label
        const effort = match ? match[2].toLowerCase() : ''
        const key = `agy:${base}`
        let fam = byKey.get(key)
        if (!fam) {
          fam = { key, engine, label: base, options: [], defaultEffort: '' }
          byKey.set(key, fam)
          out.push(fam)
        }
        fam.options.push({ effort, slug: m.slug })
      } else {
        const efforts = m.efforts?.length ? m.efforts : ['']
        out.push({
          key: m.slug,
          engine,
          label: m.label.replace(ENGINE_PREFIX_RE, ''),
          description: m.description,
          options: efforts.map((e) => ({ effort: e, slug: e ? `${m.slug}@${e}` : m.slug })),
          defaultEffort: m.defaultEffort || efforts[0] || '',
        })
      }
    }
    for (const fam of out) {
      fam.options = sortOptions(fam.options)
      if (!fam.defaultEffort) {
        fam.defaultEffort = fam.options.some((o) => o.effort === 'medium')
          ? 'medium'
          : fam.options[0]?.effort ?? ''
      }
    }
    return out
  })

  function familyOf(rawSlug: string): ModelFamily | undefined {
    const slug = resolveAlias(rawSlug, models.value)
    const base = slug.split('@')[0]
    return families.value.find((f) =>
      f.options.some((o) => o.slug === slug || (o.slug.split('@')[0] === base && f.engine !== 'agy'))
    )
  }

  /** Effort currently in use for a slug ("" when the model has none). */
  function effortOf(rawSlug: string): string {
    const slug = resolveAlias(rawSlug, models.value)
    const fam = familyOf(slug)
    if (!fam) return ''
    if (fam.engine === 'agy') return fam.options.find((o) => o.slug === slug)?.effort ?? ''
    return slug.includes('@') ? slug.split('@')[1] : fam.defaultEffort
  }

  const activeFamily = computed(() => familyOf(activeModelSlug.value))
  const activeEffort = computed(() => effortOf(activeModelSlug.value))

  /** Slug to use when the row itself (not an effort) is clicked. */
  function defaultSlugFor(fam: ModelFamily): string {
    if (activeFamily.value?.key === fam.key) return activeModelSlug.value
    return (fam.options.find((o) => o.effort === fam.defaultEffort) ?? fam.options[0]).slug
  }

  return { families, activeFamily, activeEffort, familyOf, effortOf, defaultSlugFor }
}
