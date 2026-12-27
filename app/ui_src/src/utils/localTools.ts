import type { CustomSlashPlugin, InstantSuggestion, LocalToolItem, LocalToolResult, WebShortcut } from '../types'
import { isRawHttpUrl, matchAutoPatternShortcut, wellFormed } from './webShortcuts'

export const STARTER_CUSTOM_PLUGINS: Omit<CustomSlashPlugin, 'id'>[] = [
  {
    cmd: 'weekly',
    name: '週報格式模板',
    description: '產生含今日日期的週報框架並自動複製',
    kind: 'snippet',
    enabled: true,
    presetId: 'casual',
    template:
      '【週報 {{date}}】\n\n■ 本週完成\n- {{input}}\n\n■ 下週計畫\n- \n\n■ 風險 / 需協助事項\n- 無',
    autoCopy: true,
  },
  {
    cmd: 'mail',
    name: '商務英文信草稿',
    description: '將中文重點快速擴寫成禮貌專業的英文 Email',
    kind: 'prompt',
    enabled: true,
    presetId: 'translate',
    template:
      '請將以下重點撰寫成一封專業、禮貌且簡潔的商務英文 Email（附 Subject 主旨），適合公司對內或對外寄送：\n\n{{input}}',
    autoCopy: false,
  },
  {
    cmd: 'pr',
    name: 'PR 變更摘要',
    description: '依輸入的修改要點產出結構化 Pull Request 說明',
    kind: 'prompt',
    enabled: true,
    presetId: 'code',
    template:
      '請根據以下修改內容，撰寫簡潔清楚的 Pull Request 說明（包含 Summary、Changes、Test Plan）：\n\n{{input}}',
    autoCopy: false,
  },
  {
    cmd: 'pglock',
    name: 'PostgreSQL 查鎖 SQL',
    description: '快速取出查詢目前鎖定與阻塞 Query 的 SQL',
    kind: 'snippet',
    enabled: true,
    presetId: 'code',
    template:
      'SELECT pid, usename, state, wait_event_type, wait_event, now() - query_start AS duration, query\nFROM pg_stat_activity\nWHERE state != \'idle\'\nORDER BY duration DESC;',
    autoCopy: true,
  },
]

export function expandPluginTemplate(template: string, input: string): string {
  const now = new Date()
  const pad = (n: number) => String(n).padStart(2, '0')
  const dateStr = `${now.getFullYear()}-${pad(now.getMonth() + 1)}-${pad(now.getDate())}`
  const timeStr = `${pad(now.getHours())}:${pad(now.getMinutes())}:${pad(now.getSeconds())}`
  const dateTimeStr = `${dateStr} ${timeStr}`
  const arg = input.trim()
  let out = template
    .replace(/\{\{date\}\}/gi, dateStr)
    .replace(/\{\{time\}\}/gi, timeStr)
    .replace(/\{\{datetime\}\}/gi, dateTimeStr)
    .replace(/\{\{input\}\}|\{input\}/gi, arg)
  if (arg && !/\{\{input\}\}|\{input\}/i.test(template)) {
    out = out.trimEnd() + '\n\n' + arg
  }
  return out
}

export interface LocalSlashCommandMeta {
  cmd: string
  usage: string
  description: string
  example: string
}

export const LOCAL_SLASH_COMMANDS: LocalSlashCommandMeta[] = [
  { cmd: 'ts', usage: '/ts [時間戳或日期]', description: 'Unix Timestamp ⇄ 台北時間 / UTC', example: '/ts 1733572483' },
  { cmd: 'jwt', usage: '/jwt <token>', description: '本地解碼 JWT Header / Payload 與過期狀態', example: '/jwt eyJhbG...' },
  { cmd: 'json', usage: '/json <JSON>', description: 'JSON 美化、壓縮與轉 TypeScript Interface', example: '/json {"id":1,"name":"Quick"}' },
  { cmd: 'b64', usage: '/b64 <文字>', description: 'Base64 / Base64URL 編碼（支援 UTF-8）', example: '/b64 你好世界' },
  { cmd: 'b64d', usage: '/b64d <Base64>', description: 'Base64 / Base64URL 解碼', example: '/b64d 5L2g5aW9' },
  { cmd: 'url', usage: '/url <文字或網址>', description: 'URL 編碼（encodeURIComponent）', example: '/url 繁體中文 測試' },
  { cmd: 'urld', usage: '/urld <網址或編碼字串>', description: 'URL 解碼與 Query 參數拆解', example: '/urld https://a.com?q=%E6%B8%AC%E8%A9%A6' },
  { cmd: 'calc', usage: '/calc <算式>', description: '安全數學計算與 Hex/Bin 進位轉換（也可直接打 = 算式）', example: '/calc (1280 + 320) * 1.05' },
  { cmd: 'case', usage: '/case <變數名>', description: 'camel / Pascal / snake / kebab 命名風格一次全轉', example: '/case user_profile_id' },
  { cmd: 'color', usage: '/color <色碼>', description: 'HEX / RGB / HSL 色碼互轉與色塊預覽', example: '/color #60A5FA' },
  { cmd: 'uuid', usage: '/uuid [數量]', description: '本地產生 UUID v4（1~20 組）', example: '/uuid 3' },
  { cmd: 'hash', usage: '/hash <文字>', description: '本地計算 SHA-256 / SHA-1 / SHA-512 雜湊', example: '/hash hello' },
  { cmd: 'uni', usage: '/uni <文字或\\uXXXX>', description: 'Unicode Escape (\\uXXXX) 與 HTML 實體互轉', example: '/uni \\u4e2d\\u6587' },
  { cmd: 'pass', usage: '/pass [長度]', description: '本地產生高強度隨機密碼（8~64 碼）', example: '/pass 20' },
  { cmd: 'count', usage: '/count <文字>', description: '統計字元數、行數與 UTF-8 Bytes', example: '/count Hello 世界' },
]

// ============================================================
// 1. Safe Math Expression Parser (No eval / Function)
// ============================================================
type Token =
  | { type: 'num'; value: number }
  | { type: 'id'; value: string }
  | { type: 'op'; value: string }
  | { type: 'paren'; value: '(' | ')' }
  | { type: 'comma' }

const MATH_CONSTS: Record<string, number> = {
  pi: Math.PI,
  e: Math.E,
}

const MATH_FUNCS: Record<string, (...args: number[]) => number> = {
  sqrt: Math.sqrt,
  abs: Math.abs,
  round: Math.round,
  floor: Math.floor,
  ceil: Math.ceil,
  log: Math.log,
  log10: Math.log10,
  log2: Math.log2,
  pow: Math.pow,
  min: Math.min,
  max: Math.max,
  sin: Math.sin,
  cos: Math.cos,
  tan: Math.tan,
}

/** An expression as a Chinese input method or a document writes it, in the characters the
 *  tokenizer knows: full-width forms, and the × ÷ − of printed arithmetic. Not NFKC: that
 *  would also read 3² as 32. */
function plainMath(input: string): string {
  return input
    .replace(/[\uff01-\uff5e]/g, (ch) => String.fromCharCode(ch.charCodeAt(0) - 0xfee0))
    .replace(/\u00d7/g, '*')
    .replace(/\u00f7/g, '/')
    .replace(/\u2212/g, '-')
}

