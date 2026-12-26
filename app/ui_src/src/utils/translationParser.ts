import type { QuickTerm } from '../types'

export interface TranslationEntry {
  kind: 'main' | 'alt' | 'item'
  text: string
  lang: string
  note: string
}

/** A word's dictionary entry, as app/word_card.py asks for it: one tag a line. */
export interface WordEntry {
  word: string
  lang: string
  sound: string
  means: { text: string; pos: string }[]
  examples: { text: string; translation: string }[]
  synonyms: string[]
  antonyms: string[]
  forms: { word: string; note: string }[]
  usage: string
}

export interface ParsedTranslation {
  structured: boolean
  word: WordEntry | null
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

const WORD_TAGS = 'WORD|MEAN|EX|SYN|ANT|FORM|USE'
// The same lines as app/word_card.py `_LINE`.
const WORD_LINE_RE = new RegExp(
  String.raw`^[ \t]*\[(${WORD_TAGS})${LANG_ATTR}\](.*?)\[\/\1\][ \t]*(?:[—–:\-]+[ \t]*(.*))?$`,
  'i'
)
const WORD_LABELS: Record<string, string> = { EX: '例句：', SYN: '同義：', ANT: '反義：', FORM: '詞形：', USE: '用法：' }

/** The text of a reply without its tags; a word entry's rows are named instead. */
export function stripStreamingTags(raw: string): string {
  return raw
    .replace(STRIP_OPEN_RE, '')
    .replace(/\[\/(MAIN|ALT|ITEM)\]/gi, '')
    .replace(
      new RegExp(String.raw`^([ \t]*)\[(${WORD_TAGS})${LANG_ATTR}\]`, 'gim'),
      (_m, indent: string, tag: string) => indent + (WORD_LABELS[tag.toUpperCase()] ?? '')
    )
    .replace(new RegExp(String.raw`\[\/(${WORD_TAGS})\]`, 'gi'), '')
}

function wordList(text: string): string[] {
  const words = text.split(/[、,，;；]/).map((w) => w.trim())
  return [...new Set(words.filter(Boolean))].slice(0, 4)
}

/** A dictionary entry in a reply, as far as it has arrived, and the lines outside it. */
export function parseWord(raw: string): { entry: WordEntry; notes: string } | null {
  if (!raw || raw.length > 20000 || !/\[\/WORD\]/i.test(raw)) return null
  const lines = raw.replace(/\r\n/g, '\n').split('\n')
  const masked = maskCode(lines.join('\n')).split('\n')
  const entry: WordEntry = {
    word: '', lang: '', sound: '', means: [], examples: [], synonyms: [], antonyms: [], forms: [], usage: '',
  }
  const rest: string[] = []
  lines.forEach((line, i) => {
    const m = masked[i].trim() ? WORD_LINE_RE.exec(line) : null
    if (!m) {
      if (!new RegExp(String.raw`^\s*\[\/?[A-Z]*(?:\s[^\]]*)?(?:\]|$)`).test(line)) rest.push(line)
      return
    }
    const tag = m[1].toUpperCase()
    const text = m[5].trim()
    const note = (m[6] || '').trim()
    if (!hasWords(text) || /^(?:無|None|N\/A)$/.test(text)) return
    if (tag === 'WORD' && !entry.word) {
      entry.word = text
      entry.lang = m[2] || m[3] || m[4] || ''
      entry.sound = note
    } else if (tag === 'MEAN' && entry.means.length < 3) entry.means.push({ text, pos: note })
    else if (tag === 'EX' && entry.examples.length < 2) entry.examples.push({ text, translation: note })
    else if (tag === 'SYN' && !entry.synonyms.length) entry.synonyms = wordList(text)
    else if (tag === 'ANT' && !entry.antonyms.length) entry.antonyms = wordList(text)
    else if (tag === 'FORM' && !entry.forms.length) {
      entry.forms = wordList(text).map((w) => {
        const f = /^(.*?)\s*[（(]([^）)]*)[）)]$/.exec(w)
        return f ? { word: f[1].trim(), note: f[2].trim() } : { word: w, note: '' }
      })
    } else if (tag === 'USE' && !entry.usage) entry.usage = text
  })
  return entry.word ? { entry, notes: rest.join('\n').trim() } : null
}

