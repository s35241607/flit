import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { loadingKey, playingKey, stopSpeaking, toggleSpeak } from '../tts'

class FakeAudio {
  static made: FakeAudio[] = []
  static refuse = ''
  onended: (() => void) | null = null
  onerror: (() => void) | null = null
  playing = false
  currentTime = 0
  constructor(public src: string) {
    FakeAudio.made.push(this)
  }
  play() {
    if (FakeAudio.refuse === this.src) return Promise.reject(new Error('refused'))
    this.playing = true
    return Promise.resolve()
  }
  pause() {
    this.playing = false
  }
  removeAttribute() {}
  load() {}
  end() {
    this.playing = false
    this.onended?.()
  }
}

const settle = () => new Promise((r) => setTimeout(r, 0))
const playing = () => FakeAudio.made.filter((a) => a.playing).map((a) => a.src)
const PARTS = ['one', 'two', 'three', 'four']
const spoken: string[] = []
let clip: (i: number) => Promise<unknown>
const synthesize = vi.fn((_text: string, _lang: string, _slow: boolean, i: number) => clip(i))

describe('speech in parts', () => {
  beforeEach(() => {
    stopSpeaking()
    synthesize.mockClear()
    FakeAudio.made = []
    FakeAudio.refuse = ''
    spoken.length = 0
    clip = async (i) => ({ ok: true, dataUrl: `clip${i}`, parts: PARTS })
    const speechSynthesis = { cancel() {}, speak: (u: { text: string }) => spoken.push(u.text) }
    vi.stubGlobal('window', { pywebview: { api: { synthesize_speech: synthesize } }, speechSynthesis })
    vi.stubGlobal('Audio', FakeAudio)
    vi.stubGlobal('SpeechSynthesisUtterance', class { constructor(public text: string) {} })
  })
  afterEach(() => vi.unstubAllGlobals())

  it('plays the first part while the rest is still being made', async () => {
    clip = (i) => (i ? new Promise(() => {}) : Promise.resolve({ ok: true, dataUrl: 'clip0', parts: PARTS }))
    void toggleSpeak('k', 'text')
    expect(loadingKey.value).toBe('k')
    await settle()
    expect(playing()).toEqual(['clip0'])
    expect([loadingKey.value, playingKey.value]).toEqual([null, 'k'])
    expect(synthesize.mock.calls.map((c) => c[3])).toEqual([0, 1, 2]) // two ahead, not all
  })

  it('plays every part once, in order, passing over one without sound', async () => {
    clip = async (i) => ({ ok: true, dataUrl: i === 1 ? '' : `clip${i}`, parts: PARTS })
    const run = toggleSpeak('k', 'text')
    for (const src of ['clip0', 'clip2', 'clip3']) {
      await settle()
      expect(playing()).toEqual([src])
      expect(playingKey.value).toBe('k')
      FakeAudio.made.find((a) => a.src === src)!.end()
    }
    await run
    expect(playingKey.value).toBe(null)
    expect(synthesize).toHaveBeenCalledTimes(4)
    expect(spoken).toEqual([])
  })

  it('stops for good, and asks for nothing more', async () => {
    void toggleSpeak('k', 'text')
    await settle()
    void toggleSpeak('k', 'text') // the button again
    await settle()
    expect(playing()).toEqual([])
    expect([loadingKey.value, playingKey.value]).toEqual([null, null])
    expect(synthesize).toHaveBeenCalledTimes(3)
  })

  it('leaves only what is left to the voice of Windows', async () => {
    clip = async (i) => (i === 2 ? { ok: false, error: 'offline' } : { ok: true, dataUrl: `clip${i}`, parts: PARTS })
    void toggleSpeak('k', 'text')
    await settle()
    FakeAudio.made[0].end()
    await settle()
    expect(spoken).toEqual([])
    FakeAudio.made[1].end()
    await settle()
    expect(spoken).toEqual(['three\nfour'])
    expect(playingKey.value).toBe('k')
  })

  it('hands the whole text over when nothing can be made, has sound, or may play', async () => {
    clip = async () => ({ ok: false, error: 'offline' })
    await toggleSpeak('a', 'text')
    clip = async () => ({ ok: true, dataUrl: '', parts: PARTS })
    await toggleSpeak('b', 'text')
    clip = async (i) => ({ ok: true, dataUrl: `clip${i}`, parts: PARTS })
    FakeAudio.refuse = 'clip0'
    await toggleSpeak('c', 'text')
    expect(spoken).toEqual(['text', 'text', 'text'])
  })
})
