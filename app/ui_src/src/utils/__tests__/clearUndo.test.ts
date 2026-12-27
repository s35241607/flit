import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { ref } from 'vue'
import { UNDO_CLEAR_MS, joinDrafts, useClearUndo, type ClearedChat } from '../../composables/useClearUndo'
import type { ChatMessage, ImageAttachment } from '../../types'

const message = { id: 'u-1', role: 'user', content: '你好', timestamp: 1 } as ChatMessage
const file = (id: string) => ({ id, name: `${id}.png`, dataUrl: 'data:,' }) as ImageAttachment
const chat = (over: Partial<ClearedChat> = {}): ClearedChat => ({
  presetId: 'casual', presetName: '閒聊', messages: [], draft: '', files: [], quote: '', ...over,
})

describe('復原 after 清空', () => {
  const host = vi.fn(async (_id: string) => undefined)
  const undoHost = vi.fn(async (_pid: string, _id: string) => true)
  beforeEach(() => {
    vi.useFakeTimers()
    vi.clearAllMocks()
    vi.stubGlobal('window', globalThis)
  })
  afterEach(() => {
    vi.useRealTimers()
    vi.unstubAllGlobals()
  })

  it('gives back the messages, the draft and the files, once', async () => {
    const undo = useClearUndo(ref('casual'))
    const all = chat({ messages: [message], draft: '寫到一半', files: [file('a')], quote: '引用', conversationId: 'c1' })
    expect(await undo.clear(all, host)).toBe(true)
    const id = host.mock.calls[0][0]
    const got = await undo.take(undoHost)
    expect(got).toMatchObject({ chat: all, known: true })
    expect(undoHost).toHaveBeenCalledWith('casual', id)
    expect(await undo.take(undoHost)).toBeNull()
  })

  it('offers nothing when there was nothing to clear', async () => {
    const undo = useClearUndo(ref('casual'))
    expect(await undo.clear(chat({ draft: '  ' }), host)).toBe(false)
    expect(host).toHaveBeenCalledWith('')
    expect(undo.visible.value).toBe(false)
  })

  it('forgets everything when the time is up', async () => {
    const undo = useClearUndo(ref('casual'))
    await undo.clear(chat({ messages: [message] }), host)
    vi.advanceTimersByTime(UNDO_CLEAR_MS - 1)
    expect(undo.visible.value).toBe(true)
    vi.advanceTimersByTime(1)
    expect(undo.offer.value).toBeNull()
  })

  it('keeps the conversation when Ctrl + L is pressed twice', async () => {
    const undo = useClearUndo(ref('casual'))
    await undo.clear(chat({ messages: [message], draft: '一' }), host)
    vi.advanceTimersByTime(UNDO_CLEAR_MS - 1)
    await undo.clear(chat({ draft: '二', files: [file('b')] }), host)
    vi.advanceTimersByTime(UNDO_CLEAR_MS - 1) // the time starts over
    expect(host.mock.calls[1][0]).toBe(host.mock.calls[0][0])
    const got = await undo.take(undoHost)
    expect(got?.chat).toMatchObject({ messages: [message], draft: '一\n\n二', files: [file('b')] })
  })

  it('is offered only in the preset it belongs to', async () => {
    const active = ref('casual')
    const undo = useClearUndo(active)
    await undo.clear(chat({ messages: [message] }), host)
    active.value = 'translate'
    expect(undo.visible.value).toBe(false)
    expect(await undo.take(undoHost)).toBeNull()
    undo.drop('translate')
    active.value = 'casual'
    expect(undo.visible.value).toBe(true)
    undo.drop('casual')
    expect(undo.visible.value).toBe(false)
  })

  it('waits for the host to have cleared before it asks for the conversation back', async () => {
    const undo = useClearUndo(ref('casual'))
    let done = () => {}
    void undo.clear(chat({ messages: [message] }), () => new Promise<void>((r) => (done = r)))
    const taking = undo.take(undoHost)
    await Promise.resolve()
    expect(undoHost).not.toHaveBeenCalled()
    expect(undo.undoing.value).toBe(true)
    done()
    expect((await taking)?.known).toBe(true)
    expect(undo.undoing.value).toBe(false)
  })

  it('does not go back to a saved conversation that was deleted meanwhile', async () => {
    const undo = useClearUndo(ref('casual'))
    await undo.clear(chat({ messages: [message], conversationId: 'c1' }), host)
    undo.forgetConversation('c2')
    expect(undo.offer.value?.conversationId).toBe('c1')
    undo.forgetConversation('c1')
    expect(undo.offer.value?.conversationId).toBeUndefined()
    expect(undo.offer.value?.messages).toEqual([message])
  })

  it('loses neither text when something was typed meanwhile', () => {
    expect(joinDrafts('舊', '新')).toBe('舊\n\n新')
    expect(joinDrafts('', '新')).toBe('新')
    expect(joinDrafts('舊', ' ')).toBe('舊')
  })
})