/** What 複製 and 貼回 take from an entry: one translation, never the whole card. */
export function pasteTerm(entry: WordEntry): string {
  const first = entry.means[0]?.text ?? ''
  return first.replace(/[（(][^）)]*[）)]/g, '').split(/[、,，;；]/)[0].trim() || first || entry.word
}

const MEAN_LINE = /^[ \t]*\[MEAN\](.*?)\[\/MEAN\](.*)$/i
const ITEM_LINE = /^[ \t]*\[ITEM[^\]]*\](.*?)\[\/ITEM\]/i

/** A reply with the translation shown before it kept first, as app/word_card.py
 *  `with_term` does for the toolbar: what the user reads and copies does not change.
 *  While it streams only whole lines count. A reply of another kind (a sentence, an answer
 *  to a question) is left as it is. */
export function withTerm(raw: string, quick: QuickTerm, streaming: boolean): string {
  const { word, term, lang } = quick
  const text = raw.replace(/\r\n/g, '\n')
  const whole = streaming ? text.slice(0, text.lastIndexOf('\n') + 1) : text
  if (!whole.trim()) {
    if (text.trim() && !text.trim().startsWith('[')) return raw
    return lang
      ? `[ITEM lang=${lang}]${term}[/ITEM]`
      : `[WORD]${word}[/WORD]\n[MEAN]${term}[/MEAN]`
  }
  const lines = whole.split('\n')
  if (lang) {
    const items = lines.flatMap((l, i) => (ITEM_LINE.test(l) ? [i] : []))
    if (!items.length) return raw
    const at = items.find((i) => ITEM_LINE.exec(lines[i])![1].trim().toLowerCase() === term.toLowerCase())
    if (at !== undefined) lines.splice(items[0], 0, ...lines.splice(at, 1))
    // The finished list without it knew better (or answered something else).
    else if (streaming) lines.splice(items[0], 0, `[ITEM lang=${lang}]${term}[/ITEM]`)
    return lines.join('\n')
  }
  const entry = parseWord(whole)?.entry
  if (!entry) return raw
  // The quick answer only repeated the word: the entry knows better.
  if (term.toLowerCase() === entry.word.toLowerCase()) return whole
  const means = lines.flatMap((l, i) => (MEAN_LINE.test(l) ? [i] : []))
  if (!means.length) {
    const head = lines.findIndex((l) => /\[\/WORD\]/i.test(l))
    lines.splice(head + 1, 0, `[MEAN]${term}[/MEAN]`)
    return lines.join('\n')
  }
  // 傲慢 and 傲慢的 are the same word.
  const stem = (w: string) => w.replace(/[（(].*/, '').trim().replace(/[的地]+$/, '')
  const wordsOf = (i: number) =>
    MEAN_LINE.exec(lines[i])![1].split(/[、,，;；]/).map((w) => w.trim()).filter(Boolean)
  const at = means.find((i) => wordsOf(i).some((w) => stem(w) === stem(term))) ?? means[0]
  const rest = wordsOf(at).filter((w) => stem(w) !== stem(term))
  const line = `[MEAN]${[term, ...rest].join('、')}[/MEAN]${MEAN_LINE.exec(lines[at])![2]}`
  lines.splice(at, 1)
  lines.splice(means[0], 0, line)
  return lines.join('\n')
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
    word: null,
    main: null,
    alts: [],
    items: [],
    notes: '',
  }
  const word = parseWord(raw)
  if (word) return { ...result, structured: true, word: word.entry, notes: word.notes }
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