/** What follows the "=" (or full-width "＝") that starts the calculator, or null. */
export function calcExpression(input: string): string | null {
  return /^[=＝]/.test(input) && input.length > 1 ? input.slice(1) : null
}

function tokenizeMath(input: string): Token[] | null {
  const tokens: Token[] = []
  // Track whether each open "(" is a function call or a grouping paren, so commas inside
  // function argument lists like min(5,100) stay argument separators while 1,000 outside
  // function calls is parsed as a thousands-separated number.
  const parenStack: Array<'func' | 'group'> = []
  let i = 0
  const s = input
  while (i < s.length) {
    const ch = s[i]
    if (/\s/.test(ch)) {
      i++
      continue
    }
    if (ch === '0' && i + 1 < s.length && /[xXbBoO]/.test(s[i + 1])) {
      const prefix = s[i + 1].toLowerCase()
      let j = i + 2
      const re = prefix === 'x' ? /[0-9a-fA-F_]/ : prefix === 'b' ? /[01_]/ : /[0-7_]/
      while (j < s.length && re.test(s[j])) j++
      const digits = s.slice(i + 2, j).replace(/_/g, '')
      if (!digits) return null
      const radix = prefix === 'x' ? 16 : prefix === 'b' ? 2 : 8
      tokens.push({ type: 'num', value: parseInt(digits, radix) })
      i = j
      continue
    }
    if (/[0-9.]/.test(ch)) {
      const inFuncArgs = parenStack.length > 0 && parenStack[parenStack.length - 1] === 'func'
      let j = i
      if (!inFuncArgs && /[0-9]/.test(ch)) {
        // Match valid thousands-grouped integers (e.g. 1,000 or 1,234,567) outside func(...)
        const grouped = /^\d{1,3}(?:,\d{3})+(?![0-9,])/.exec(s.slice(i))
        if (grouped) {
          j = i + grouped[0].length
          if (s[j] === '.') {
            j++
            while (j < s.length && /[0-9_]/.test(s[j])) j++
          }
        }
      }
      if (j === i) {
        while (j < s.length && /[0-9._]/.test(s[j])) j++
      }
      if (j < s.length && (s[j] === 'e' || s[j] === 'E')) {
        j++
        if (j < s.length && (s[j] === '+' || s[j] === '-')) j++
        while (j < s.length && /[0-9]/.test(s[j])) j++
      }
      const num = Number(s.slice(i, j).replace(/[,_]/g, ''))
      if (!Number.isFinite(num)) return null
      tokens.push({ type: 'num', value: num })
      i = j
      continue
    }
    if (/[a-zA-Z_]/.test(ch)) {
      let j = i
      while (j < s.length && /[a-zA-Z0-9_]/.test(s[j])) j++
      tokens.push({ type: 'id', value: s.slice(i, j).toLowerCase() })
      i = j
      continue
    }
    if (ch === '*' && s[i + 1] === '*') {
      tokens.push({ type: 'op', value: '**' })
      i += 2
      continue
    }
    if ('+-*/%^'.includes(ch)) {
      tokens.push({ type: 'op', value: ch === '^' ? '**' : ch })
      i++
      continue
    }
    if (ch === '(') {
      const prev = tokens[tokens.length - 1]
      parenStack.push(prev?.type === 'id' ? 'func' : 'group')
      tokens.push({ type: 'paren', value: '(' })
      i++
      continue
    }
    if (ch === ')') {
      parenStack.pop()
      tokens.push({ type: 'paren', value: ')' })
      i++
      continue
    }
    if (ch === ',' || ch === ';') {
      tokens.push({ type: 'comma' })
      i++
      continue
    }
    return null
  }
  return tokens
}

export function evaluateMathExpr(expr: string): number | null {
  const tokens = tokenizeMath(plainMath(expr).trim())
  if (!tokens || tokens.length === 0) return null
  let pos = 0

  function peek(): Token | undefined {
    return tokens![pos]
  }
  function consume(): Token {
    return tokens![pos++]
  }

  function parseAdd(): number {
    let left = parseMul()
    while (peek()?.type === 'op' && (peek() as { value: string }).value.match(/^[+-]$/)) {
      const op = (consume() as { value: string }).value
      const right = parseMul()
      left = op === '+' ? left + right : left - right
    }
    return left
  }

  function parseMul(): number {
    let left = parseUnary()
    while (peek()?.type === 'op' && '*/%'.includes((peek() as { value: string }).value)) {
      const op = (consume() as { value: string }).value
      const right = parseUnary()
      if (op === '*') left *= right
      else if (op === '/') left /= right
      else left %= right
    }
    return left
  }

  function parseUnary(): number {
    if (peek()?.type === 'op' && (peek() as { value: string }).value === '+') {
      consume()
      return parseUnary()
    }
    if (peek()?.type === 'op' && (peek() as { value: string }).value === '-') {
      consume()
      return -parseUnary()
    }
    return parsePow()
  }

  function parsePow(): number {
    const base = parsePrimary()
    if (peek()?.type === 'op' && (peek() as { value: string }).value === '**') {
      consume()
      const exp = parseUnary()
      return Math.pow(base, exp)
    }
    return base
  }

  function parsePrimary(): number {
    const tok = peek()
    if (!tok) throw new Error('Unexpected end')
    if (tok.type === 'num') {
      consume()
      return tok.value
    }
    if (tok.type === 'id') {
      consume()
      if (Object.hasOwn(MATH_CONSTS, tok.value)) return MATH_CONSTS[tok.value]
      if (Object.hasOwn(MATH_FUNCS, tok.value)) {
        const next = consume()
        if (next?.type !== 'paren' || next.value !== '(') throw new Error('Expected (')
        const args: number[] = []
        if (!(peek()?.type === 'paren' && (peek() as { value: string }).value === ')')) {
          args.push(parseAdd())
          while (peek()?.type === 'comma') {
            consume()
            args.push(parseAdd())
          }
        }
        const close = consume()
        if (close?.type !== 'paren' || close.value !== ')') throw new Error('Expected )')
        return MATH_FUNCS[tok.value](...args)
      }
      throw new Error(`Unknown identifier: ${tok.value}`)
    }
    if (tok.type === 'paren' && tok.value === '(') {
      consume()
      const val = parseAdd()
      const close = consume()
      if (close?.type !== 'paren' || close.value !== ')') throw new Error('Expected )')
      return val
    }
    throw new Error('Invalid token')
  }

  try {
    const result = parseAdd()
    if (pos !== tokens.length || !Number.isFinite(result)) return null
    return result
  } catch {
    return null
  }
}

