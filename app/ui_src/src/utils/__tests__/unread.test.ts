import { describe, expect, it } from 'vitest'
import { unreadAfterTurn, unreadAfterView } from '../unread'

describe('unread presets', () => {
  it('marks a reply that ended out of view', () => {
    expect(unreadAfterTurn([], 'code', 'casual', true)).toEqual(['code']) // another preset in front
    expect(unreadAfterTurn([], 'casual', 'casual', false)).toEqual(['casual']) // window without focus
    expect(unreadAfterTurn([], 'casual', 'casual', true)).toEqual([]) // seen as it ended
    expect(unreadAfterTurn(['code'], 'code', 'casual', true)).toEqual(['code']) // once
  })

  it('clears the chat that comes into view in a focused window', () => {
    expect(unreadAfterView(['casual', 'code'], 'code', true)).toEqual(['casual'])
    expect(unreadAfterView(['casual', 'code'], 'code', false)).toEqual(['casual', 'code'])
  })
})
