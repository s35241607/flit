import { describe, expect, it } from 'vitest'
import type { ModelOption, StreamEventPayload } from '../../types'
import {
  BLOCK_REASONS,
  anyApprovalSending,
  approvalFrom,
  approvalTitle,
  computerAvailability,
  computerInertReason,
  folderName,
  lineCount,
  oldestApproval,
  revealText,
  settleToolCalls,
  toolCallFrom,
  upsertToolCall,
} from '../toolCalls'

const toolEvent = (over: Partial<StreamEventPayload> = {}): StreamEventPayload => ({
  type: 'tool_call',
  presetId: 'dev',
  messageId: 'm1',
  toolCallId: 't1',
  toolCallName: 'PowerShell',
  kind: 'command',
  summary: 'npm test',
  status: 'running',
  labels: ['network'],
  block: '',
  remembered: false,
  ...over,
})

describe('toolCallFrom', () => {
  it('reads a snapshot and cleans unknown values', () => {
    expect(toolCallFrom(toolEvent())).toEqual({
      id: 't1', name: 'PowerShell', kind: 'command', summary: 'npm test', status: 'running',
      labels: ['network'], block: '', remembered: false,
    })
    const odd = toolCallFrom(toolEvent({ kind: 'nope', status: 'weird', labels: ['network', 'x', 3 as never] }))
    expect(odd?.kind).toBe('other')
    expect(odd?.status).toBe('running')
    expect(odd?.labels).toEqual(['network'])
    expect(toolCallFrom({ type: 'delta', presetId: 'dev' })).toBeNull()
    expect(toolCallFrom(toolEvent({ toolCallId: '' }))).toBeNull()
  })

  it('keeps one row per id and its summary when a later snapshot has none', () => {
    let list = upsertToolCall(undefined, toolCallFrom(toolEvent({ summary: '' }))!)
    list = upsertToolCall(list, toolCallFrom(toolEvent({ status: 'asking' }))!)
    list = upsertToolCall(list, toolCallFrom(toolEvent({ toolCallId: 't2', summary: 'b' }))!)
    list = upsertToolCall(list, toolCallFrom(toolEvent({ status: 'done', summary: '' }))!)
    expect(list.map((t) => [t.id, t.status, t.summary])).toEqual([
      ['t1', 'done', 'npm test'],
      ['t2', 'running', 'b'],
    ])
  })

  it('cancels what still runs or waits when the reply ends', () => {
    const list = [
      toolCallFrom(toolEvent({ status: 'running' }))!,
      toolCallFrom(toolEvent({ toolCallId: 't2', status: 'asking' }))!,
      toolCallFrom(toolEvent({ toolCallId: 't3', status: 'done' }))!,
    ]
    expect(settleToolCalls(list)?.map((t) => t.status)).toEqual(['cancelled', 'cancelled', 'done'])
    expect(settleToolCalls(undefined)).toBeUndefined()
  })
})

describe('approvalFrom', () => {
  const interrupt = (over: Partial<StreamEventPayload> = {}): StreamEventPayload => ({
    type: 'interrupt',
    presetId: 'dev',
    messageId: 'm1',
    interruptId: 'i1',
    reason: 'tool_call',
    toolCallId: 't1',
    card: { kind: 'write', tool: 'Write', path: 'a.txt', preview: 'hi', exists: false, lines: 1 },
    labels: ['outside'],
    remember: 'edits',
    expiresAt: 123,
    ...over,
  })

  it('reads a card as plain data', () => {
    expect(approvalFrom(interrupt())).toEqual({
      interruptId: 'i1', toolCallId: 't1',
      card: { kind: 'write', tool: 'Write', path: 'a.txt', preview: 'hi', exists: false, lines: 1 },
      labels: ['outside'], remember: 'edits', expiresAt: 123,
    })
  })

  it('drops what it does not know', () => {
    const odd = approvalFrom(
      interrupt({ remember: 'everything', card: { kind: 'x' as never, tool: 'T', command: 5 as never, exists: 'yes' as never } })
    )
    expect(odd?.remember).toBe('')
    expect(odd?.card).toEqual({ kind: 'other', tool: 'T' })
    expect(approvalFrom(interrupt({ reason: 'other' }))).toBeNull()
    expect(approvalFrom(interrupt({ interruptId: '' }))).toBeNull()
  })

  it('asks the right question', () => {
    expect(approvalTitle({ kind: 'write', tool: 'Write', exists: true }, [])).toBe('要覆寫這個檔案嗎？')
    expect(approvalTitle({ kind: 'write', tool: 'Write' }, [])).toBe('要建立這個檔案嗎？')
    expect(approvalTitle({ kind: 'read', tool: 'Read' }, ['outside'])).toBe('要讀取資料夾外的檔案嗎？')
    expect(approvalTitle({ kind: 'command', tool: 'PowerShell' }, [])).toBe('要執行這個指令嗎？')
  })

  it('finds the oldest card not already answered', () => {
    const a = approvalFrom(interrupt())!
    const b = approvalFrom(interrupt({ interruptId: 'i2' }))!
    expect(oldestApproval([{ id: 'm0' }, { id: 'm1', approvals: [{ ...a, sending: true }, b] }])).toEqual({
      messageId: 'm1',
      approval: b,
    })
    expect(oldestApproval([{ id: 'm0', approvals: [] }])).toBeNull()
  })
})