export function buildCalcResult(expr: string): LocalToolResult | null {
  const val = evaluateMathExpr(expr)
  if (val === null) return null
  const cleanStr = Number.isInteger(val) ? String(val) : String(Number(val.toPrecision(12)))
  const items: LocalToolItem[] = [{ label: '計算結果', value: cleanStr, mono: true }]
  if (Math.abs(val) >= 1000) {
    items.push({
      label: '千分位格式',
      value: val.toLocaleString('en-US', { maximumFractionDigits: 8 }),
      mono: true,
    })
  }
  if (Number.isInteger(val) && Math.abs(val) <= Number.MAX_SAFE_INTEGER) {
    const sign = val < 0 ? '-' : ''
    const absVal = Math.abs(val)
    items.push({ label: 'Hex (16 進位)', value: `${sign}0x${absVal.toString(16).toUpperCase()}`, mono: true })
    if (absVal <= 0xffffffff) {
      items.push({ label: 'Binary (2 進位)', value: `${sign}0b${absVal.toString(2)}`, mono: true })
    }
  }
  return {
    title: '本地計算機',
    subtitle: expr.trim(),
    kind: 'calc',
    items,
    primaryCopy: cleanStr,
  }
}

// ============================================================
// 2. Timestamp <-> DateTime (Asia/Taipei & UTC)
// ============================================================
function formatTaipei(dt: Date): string {
  const parts = new Intl.DateTimeFormat('zh-TW', {
    timeZone: 'Asia/Taipei',
    year: 'numeric',
    month: '2-digit',
    day: '2-digit',
    hour: '2-digit',
    minute: '2-digit',
    second: '2-digit',
    hour12: false,
  }).formatToParts(dt)
  const get = (t: string) => parts.find((p) => p.type === t)?.value || ''
  return `${get('year')}-${get('month')}-${get('day')} ${get('hour')}:${get('minute')}:${get('second')} +08:00`
}

function formatRelative(dt: Date): string {
  const diffSec = Math.round((dt.getTime() - Date.now()) / 1000)
  const abs = Math.abs(diffSec)
  const suffix = diffSec >= 0 ? '後' : '前'
  if (abs < 5) return '剛剛'
  if (abs < 60) return `${abs} 秒${suffix}`
  const mins = Math.round(abs / 60)
  if (mins < 60) return `${mins} 分鐘${suffix}`
  const hrs = Math.floor(mins / 60)
  const remM = mins % 60
  if (hrs < 24) return remM ? `${hrs} 小時 ${remM} 分${suffix}` : `${hrs} 小時${suffix}`
  const days = Math.floor(hrs / 24)
  if (days < 365) return `${days} 天${suffix}`
  const years = (days / 365).toFixed(1)
  return `${years} 年${suffix}`
}

export function convertTimestamp(raw: string): LocalToolResult | null {
  const trimmed = raw.trim()
  let dt: Date | null = null
  let subtitle = ''

  if (!trimmed || trimmed.toLowerCase() === 'now') {
    dt = new Date()
    subtitle = '目前時間 (Now)'
  } else if (/^-?\d{10}$/.test(trimmed)) {
    dt = new Date(Number(trimmed) * 1000)
    subtitle = 'Unix 秒 (10 碼)'
  } else if (/^-?\d{13}$/.test(trimmed)) {
    dt = new Date(Number(trimmed))
    subtitle = 'Unix 毫秒 (13 碼)'
  } else if (/^\d{4}-\d{2}-\d{2}([ T]\d{2}:\d{2}(:\d{2}(\.\d+)?)?(Z|[+-]\d{2}:?\d{2})?)?$/.test(trimmed)) {
    const day = new Date(`${trimmed.slice(0, 10)}T00:00:00Z`)
    // 2026-02-30 is no day: Date would quietly make it March 2.
    if (Number.isNaN(day.getTime()) || day.toISOString().slice(0, 10) !== trimmed.slice(0, 10)) return null
    const normalized =
      trimmed.includes('Z') || /[+-]\d{2}:?\d{2}$/.test(trimmed)
        ? trimmed.replace(' ', 'T')
        : `${trimmed.replace(' ', 'T')}${trimmed.length === 10 ? 'T00:00:00' : ''}+08:00`
    const parsed = new Date(normalized)
    if (!Number.isNaN(parsed.getTime())) {
      dt = parsed
      subtitle = '日期時間解析'
    }
  }

  if (!dt || Number.isNaN(dt.getTime())) return null

  const sec = String(Math.floor(dt.getTime() / 1000))
  const ms = String(dt.getTime())
  const taipei = formatTaipei(dt)
  const iso = dt.toISOString()

  return {
    title: 'Timestamp 時間轉換',
    subtitle,
    kind: 'timestamp',
    items: [
      { label: '台北時間 (UTC+8)', value: taipei, mono: true },
      { label: 'UTC (ISO 8601)', value: iso, mono: true },
      { label: '相對時間', value: formatRelative(dt), copyable: false },
      { label: 'Unix 秒 (10 碼)', value: sec, mono: true },
      { label: 'Unix 毫秒 (13 碼)', value: ms, mono: true },
    ],
    primaryCopy: /^\d{4}-/.test(trimmed) ? sec : taipei,
  }
}

// ============================================================
// 3. Base64 (UTF-8 Safe) & Base64URL
// ============================================================
export function base64Encode(text: string): string {
  const bytes = new TextEncoder().encode(text)
  let binary = ''
  for (const b of bytes) binary += String.fromCharCode(b)
  return btoa(binary)
}

export function base64Decode(b64: string): string | null {
  try {
    let clean = b64.trim().replace(/-/g, '+').replace(/_/g, '/')
    if (!clean || !/^[A-Za-z0-9+/=]+$/.test(clean)) return null
    const mod = clean.length % 4
    if (mod === 1) return null
    if (mod > 0) clean += '='.repeat(4 - mod)
    const binary = atob(clean)
    const bytes = new Uint8Array(binary.length)
    for (let i = 0; i < binary.length; i++) bytes[i] = binary.charCodeAt(i)
    return new TextDecoder('utf-8', { fatal: true }).decode(bytes)
  } catch {
    return null
  }
}

