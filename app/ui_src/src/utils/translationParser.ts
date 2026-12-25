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

const LANG_ATTR = String.raw`(?:\s+lang=(?:"([A-Za-z0-9_-]+)"|'([A-Za-z0-9_-]+)'|([A-Za-z0-9_-]+)))?`

const TAG_LINE_RE = new RegExp(
  String.raw`^\s*\[(MAIN|ALT|ITEM)${LANG_ATTR}\]([\s\S]*?)\[\/\1\]\s*(?:[—–\-:]+\s*(.*))?$`,
  'i'
)

const STRIP_OPEN_RE = new RegExp(String.raw`\[(MAIN|ALT|ITEM)${LANG_ATTR}\]`, 'gi')

export function stripStreamingTags(raw: string): string {
  return raw.replace(STRIP_OPEN_RE, '').replace(/\[\/(MAIN|ALT|ITEM)\]/gi, '')
}

/** Text with at least one letter or digit (any script). */
function hasWords(text: string): boolean {
  return /[\p{L}\p{N}]/u.test(text)
}

/** Replace fenced code blocks and inline code spans with spaces of equal length (preserving
 *  newlines) so example tags inside code are never parsed as translation cards. */
function maskCode(text: string): string {
  const blank = (s: string) => s.replace(/[^\n]/g, ' ')
  // 1. Fenced code blocks (``` or ~~~)
  const noFences = text.replace(
    /^ {0,3}(`{3,}|~{3,})[^\n]*\n[\s\S]*?(?:^ {0,3}\1[ \t]*(?=\n|$)|$)/gm,
    blank
  )
  // 2. Inline code spans (`...`)
  return noFences.replace(/(`+)([^\n`]|(?<!`)\1(?!`))+?\1/g, blank)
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
  const searchable = maskCode(working)
  const consumedRanges: Array<[number, number]> = []

  // First extract multiline or single-line [MAIN], [ALT], [ITEM] outside code spans/fences
  const blockRe = new RegExp(
    String.raw`\[(MAIN|ALT|ITEM)${LANG_ATTR}\]([\s\S]*?)\[\/\1\](?:[ \t]*(?:[—–\-:]+[ \t]*([^\n]*)))?`,
    'gi'
  )

  let m: RegExpExecArray | null
  while ((m = blockRe.exec(searchable)) !== null) {
    const tag = m[1].toLowerCase() as 'main' | 'alt' | 'item'
    const lang = (m[2] || m[3] || m[4] || '').trim()
    const rawSlice = working.slice(m.index, m.index + m[0].length)
    const innerMatch = new RegExp(
      String.raw`^\[(?:MAIN|ALT|ITEM)${LANG_ATTR}\]([\s\S]*?)\[\/(?:MAIN|ALT|ITEM)\](?:[ \t]*(?:[—–\-:]+[ \t]*([^\n]*)))?$`,
      'i'
    ).exec(rawSlice)
    const text = (innerMatch ? innerMatch[4] : m[5] || '').trim()
    const note = (innerMatch ? innerMatch[5] || '' : m[6] || '').trim()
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
    // Fallback line-by-line check (also tracking consumed ranges so notes don't duplicate tags)
    let offset = 0
    for (const line of searchable.split('\n')) {
      const lm = TAG_LINE_RE.exec(line)
      if (lm) {
        const tag = lm[1].toLowerCase() as 'main' | 'alt' | 'item'
        const origLine = working.slice(offset, offset + line.length)
        const om = TAG_LINE_RE.exec(origLine) || lm
        const entry: TranslationEntry = {
          kind: tag,
          lang: (om[2] || om[3] || om[4] || '').trim(),
          text: (om[5] || '').trim(),
          note: (om[6] || '').trim(),
        }
        if (hasWords(entry.text)) {
          if (tag === 'main' && !result.main) result.main = entry
          else if (tag === 'alt') result.alts.push(entry)
          else result.items.push(entry)
          consumedRanges.push([offset, offset + line.length])
        }
      }
      offset += line.length + 1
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

  // Drop empty / orphan list markers left behind by removed tag lines, while preserving
  // real Markdown horizontal rules (--- / ***) and code/list indentation.
  const cleanedNotes = remainder
    .split('\n')
    .filter((l) => {
      const t = l.trim()
      if (!t) return false
      if (/^(?:-{3,}|\*{3,}|_{3,})$/.test(t)) return true // Markdown horizontal rule
      return !/^(?:[-*•]|\d+\.)$/.test(t)
    })
    .join('\n')
    .trim()

  result.structured = true
  result.notes = cleanedNotes
  return result
}
