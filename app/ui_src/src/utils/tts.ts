import { ref } from 'vue'
import { callApi, hasBridge } from './bridge'

export const playingKey = ref<string | null>(null)
export const loadingKey = ref<string | null>(null)

let currentAudio: HTMLAudioElement | null = null
let requestSeq = 0
const PARTS_AHEAD = 2 // parts fetched while one plays

export function stopSpeaking(): void {
  requestSeq++
  if (currentAudio) {
    const audio = currentAudio
    currentAudio = null
    audio.onended = null
    audio.onerror = null
    try {
      audio.pause()
      audio.currentTime = 0
      audio.removeAttribute('src')
      audio.load()
    } catch {
      // ignore
    }
  }
  if (typeof window !== 'undefined' && 'speechSynthesis' in window) {
    try {
      window.speechSynthesis.cancel()
    } catch {
      // ignore
    }
  }
  playingKey.value = null
  loadingKey.value = null
}

function fallbackBrowserSpeak(seq: number, key: string, text: string, lang: string, slow: boolean): void {
  if (seq !== requestSeq) return
  if (typeof window === 'undefined' || !('speechSynthesis' in window)) {
    if (playingKey.value === key) playingKey.value = null
    return
  }
  try {
    window.speechSynthesis.cancel()
    const utter = new SpeechSynthesisUtterance(text)
    utter.lang = lang || (/[\u4e00-\u9fff]/.test(text) ? 'zh-TW' : 'en-US')
    utter.rate = slow ? 0.78 : 1.0
    utter.onstart = () => {
      if (seq === requestSeq) playingKey.value = key
    }
    utter.onend = () => {
      if (seq === requestSeq && playingKey.value === key) playingKey.value = null
    }
    utter.onerror = () => {
      if (seq === requestSeq && playingKey.value === key) playingKey.value = null
    }
    playingKey.value = key
    window.speechSynthesis.speak(utter)
  } catch {
    if (seq === requestSeq && playingKey.value === key) playingKey.value = null
  }
}

/** Resolves at the clip's end, rejects when it cannot play. After stopSpeaking neither. */
function playClip(audio: HTMLAudioElement): Promise<void> {
  currentAudio = audio
  return new Promise<void>((resolve, reject) => {
    audio.onended = () => resolve()
    audio.onerror = () => reject(new Error('audio failed'))
    audio.play().catch(reject)
  }).finally(() => {
    audio.onended = audio.onerror = null
    if (currentAudio === audio) currentAudio = null
  })
}

export async function toggleSpeak(
  key: string,
  text: string,
  lang = '',
  slow = false
): Promise<void> {
  const clean = (text || '').trim()
  if (!clean) return

  if (playingKey.value === key || loadingKey.value === key) {
    stopSpeaking()
    return
  }

  stopSpeaking()
  const seq = ++requestSeq
  loadingKey.value = key

  // The host cuts the text into parts, a short one first: that one plays as soon as it is
  // made, while the next are fetched.
  let rest = clean
  if (hasBridge()) {
    const clips: Promise<HTMLAudioElement | null>[] = []
    let parts = [clean]
    /** Part `i` ready to play; null when it has no sound. Rejects when it was not made. */
    const fetchClip = async (i: number): Promise<HTMLAudioElement | null> => {
      const res = await callApi('synthesize_speech', clean, lang, slow, i)
      if (!res?.ok) throw new Error(res?.error || 'speech failed')
      if (i === 0 && res.parts?.length) parts = res.parts
      return res.dataUrl ? new Audio(res.dataUrl) : null
    }
    const ahead = (i: number) => {
      if (i >= parts.length || i in clips) return
      clips[i] = fetchClip(i)
      clips[i].catch(() => {}) // reported when its turn comes
    }
    let heard = false
    try {
      ahead(0)
      for (let i = 0; i < parts.length; i++) {
        ahead(i)
        rest = i ? parts.slice(i).join('\n') : clean
        const audio = await clips[i]
        if (seq !== requestSeq) return // stopped or superseded meanwhile
        for (let k = 1; k <= PARTS_AHEAD; k++) ahead(i + k)
        if (!audio) continue
        loadingKey.value = null
        playingKey.value = key
        await playClip(audio)
        if (seq !== requestSeq) return
        heard = true
      }
      if (!heard) rest = clean
    } catch {
      if (seq !== requestSeq) return
      heard = false // Windows' own voice says what is left
    }
    if (heard) {
      playingKey.value = null
      return
    }
  }
  loadingKey.value = null
  fallbackBrowserSpeak(seq, key, rest, lang, slow)
}