describe('computer access availability', () => {
  const cc = (computerAccess?: boolean): ModelOption => ({ slug: 'cc:claude-haiku-5-5', label: 'Haiku', engine: 'claude-code', computerAccess })

  it('follows the host and the engine', () => {
    expect(computerAvailability('gemini-4', [cc(true)])).toBe('none')
    expect(computerAvailability('cc:claude-haiku-5-5', [cc(true)])).toBe('ready')
    expect(computerAvailability('cc:claude-haiku-5-5@low', [cc(false)])).toBe('outdated')
    expect(computerAvailability('cc:claude-haiku-5-5', [cc()])).toBe('ready')
    expect(computerInertReason('outdated')).toContain('2.1.337')
    expect(computerInertReason('ready')).toBe('')
  })

  it('names a folder by its last part', () => {
    expect(folderName('D:\\code\\flit\\')).toBe('flit')
    expect(folderName('C:/Users/a/proj')).toBe('proj')
    expect(folderName(undefined)).toBe('')
  })
})

describe('approval card safety', () => {
  const shown = (text: string) => revealText(text).map((seg) => (seg.mark ? `[${seg.text}]` : seg.text)).join('')

  it('shows invisible and direction characters', () => {
    expect(shown('Remove-Item a\u202etxt.exe')).toBe('Remove-Item a[<U+202E>]txt.exe')
    expect(shown('Get-Date\u200b')).toBe('Get-Date[<U+200B>]')
    expect(revealText('a\u2066b').filter((seg) => seg.mark)).toHaveLength(1)
  })

  it('folds runs of blank lines and spaces that would push text out of view', () => {
    expect(shown('Get-Date\n\n\n\n\nRemove-Item x')).toBe('Get-Date\n[⋯ 4 行空白 ⋯]\nRemove-Item x')
    expect(shown('a\n  \n\t\n \nb')).toBe('a\n[⋯ 3 行空白 ⋯]\nb')
    expect(shown('echo a' + ' '.repeat(120) + '; rm b')).toBe('echo a[⋯ 120 個空白 ⋯]; rm b')
  })

  it('leaves ordinary text as written', () => {
    const code = 'def f():\n    return 1\n\n\nprint(f())'
    expect(revealText(code)).toEqual([{ text: code }])
    expect(revealText('')).toEqual([])
    expect(shown('npm test && echo ok')).toBe('npm test && echo ok')
    // Full-width and no-break spaces are ordinary in Chinese text and in prices.
    expect(shown('　第一段\n　第二段，NT$ 300')).toBe('　第一段\n　第二段，NT$ 300')
  })

  it('shows control, tag and unusual space characters, and long runs of any space', () => {
    expect(shown('Get-Date\u0008\u001b[2K')).toBe('Get-Date[<U+0008>][<U+001B>][2K')
    expect(shown('a bㅤc')).toBe('a[<U+2003>]b[<U+3164>]c')
    expect(shown('ok\u{e0041}')).toBe('ok[<U+E0041>]')
    expect(shown('echo a' + '　'.repeat(90) + '; rm b')).toBe('echo a[⋯ 90 個空白 ⋯]; rm b')
    expect(shown('a\n　\n \n \nb')).toBe('a\n[⋯ 3 行空白 ⋯]\nb')
  })

  it('never returns markup: text stays text', () => {
    const segs = revealText('<img src=x onerror=alert(1)>\u200b')
    expect(segs[0]).toEqual({ text: '<img src=x onerror=alert(1)>' })
    expect(segs[1].mark).toBe(true)
  })

  it('counts lines', () => {
    expect(lineCount('')).toBe(0)
    expect(lineCount('a')).toBe(1)
    expect(lineCount('a\nb\n')).toBe(2)
    expect(lineCount('a\n\nb')).toBe(3)
  })

  it('knows when an answer is on its way', () => {
    const card = (sending: boolean) => ({ ...approvalFrom({ type: 'interrupt', presetId: 'dev', interruptId: sending ? 'i1' : 'i2', toolCallId: 't1', card: { kind: 'command', tool: 'PowerShell', command: 'x' } })!, sending })
    expect(anyApprovalSending([{ approvals: [card(false)] }])).toBe(false)
    expect(anyApprovalSending([{ approvals: [card(false)] }, { approvals: [card(true)] }])).toBe(true)
    expect(anyApprovalSending([{}])).toBe(false)
  })

  it('names the new block reasons', () => {
    expect(BLOCK_REASONS['path-form']).toContain('路徑')
    expect(BLOCK_REASONS.malformed).toBeTruthy()
  })
})
