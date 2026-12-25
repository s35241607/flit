import { ref } from 'vue'

/** How long a copy button says 已複製. */
export const COPIED_MS = 1500

/** Which copy button says 已複製 right now: `copied` holds its key, `mark` sets it. */
export function useCopied<K extends string | number>() {
  const copied = ref<K | null>(null)
  let timer = 0
  function mark(key: K) {
    copied.value = key as never
    window.clearTimeout(timer)
    timer = window.setTimeout(() => (copied.value = null), COPIED_MS)
  }
  return { copied, mark }
}

/** The same for a button that is static HTML (code blocks, reply tables): shows `html`,
 *  then puts the button's own markup back, also when it is pressed again meanwhile. */
const ownHtml = new WeakMap<HTMLElement, { html: string; timer: number }>()

export function flashCopied(btn: HTMLElement, html: string) {
  const before = ownHtml.get(btn)
  window.clearTimeout(before?.timer)
  const own = before?.html ?? btn.innerHTML
  btn.innerHTML = html
  btn.classList.add('copied')
  const timer = window.setTimeout(() => {
    btn.innerHTML = own
    btn.classList.remove('copied')
    ownHtml.delete(btn)
  }, COPIED_MS)
  ownHtml.set(btn, { html: own, timer })
}
