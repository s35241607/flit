export interface TranslationEntry {
  kind: 'main' | 'alt' | 'item'
  text: string
  lang: string
  note: string
}

export interface ParsedTranslation {
  structured: boolean
  main: TranslationEntry | null
  alts: TranslationEntry[]
  items: TranslationEntry[]
  notes: string
}

const TAG_LINE_RE =
  /^\s*\[(MAIN|ALT|ITEM)(?:\s+lang=([A-Za-z-]+))?\]([\s\S]*?)\[\/\1\]\s*(?:[—–\-:]+\s*(.*))?$/i

export function stripStreamingTags(raw: string): string {
  return raw
    .replace(/\[(MAIN|ALT|ITEM)(?:\s+lang=[A-Za-z-]+)?\]/gi, '')
    .replace(/\[\/(MAIN|ALT|ITEM)\]/gi, '')
}

/** Text with at least one letter or digit (any script). */
function hasWords(text: string): boolean {
  return /[\p{L}\p{N}]/u.test(text)
}

export function parseTranslation(raw: string): ParsedTranslation {
  const result: ParsedTranslation = {
    structured: false,
    main: null,
    alts: [],
    items: [],
    notes: '',
  }
  // Every structured form needs a closing tag; requiring one (and capping the size)
  // keeps the lazy back-referencing regex below from going quadratic on a long reply
  // full of unclosed openers.
  if (!raw || raw.length > 20000 || !/\[\/(MAIN|ALT|ITEM)\]/i.test(raw)) {
    return result
  }

  // Handle multiline [MAIN] blocks cleanly as well as single-line tags
  const working = raw.replace(/\r\n/g, '\n')
  const consumedRanges: Array<[number, number]> = []

  // First extract multiline or single-line [MAIN], [ALT], [ITEM]
  const blockRe =
    /\[(MAIN|ALT|ITEM)(?:\s+lang=([A-Za-z-]+))?\]([\s\S]*?)\[\/\1\](?:[ \t]*(?:[—–\-:]+[ \t]*([^\n]*)))?/gi

  let m: RegExpExecArray | null
  while ((m = blockRe.exec(working)) !== null) {
    const tag = m[1].toLowerCase() as 'main' | 'alt' | 'item'
    const lang = (m[2] || '').trim()
    const text = (m[3] || '').trim()
    const note = (m[4] || '').trim()
    // A placeholder ("...", "…") is no translation: the tag is left in the notes.
    if (!hasWords(text)) continue

    const entry: TranslationEntry = { kind: tag, text, lang, note }
    if (tag === 'main' && !result.main) {
      result.main = entry
    } else if (tag === 'alt') {
      result.alts.push(entry)
    } else if (tag === 'item') {
      result.items.push(entry)
    } else if (tag === 'main') {
      result.alts.push({ ...entry, kind: 'alt' })
    }
    consumedRanges.push([m.index, m.index + m[0].length])
  }

  if (!result.main && result.items.length === 0 && result.alts.length === 0) {
    // Fallback line-by-line check
    for (const line of working.split('\n')) {
      const lm = TAG_LINE_RE.exec(line)
      if (!lm) continue
      const tag = lm[1].toLowerCase() as 'main' | 'alt' | 'item'
      const entry: TranslationEntry = {
        kind: tag,
        lang: (lm[2] || '').trim(),
        text: (lm[3] || '').trim(),
        note: (lm[4] || '').trim(),
      }
      if (!hasWords(entry.text)) continue
      if (tag === 'main' && !result.main) result.main = entry
      else if (tag === 'alt') result.alts.push(entry)
      else result.items.push(entry)
    }
  }

  if (!result.main && result.items.length === 0 && result.alts.length === 0) {
    return result
  }

  // Collect remaining non-tag lines as notes
  let remainder = ''
  let cursor = 0
  for (const [start, end] of consumedRanges) {
    remainder += working.slice(cursor, start)
    cursor = end
  }
  remainder += working.slice(cursor)

  const cleanedNotes = remainder
    .split('\n')
    .map((l) => l.replace(/^[-*•\d.\s]+$/, '').trim())
    .filter(Boolean)
    .join('\n')

  result.structured = true
  result.notes = cleanedNotes
  return result
}