export function buildBase64EncodeResult(text: string): LocalToolResult {
  const std = base64Encode(text)
  const urlSafe = std.replace(/\+/g, '-').replace(/\//g, '_').replace(/=+$/, '')
  return {
    title: 'Base64 編碼',
    kind: 'base64',
    items: [
      { label: '標準 Base64', value: std, mono: true },
      { label: 'Base64URL (無填充)', value: urlSafe, mono: true },
    ],
    primaryCopy: std,
  }
}

export function buildBase64DecodeResult(raw: string): LocalToolResult | null {
  const decoded = base64Decode(raw)
  if (decoded === null) return null
  return {
    title: 'Base64 解碼',
    kind: 'base64',
    items: [{ label: 'UTF-8 解碼結果', value: decoded, mono: true }],
    primaryCopy: decoded,
  }
}

// ============================================================
// 4. JWT Local Decoder (Zero network leakage)
// ============================================================
export function decodeJwt(token: string): LocalToolResult | null {
  const trimmed = token.trim().replace(/^Bearer\s+/i, '')
  const parts = trimmed.split('.')
  if (parts.length !== 3 || !parts[0] || !parts[1]) return null

  const headerStr = base64Decode(parts[0])
  const payloadStr = base64Decode(parts[1])
  if (!headerStr || !payloadStr) return null

  try {
    const header = JSON.parse(headerStr)
    const payload = JSON.parse(payloadStr)
    if (
      !header ||
      typeof header !== 'object' ||
      Array.isArray(header) ||
      !payload ||
      typeof payload !== 'object' ||
      Array.isArray(payload)
    ) {
      return null
    }
    const items: LocalToolItem[] = []

    if (typeof payload.exp === 'number' && Number.isFinite(payload.exp)) {
      const expDate = new Date(payload.exp * 1000)
      if (Number.isFinite(expDate.getTime())) {
        const expired = expDate.getTime() < Date.now()
        items.push({
          label: '過期時間 (exp)',
          value: `${formatTaipei(expDate)}（${formatRelative(expDate)}）`,
          mono: true,
          badge: expired ? '已過期' : '有效',
          badgeTone: expired ? 'danger' : 'success',
        })
      }
    }
    if (typeof payload.iat === 'number' && Number.isFinite(payload.iat)) {
      const iatDate = new Date(payload.iat * 1000)
      if (Number.isFinite(iatDate.getTime())) {
        items.push({
          label: '簽發時間 (iat)',
          value: formatTaipei(iatDate),
          mono: true,
        })
      }
    }
    const metaPairs: string[] = []
    if (header.alg) metaPairs.push(`alg=${header.alg}`)
    if (payload.sub) metaPairs.push(`sub=${payload.sub}`)
    if (payload.iss) metaPairs.push(`iss=${payload.iss}`)
    if (metaPairs.length) {
      items.push({ label: '摘要資訊', value: metaPairs.join(' · '), mono: true, copyable: false })
    }

    const prettyPayload = JSON.stringify(parseJsonExact(payloadStr), null, 2)
    const prettyHeader = JSON.stringify(header, null, 2)
    items.push({ label: 'Payload', value: prettyPayload, mono: true, codeLang: 'json' })
    items.push({ label: 'Header', value: prettyHeader, mono: true, codeLang: 'json' })

    return {
      title: 'JWT 本地解碼（資料未離開本機）',
      subtitle: header.alg ? `演算法：${header.alg}` : undefined,
      kind: 'jwt',
      items,
      primaryCopy: prettyPayload,
    }
  } catch {
    return null
  }
}

// ============================================================
// 5. JSON Formatter / Minifier / TypeScript Interface Generator
// ============================================================
function inferTsType(val: unknown, indent = 0): string {
  if (val === null) return 'null'
  if (Array.isArray(val)) {
    if (val.length === 0) return 'unknown[]'
    const unique = Array.from(new Set(val.slice(0, 10).map((item) => inferTsType(item, indent))))
    const inner = unique.length === 1 ? unique[0] : `(${unique.join(' | ')})`
    return `${inner}[]`
  }
  if (typeof val === 'object') {
    const entries = Object.entries(val as Record<string, unknown>)
    if (entries.length === 0) return 'Record<string, unknown>'
    const pad = '  '.repeat(indent + 1)
    const closePad = '  '.repeat(indent)
    const lines = entries.map(([k, v]) => {
      const safeKey = /^[A-Za-z_$][A-Za-z0-9_$]*$/.test(k) ? k : JSON.stringify(k)
      return `${pad}${safeKey}: ${inferTsType(v, indent + 1)}`
    })
    return `{\n${lines.join('\n')}\n${closePad}}`
  }
  return typeof val
}

export function jsonToTypeScript(parsed: unknown): string {
  if (parsed && typeof parsed === 'object' && !Array.isArray(parsed)) {
    return `export interface Root ${inferTsType(parsed, 0)}`
  }
  return `export type Root = ${inferTsType(parsed, 0)}`
}

/** JSON.parse for showing the text again: a number JavaScript cannot hold (a 64-bit id,
 *  1e400) keeps the digits it was written with instead of being rounded. */
function parseJsonExact(text: string): unknown {
  const rawJSON = (JSON as unknown as { rawJSON?: (source: string) => unknown }).rawJSON
  if (!rawJSON) return JSON.parse(text)
  const keep = (_key: string, value: unknown, context?: { source?: string }) => {
    const source = context?.source
    if (typeof value !== 'number' || !source || String(value) === source) return value
    const digits = source.replace(/e.*$/i, '').replace(/\D/g, '').replace(/^0+/, '').length
    return digits > 15 || !Number.isFinite(value) ? rawJSON(source) : value
  }
  return JSON.parse(text, keep as (key: string, value: unknown) => unknown)
}

export function analyzeJson(raw: string, showError = false): LocalToolResult | null {
  const trimmed = raw.trim()
  if (!trimmed) return null
  try {
    const parsed = JSON.parse(trimmed)
    const exact = parseJsonExact(trimmed)
    const pretty = JSON.stringify(exact, null, 2)
    const minified = JSON.stringify(exact)
    const tsCode = jsonToTypeScript(parsed)
    const keyInfo = Array.isArray(parsed)
      ? `Array (${parsed.length} 項)`
      : parsed && typeof parsed === 'object'
        ? `Object (${Object.keys(parsed as object).length} 欄位)`
        : typeof parsed

    return {
      title: 'JSON 格式化與型別轉換',
      subtitle: `${keyInfo} · ${minified.length} 字元`,
      kind: 'json',
      items: [
        { label: '格式化 JSON (Pretty)', value: pretty, mono: true, codeLang: 'json' },
        { label: '壓縮 JSON (Minify)', value: minified, mono: true },
        { label: 'TypeScript Interface', value: tsCode, mono: true, codeLang: 'typescript' },
        { label: 'JSON 字串轉義 (Escaped)', value: JSON.stringify(minified), mono: true },
      ],
      primaryCopy: pretty,
    }
  } catch (err) {
    if (!showError) return null
    return {
      title: 'JSON 語法檢查失敗',
      kind: 'json',
      items: [
        {
          label: '錯誤訊息',
          value: err instanceof Error ? err.message : String(err),
          mono: true,
          badge: '無效 JSON',
          badgeTone: 'danger',
        },
      ],
    }
  }
}

// ============================================================
// 6. URL Encode / Decode & Query Params Parser
// ============================================================
export function buildUrlEncodeResult(text: string): LocalToolResult {
  const component = encodeURIComponent(wellFormed(text))
  const full = encodeURI(wellFormed(text))
  const items: LocalToolItem[] = [{ label: 'encodeURIComponent（參數用）', value: component, mono: true }]
  if (full !== component) {
    items.push({ label: 'encodeURI（完整網址用）', value: full, mono: true })
  }
  return {
    title: 'URL 編碼',
    kind: 'url',
    items,
    primaryCopy: component,
  }
}

export function buildUrlDecodeResult(raw: string): LocalToolResult | null {
  const trimmed = raw.trim()
  if (!trimmed) return null
  let decoded = trimmed
  const isFullUrl = /^[a-zA-Z][a-zA-Z0-9+.-]*:\/\//.test(trimmed)
  try {
    if (isFullUrl) {
      // Only treat '+' as space in the query string, never in the URL path (e.g. /wiki/C++).
      const qIdx = trimmed.indexOf('?')
      if (qIdx >= 0) {
        const hashIdx = trimmed.indexOf('#', qIdx)
        const pathPart = trimmed.slice(0, qIdx)
        const queryPart = hashIdx >= 0 ? trimmed.slice(qIdx, hashIdx) : trimmed.slice(qIdx)
        const hashPart = hashIdx >= 0 ? trimmed.slice(hashIdx) : ''
        decoded =
          decodeURIComponent(pathPart) +
          decodeURIComponent(queryPart.replace(/\+/g, ' ')) +
          decodeURIComponent(hashPart)
      } else {
        decoded = decodeURIComponent(trimmed)
      }
    } else {
      decoded = decodeURIComponent(trimmed.replace(/\+/g, ' '))
    }
  } catch {
    try {
      decoded = decodeURI(trimmed)
    } catch {
      return null
    }
  }

  const items: LocalToolItem[] = [{ label: '解碼結果', value: decoded, mono: true }]

  try {
    const queryStr = trimmed.includes('?') ? trimmed.slice(trimmed.indexOf('?') + 1).split('#')[0] : trimmed.includes('=') && !trimmed.includes(' ') ? trimmed : ''
    if (queryStr) {
      const params = new URLSearchParams(queryStr)
      const pairs: Record<string, string | string[]> = Object.create(null)
      let count = 0
      params.forEach((val, key) => {
        count++
        if (Object.hasOwn(pairs, key)) {
          const cur = pairs[key]
          pairs[key] = Array.isArray(cur) ? [...cur, val] : [cur, val]
        } else {
          pairs[key] = val
        }
      })
      if (count > 0) {
        items.push({
          label: `Query 參數 (${count} 項)`,
          value: JSON.stringify(pairs, null, 2),
          mono: true,
          codeLang: 'json',
        })
      }
    }
  } catch {
    // ignore
  }

  return {
    title: 'URL 解碼與參數拆解',
    kind: 'url',
    items,
    primaryCopy: decoded,
  }
}

// ============================================================
// 7. Color Converter (HEX <-> RGB <-> HSL)
// ============================================================
function rgbToHsl(r: number, g: number, b: number): [number, number, number] {
  r /= 255
  g /= 255
  b /= 255
  const max = Math.max(r, g, b)
  const min = Math.min(r, g, b)
  let h = 0
  let s = 0
  const l = (max + min) / 2
  if (max !== min) {
    const d = max - min
    s = l > 0.5 ? d / (2 - max - min) : d / (max + min)
    switch (max) {
      case r:
        h = (g - b) / d + (g < b ? 6 : 0)
        break
      case g:
        h = (b - r) / d + 2
        break
      case b:
        h = (r - g) / d + 4
        break
    }
    h /= 6
  }
  return [Math.round(h * 360), Math.round(s * 100), Math.round(l * 100)]
}

function hslToRgb(h: number, s: number, l: number): [number, number, number] {
  h = ((h % 360) + 360) % 360 / 360
  s /= 100
  l /= 100
  if (s === 0) {
    const v = Math.round(l * 255)
    return [v, v, v]
  }
  const q = l < 0.5 ? l * (1 + s) : l + s - l * s
  const p = 2 * l - q
  const hue2rgb = (t: number) => {
    if (t < 0) t += 1
    if (t > 1) t -= 1
    if (t < 1 / 6) return p + (q - p) * 6 * t
    if (t < 1 / 2) return q
    if (t < 2 / 3) return p + (q - p) * (2 / 3 - t) * 6
    return p
  }
  return [
    Math.round(hue2rgb(h + 1 / 3) * 255),
    Math.round(hue2rgb(h) * 255),
    Math.round(hue2rgb(h - 1 / 3) * 255),
  ]
}

/** A hex alpha byte as the shortest decimal that gives the same byte back (0x44 is 0.267:
 *  0.27 would be 0x45). Three places are enough for all 256. */
function alphaFromByte(byte: number): number {
  const short = Number((byte / 255).toFixed(2))
  return Math.round(short * 255) === byte ? short : Number((byte / 255).toFixed(3))
}

export function convertColor(raw: string): LocalToolResult | null {
  const s = raw.trim()
  let r = 0
  let g = 0
  let b = 0
  let a = 1
  let matched = false

  const hexMatch = s.match(/^#([0-9a-fA-F]{3}|[0-9a-fA-F]{6}|[0-9a-fA-F]{8})$/)
  if (hexMatch) {
    const h = hexMatch[1]
    if (h.length === 3) {
      r = parseInt(h[0] + h[0], 16)
      g = parseInt(h[1] + h[1], 16)
      b = parseInt(h[2] + h[2], 16)
    } else {
      r = parseInt(h.slice(0, 2), 16)
      g = parseInt(h.slice(2, 4), 16)
      b = parseInt(h.slice(4, 6), 16)
      if (h.length === 8) a = alphaFromByte(parseInt(h.slice(6, 8), 16))
    }
    matched = true
  }

  const rgbMatch = !matched && s.match(/^rgba?\(\s*(\d{1,3})\s*,\s*(\d{1,3})\s*,\s*(\d{1,3})(?:\s*,\s*(\d+(?:\.\d+)?|\.\d+))?\s*\)$/i)
  if (rgbMatch) {
    r = Number(rgbMatch[1])
    g = Number(rgbMatch[2])
    b = Number(rgbMatch[3])
    const alpha = rgbMatch[4] !== undefined ? Number(rgbMatch[4]) : 1
    if (r <= 255 && g <= 255 && b <= 255 && Number.isFinite(alpha)) {
      a = Math.max(0, Math.min(1, alpha))
      matched = true
    }
  }

  const hslMatch = !matched && s.match(/^hsla?\(\s*(\d{1,3})\s*,\s*(\d{1,3})%\s*,\s*(\d{1,3})%(?:\s*,\s*(\d+(?:\.\d+)?|\.\d+))?\s*\)$/i)
  if (hslMatch) {
    const hIn = Number(hslMatch[1])
    const sIn = Number(hslMatch[2])
    const lIn = Number(hslMatch[3])
    const alpha = hslMatch[4] !== undefined ? Number(hslMatch[4]) : 1
    if (sIn <= 100 && lIn <= 100 && Number.isFinite(alpha)) {
      ;[r, g, b] = hslToRgb(hIn, sIn, lIn)
      a = Math.max(0, Math.min(1, alpha))
      matched = true
    }
  }

  if (!matched) return null

  const toHex = (n: number) => n.toString(16).padStart(2, '0').toUpperCase()
  const hex = `#${toHex(r)}${toHex(g)}${toHex(b)}${a < 1 ? toHex(Math.round(a * 255)) : ''}`
  const rgb = a < 1 ? `rgba(${r}, ${g}, ${b}, ${a})` : `rgb(${r}, ${g}, ${b})`
  const [h, sat, l] = rgbToHsl(r, g, b)
  const hsl = a < 1 ? `hsla(${h}, ${sat}%, ${l}%, ${a})` : `hsl(${h}, ${sat}%, ${l}%)`

  return {
    title: '色碼轉換',
    subtitle: hex,
    kind: 'color',
    items: [
      { label: 'HEX', value: hex, mono: true, swatch: rgb },
      { label: 'RGB', value: rgb, mono: true },
      { label: 'HSL', value: hsl, mono: true },
    ],
    primaryCopy: s.startsWith('#') ? rgb : hex,
  }
}

// ============================================================
// 8. Naming Case Converter
// ============================================================
export function convertCases(raw: string): LocalToolResult | null {
  const cleaned = raw.trim()
  if (!cleaned) return null
  const words = cleaned
    .replace(/([a-z0-9])([A-Z])/g, '$1 $2')
    .replace(/([A-Z]+)([A-Z][a-z])/g, '$1 $2')
    .replace(/[_\-./\s]+/g, ' ')
    .trim()
    .split(/\s+/)
    .filter(Boolean)
    .map((w) => w.toLowerCase())

  if (words.length === 0) return null
  const cap = (w: string) => w.charAt(0).toUpperCase() + w.slice(1)
  const camel = words[0] + words.slice(1).map(cap).join('')
  const pascal = words.map(cap).join('')
  const snake = words.join('_')
  const upperSnake = snake.toUpperCase()
  const kebab = words.join('-')

  return {
    title: '命名風格轉換',
    subtitle: cleaned,
    kind: 'case',
    items: [
      { label: 'camelCase', value: camel, mono: true },
      { label: 'PascalCase', value: pascal, mono: true },
      { label: 'snake_case', value: snake, mono: true },
      { label: 'SCREAMING_SNAKE', value: upperSnake, mono: true },
      { label: 'kebab-case', value: kebab, mono: true },
    ],
    primaryCopy: snake === cleaned ? camel : snake,
  }
}

// ============================================================
// 9. Unicode \uXXXX & HTML Entity Converter
// ============================================================
function safeCodePoint(cp: number, fallback: string): string {
  return Number.isInteger(cp) && cp >= 0 && cp <= 0x10ffff ? String.fromCodePoint(cp) : fallback
}

const NAMED_HTML_ENTITIES: Record<string, string> = {
  quot: '"',
  apos: "'",
  lt: '<',
  gt: '>',
  nbsp: ' ',
  amp: '&',
}

function decodeHtmlEntities(str: string): string {
  // Single-pass decoding so double-encoded entities like &#38;lt; decode once to &lt;.
  return str.replace(/&(?:#x([0-9a-fA-F]+)|#(\d+)|(quot|apos|lt|gt|nbsp|amp));/g, (full, hex, dec, named) => {
    if (hex) return safeCodePoint(parseInt(hex, 16), full)
    if (dec) return safeCodePoint(parseInt(dec, 10), full)
    return NAMED_HTML_ENTITIES[named] ?? full
  })
}

export function convertUnicode(raw: string): LocalToolResult | null {
  const trimmed = raw.trim()
  if (!trimmed) return null
  const hasUniEsc = /\\u[0-9a-fA-F]{4}|\\u\{[0-9a-fA-F]+\}/.test(trimmed)
  const hasHtmlEnt = /&(?:amp|lt|gt|quot|apos|nbsp|#\d+|#x[0-9a-fA-F]+);/.test(trimmed)

  const items: LocalToolItem[] = []
  let primaryCopy = ''

  if (hasUniEsc) {
    const decoded = trimmed
      .replace(/\\u\{([0-9a-fA-F]+)\}/g, (full, h) => safeCodePoint(parseInt(h, 16), full))
      .replace(/\\u([0-9a-fA-F]{4})/g, (_, h) => String.fromCharCode(parseInt(h, 16)))
    items.push({ label: 'Unicode 解碼', value: decoded, mono: true })
    primaryCopy = decoded
  }
  if (hasHtmlEnt) {
    const decoded = decodeHtmlEntities(trimmed)
    items.push({ label: 'HTML 實體解碼', value: decoded, mono: true })
    if (!primaryCopy) primaryCopy = decoded
  }

  // Encode astral characters (emoji, etc.) as full UTF-16 surrogate pairs (\uXXXX\uYYYY)
  // rather than dropping the trailing surrogate.
  let encoded = ''
  for (let i = 0; i < trimmed.length; i++) {
    const code = trimmed.charCodeAt(i)
    encoded += code > 127 ? `\\u${code.toString(16).padStart(4, '0')}` : trimmed[i]
  }
  if (!hasUniEsc) {
    items.push({ label: 'Unicode Escape (\\uXXXX)', value: encoded, mono: true })
    if (!primaryCopy) primaryCopy = encoded
  }

  return {
    title: 'Unicode / HTML 實體轉換',
    kind: 'unicode',
    items,
    primaryCopy,
  }
}

// ============================================================
// 10. UUID v4, Password, Hash, Text Stats
// ============================================================
function makeUuidV4(): string {
  if (typeof crypto !== 'undefined' && typeof crypto.randomUUID === 'function') {
    return crypto.randomUUID()
  }
  const bytes = new Uint8Array(16)
  crypto.getRandomValues(bytes)
  bytes[6] = (bytes[6] & 0x0f) | 0x40
  bytes[8] = (bytes[8] & 0x3f) | 0x80
  const hex = Array.from(bytes, (b) => b.toString(16).padStart(2, '0')).join('')
  return `${hex.slice(0, 8)}-${hex.slice(8, 12)}-${hex.slice(12, 16)}-${hex.slice(16, 20)}-${hex.slice(20)}`
}

export function generateUuids(countRaw: string): LocalToolResult {
  const n = Math.max(1, Math.min(20, parseInt(countRaw.trim(), 10) || 1))
  const list = Array.from({ length: n }, () => makeUuidV4())
  if (n === 1) {
    const u = list[0]
    return {
      title: 'UUID v4 產生器',
      kind: 'uuid',
      items: [
        { label: '標準格式 (小寫)', value: u, mono: true },
        { label: '大寫格式', value: u.toUpperCase(), mono: true },
        { label: '無連字號 (32 碼)', value: u.replace(/-/g, ''), mono: true },
      ],
      primaryCopy: u,
    }
  }
  const joined = list.join('\n')
  return {
    title: `UUID v4 產生器（${n} 組）`,
    kind: 'uuid',
    items: [{ label: `${n} 組 UUID`, value: joined, mono: true, codeLang: 'text' }],
    primaryCopy: joined,
  }
}

function randomFromCharset(len: number, charset: string): string {
  const buf = new Uint32Array(len)
  crypto.getRandomValues(buf)
  let out = ''
  for (let i = 0; i < len; i++) {
    out += charset[buf[i] % charset.length]
  }
  return out
}

export function generatePassword(lenRaw: string): LocalToolResult {
  const len = Math.max(8, Math.min(64, parseInt(lenRaw.trim(), 10) || 16))
  const strong = randomFromCharset(
    len,
    'ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnopqrstuvwxyz23456789!@#$%^&*-_+='
  )
  const alnum = randomFromCharset(
    len,
    'ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnopqrstuvwxyz23456789'
  )
  return {
    title: `安全隨機密碼（${len} 碼・本地產生）`,
    kind: 'password',
    items: [
      { label: '高強度（含符號）', value: strong, mono: true },
      { label: '純英數（無易混淆字元）', value: alnum, mono: true },
    ],
    primaryCopy: strong,
  }
}

export async function computeHashes(text: string): Promise<LocalToolResult> {
  const bytes = new TextEncoder().encode(text)
  if (typeof crypto === 'undefined' || !crypto.subtle) {
    return {
      title: '本地雜湊計算不可用',
      kind: 'hash',
      items: [
        {
          label: '原因',
          value: '目前環境未提供 Web Crypto（crypto.subtle）介面，請使用桌面版或安全來源執行。',
          copyable: false,
        },
      ],
    }
  }
  const digestHex = async (algo: string) => {
    const buf = await crypto.subtle.digest(algo, bytes)
    return Array.from(new Uint8Array(buf), (b) => b.toString(16).padStart(2, '0')).join('')
  }
  const [sha256, sha1, sha512] = await Promise.all([
    digestHex('SHA-256'),
    digestHex('SHA-1'),
    digestHex('SHA-512'),
  ])
  return {
    title: '本地雜湊計算（Web Crypto）',
    subtitle: `${bytes.length} bytes`,
    kind: 'hash',
    items: [
      { label: 'SHA-256', value: sha256, mono: true },
      { label: 'SHA-1', value: sha1, mono: true },
      { label: 'SHA-512', value: sha512, mono: true },
    ],
    primaryCopy: sha256,
  }
}

/** How much is selected, as the toolbar and the Alt+Q panel count it (count_chars in
 *  screen_text.py): spaces and punctuation too, no line breaks. */
export function countChars(text: string): number {
  return Array.from(text.replace(/[\r\n]/g, '')).length
}

export function countTextStats(text: string): LocalToolResult {
  const chars = Array.from(text).length
  const noSpace = Array.from(text.replace(/\s+/g, '')).length
  const bytes = new TextEncoder().encode(text).length
  const lines = text ? text.split(/\r?\n/).length : 0
  const cjk = (text.match(/[\u4e00-\u9fff\u3040-\u30ff\uac00-\ud7af]/g) || []).length
  const words = (text.match(/[A-Za-z0-9_]+/g) || []).length
  const summary = `${chars} 字元 / ${bytes} Bytes / ${lines} 行`
  return {
    title: '文字與位元組統計',
    kind: 'count',
    items: [
      { label: '總字元數', value: String(chars), mono: true },
      { label: '不含空白字元', value: String(noSpace), mono: true },
      { label: 'UTF-8 位元組 (Bytes)', value: String(bytes), mono: true },
      { label: '行數', value: String(lines), mono: true },
      { label: '中日韓字 / 英文單詞', value: `${cjk} / ${words}`, mono: true, copyable: false },
    ],
    primaryCopy: summary,
  }
}

// ============================================================
// Unified Slash Command Runner
// ============================================================
export async function runLocalSlashCommand(
  cmd: string,
  arg: string
): Promise<LocalToolResult | null> {
  const c = cmd.toLowerCase()
  switch (c) {
    case 'ts':
      return convertTimestamp(arg) || {
        title: 'Timestamp 轉換失敗',
        kind: 'timestamp',
        items: [{ label: '提示', value: '請輸入 10/13 碼時間戳、YYYY-MM-DD HH:mm:ss，或留空取得目前時間', copyable: false }],
      }
    case 'jwt':
      return decodeJwt(arg) || {
        title: 'JWT 解碼失敗',
        kind: 'jwt',
        items: [{ label: '提示', value: '請貼上有效的三段式 JWT Token（eyJ...）', copyable: false }],
      }
    case 'json':
      return analyzeJson(arg, true) || {
        title: 'JSON 工具',
        kind: 'json',
        items: [{ label: '提示', value: '請在 /json 後貼上 JSON 內容', copyable: false }],
      }
    case 'b64':
      return arg.trim()
        ? buildBase64EncodeResult(arg)
        : { title: 'Base64 編碼', kind: 'base64', items: [{ label: '提示', value: '請輸入要編碼的文字，例如 /b64 Hello 世界', copyable: false }] }
    case 'b64d':
      return buildBase64DecodeResult(arg) || {
        title: 'Base64 解碼失敗',
        kind: 'base64',
        items: [{ label: '提示', value: '輸入不是有效的 UTF-8 Base64 字串', copyable: false }],
      }
    case 'url':
      return arg.trim()
        ? buildUrlEncodeResult(arg)
        : { title: 'URL 編碼', kind: 'url', items: [{ label: '提示', value: '請輸入要編碼的字串', copyable: false }] }
    case 'urld':
      return buildUrlDecodeResult(arg) || {
        title: 'URL 解碼失敗',
        kind: 'url',
        items: [{ label: '提示', value: '輸入不是有效的 URL 編碼字串', copyable: false }],
      }
    case 'calc':
      return buildCalcResult(arg) || {
        title: '計算機語法錯誤',
        kind: 'calc',
        items: [{ label: '提示', value: '支援 + - * / × ÷ % ** ()、0xFF、sqrt/round/pow/pi 等運算', copyable: false }],
      }
    case 'case':
      return convertCases(arg) || {
        title: '命名風格轉換',
        kind: 'case',
        items: [{ label: '提示', value: '請輸入變數名稱，例如 /case user_profile_id', copyable: false }],
      }
    case 'color':
      return convertColor(arg) || {
        title: '色碼轉換失敗',
        kind: 'color',
        items: [{ label: '提示', value: '支援 #RGB、#RRGGBB、#RRGGBBAA、rgb(r,g,b)、hsl(h,s%,l%)', copyable: false }],
      }
    case 'uuid':
      return generateUuids(arg)
    case 'pass':
      return generatePassword(arg)
    case 'hash':
      return arg
        ? computeHashes(arg)
        : { title: '雜湊計算', kind: 'hash', items: [{ label: '提示', value: '請輸入要計算雜湊的文字，例如 /hash secret', copyable: false }] }
    case 'uni':
      return convertUnicode(arg) || {
        title: 'Unicode 轉換',
        kind: 'unicode',
        items: [{ label: '提示', value: '請輸入文字或 \\uXXXX 序列', copyable: false }],
      }
    case 'count':
      return countTextStats(arg)
    default:
      return null
  }
}

// ============================================================
// Real-time Auto-Detector (runs as user types/pastes)
// ============================================================
function looksLikeBase64Payload(text: string): boolean {
  const s = text.trim()
  if (s.length < 8 || s.length > 4000 || /\s/.test(s)) return false
  if (!/^[A-Za-z0-9+/=_-]+$/.test(s)) return false
  if (s.includes('.')) return false // avoid JWT or domains
  const hasSignal = s.endsWith('=') || /[+/]/.test(s) || (s.length >= 16 && s.length % 4 === 0)
  if (!hasSignal) return false
  const decoded = base64Decode(s)
  if (!decoded || decoded.length < 3) return false
  // Ensure printable UTF-8 text (no binary garbage)
  if (/[\x00-\x08\x0e-\x1f]/.test(decoded)) return false
  return /[\s{}"':;,\u4e00-\u9fff]/.test(decoded) || s.endsWith('=')
}

export function detectInstantSuggestions(
  input: string,
  webShortcuts: WebShortcut[],
  disabledTools: string[] = []
): InstantSuggestion[] {
  const trimmed = input.trim()
  if (!trimmed || trimmed.startsWith('/')) return []
  // Skip live auto-detection on huge pasted documents so typing never stalls.
  if (trimmed.length > 20_000) return []
  const disabled = new Set(disabledTools.map((d) => d.toLowerCase()))
  const out: InstantSuggestion[] = []

  // 1. Direct calculator: "= 1280 * 1.05"
  const expr = disabled.has('calc') ? null : calcExpression(trimmed)
  if (expr !== null) {
    const res = buildCalcResult(expr)
    if (res && res.primaryCopy) {
      out.push({
        id: 'inst-calc',
        kind: 'tool',
        badge: '計算',
        title: res.primaryCopy,
        preview: res.items.slice(1).map((i) => `${i.label}: ${i.value}`).join(' · ') || '本地計算（按 Enter 複製）',
        copyValue: res.primaryCopy,
        toolResult: res,
      })
      return out
    }
  }

  // 2. Web shortcut auto-pattern match (e.g. PROJ-1234 -> Jira)
  const patMatch = matchAutoPatternShortcut(trimmed, webShortcuts)
  if (patMatch) {
    out.push({
      id: `inst-web-${patMatch.shortcut.id}`,
      kind: 'web',
      badge: patMatch.shortcut.name,
      title: `開啟 ${trimmed}`,
      preview: patMatch.url,
      url: patMatch.url,
    })
  }

  // 3. Raw HTTP(S) URL
  if (isRawHttpUrl(trimmed)) {
    out.push({
      id: 'inst-raw-url',
      kind: 'web',
      badge: '網址',
      title: '在瀏覽器開啟',
      preview: trimmed.length > 68 ? `${trimmed.slice(0, 68)}…` : trimmed,
      url: trimmed,
    })
    if (!disabled.has('urld') && (trimmed.includes('%') || trimmed.includes('?'))) {
      const dec = buildUrlDecodeResult(trimmed)
      if (dec) {
        out.push({
          id: 'inst-urld',
          kind: 'tool',
          badge: 'URL 解析',
          title: '解碼與拆解 Query 參數',
          preview: dec.primaryCopy && dec.primaryCopy.length > 64 ? `${dec.primaryCopy.slice(0, 64)}…` : dec.primaryCopy || '',
          copyValue: dec.primaryCopy,
          toolResult: dec,
        })
      }
    }
    return out
  }

  // 4. JWT Token
  if (!disabled.has('jwt') && (trimmed.startsWith('eyJ') || /^Bearer\s+eyJ/i.test(trimmed))) {
    const jwt = decodeJwt(trimmed)
    if (jwt) {
      const expItem = jwt.items.find((i) => i.badge)
      out.push({
        id: 'inst-jwt',
        kind: 'tool',
        badge: expItem ? `JWT・${expItem.badge}` : 'JWT 解碼',
        title: expItem ? expItem.value : '本地已解碼 Payload（不外傳）',
        preview: '點「展開」檢視完整 Header / Payload，或直接複製 JSON',
        copyValue: jwt.primaryCopy,
        toolResult: jwt,
      })
      return out
    }
  }

  // 5. Unix Timestamp or ISO Date
  if (!disabled.has('ts') && (/^-?\d{10}$/.test(trimmed) || /^-?\d{13}$/.test(trimmed))) {
    const ts = convertTimestamp(trimmed)
    if (ts) {
      out.push({
        id: 'inst-ts',
        kind: 'tool',
        badge: 'Timestamp',
        title: ts.items[0].value,
        preview: `${ts.items[2].value} · UTC ${ts.items[1].value}`,
        copyValue: ts.items[0].value,
        toolResult: ts,
      })
      return out
    }
  }

  // 6. Color Code
  if (!disabled.has('color') && /^(#[0-9a-fA-F]{3,8}|rgba?\(|hsla?\()/i.test(trimmed)) {
    const col = convertColor(trimmed)
    if (col) {
      out.push({
        id: 'inst-color',
        kind: 'tool',
        badge: '色碼',
        title: col.items.map((i) => i.value).join('  ·  '),
        preview: '點擊複製轉換後色碼或展開預覽',
        copyValue: col.primaryCopy,
        swatch: col.items[0].swatch,
        toolResult: col,
      })
      return out
    }
  }

  // 7. JSON Object / Array
  if (
    !disabled.has('json') &&
    ((trimmed.startsWith('{') && trimmed.endsWith('}')) ||
      (trimmed.startsWith('[') && trimmed.endsWith(']')))
  ) {
    const js = analyzeJson(trimmed, false)
    if (js) {
      out.push({
        id: 'inst-json',
        kind: 'tool',
        badge: 'JSON',
        title: js.subtitle || '有效 JSON',
        preview: '一鍵美化、壓縮或轉 TypeScript Interface',
        copyValue: js.primaryCopy,
        toolResult: js,
      })
      return out
    }
  }

  // 8. Percent-encoded URL string
  if (!disabled.has('urld') && /%[0-9A-Fa-f]{2}/.test(trimmed) && !trimmed.includes('\n')) {
    const dec = buildUrlDecodeResult(trimmed)
    if (dec && dec.primaryCopy && dec.primaryCopy !== trimmed) {
      out.push({
        id: 'inst-urld',
        kind: 'tool',
        badge: 'URL 解碼',
        title: dec.primaryCopy.length > 64 ? `${dec.primaryCopy.slice(0, 64)}…` : dec.primaryCopy,
        preview: '已自動解碼百分比字元',
        copyValue: dec.primaryCopy,
        toolResult: dec,
      })
    }
  }

  // 9. Unicode \uXXXX / \u{...} or HTML entities
  if (
    !disabled.has('uni') &&
    /\\u[0-9a-fA-F]{4}|\\u\{[0-9a-fA-F]+\}|&(?:amp|lt|gt|quot|apos|nbsp|#\d+|#x[0-9a-fA-F]+);/.test(trimmed)
  ) {
    const uni = convertUnicode(trimmed)
    if (uni && uni.primaryCopy && uni.primaryCopy !== trimmed) {
      out.push({
        id: 'inst-uni',
        kind: 'tool',
        badge: 'Unicode',
        title: uni.primaryCopy.length > 64 ? `${uni.primaryCopy.slice(0, 64)}…` : uni.primaryCopy,
        preview: '已自動解碼轉義字元',
        copyValue: uni.primaryCopy,
        toolResult: uni,
      })
    }
  }

  // 10. Base64 auto-detect
  if (!disabled.has('b64d') && out.length === 0 && looksLikeBase64Payload(trimmed)) {
    const b64 = buildBase64DecodeResult(trimmed)
    if (b64 && b64.primaryCopy) {
      out.push({
        id: 'inst-b64d',
        kind: 'tool',
        badge: 'Base64 解碼',
        title: b64.primaryCopy.length > 64 ? `${b64.primaryCopy.slice(0, 64)}…` : b64.primaryCopy,
        preview: '偵測到 Base64 字串，可本地解碼',
        copyValue: b64.primaryCopy,
        toolResult: b64,
      })
    }
  }

  return out
}
