import { ref } from 'vue'
import { callApi, hasBridge } from './bridge'

export const playingKey = ref<string | null>(null)
export const loadingKey = ref<string | null>(null)

let currentAudio: HTMLAudioElement | null = null
let requestSeq = 0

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

  if (hasBridge()) {
    try {
      const res = await callApi('synthesize_speech', clean, lang, slow)
      if (seq !== requestSeq) return // cancelled or superseded while loading
      loadingKey.value = null

      if (res?.ok && res.dataUrl) {
        const audio = new Audio(res.dataUrl)
        currentAudio = audio
        playingKey.value = key
        audio.onended = () => {
          if (seq === requestSeq && playingKey.value === key) playingKey.value = null
          if (currentAudio === audio) currentAudio = null
        }
        audio.onerror = () => {
          if (currentAudio === audio) currentAudio = null
          if (seq !== requestSeq) return
          if (playingKey.value === key) playingKey.value = null
          fallbackBrowserSpeak(seq, key, clean, lang, slow)
        }
        try {
          await audio.play()
          return
        } catch {
          audio.onended = null
          audio.onerror = null
          if (currentAudio === audio) currentAudio = null
          if (seq !== requestSeq) return
          if (playingKey.value === key) playingKey.value = null
        }
      }
    } catch {
      if (seq !== requestSeq) return
      loadingKey.value = null
    }
  } else {
    loadingKey.value = null
  }

  fallbackBrowserSpeak(seq, key, clean, lang, slow)
}
