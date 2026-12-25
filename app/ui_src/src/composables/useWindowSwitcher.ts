import { computed, ref, watch, type ComputedRef, type Ref } from 'vue'
import { callApi } from '../utils/bridge'
import { defaultSelection, rankWindows } from '../utils/windowMatch'
import type { WindowInfo } from '../types'

/** switch: go there; paste: go there and paste the latest reply; move-here: bring the
 *  window onto Flit's monitor first */
export type SwitchMode = 'switch' | 'paste' | 'move-here'

export interface WindowSwitcherDeps {
  /** The search text after "/w " while the composer holds the switcher command; else null. */
  query: ComputedRef<string | null>
  /** The name the switcher answers to ('w' or 'win'); null when the user's commands took both. */
  command: ComputedRef<string | null>
  inputText: Ref<string>
  resizeTextarea: () => void
  focusInput: () => void
  showToast: (msg: string) => void
  /** The latest reply's main text; '' when there is none. */
  latestReplyText: () => string
}

/**
 * The window switcher: the switch hotkey or "/w" puts "/w " in the composer, and what is
 * typed after it filters the open windows. The host lists the windows once when the
 * switcher opens; nothing runs while it is closed.
 */
export function useWindowSwitcher(deps: WindowSwitcherDeps) {
  const { query, command, inputText, resizeTextarea, focusInput, showToast, latestReplyText } = deps

  const windows = ref<WindowInfo[]>([])
  const loading = ref(false)
  const busy = ref(false)
  const activeIdx = ref(0)
  // What the composer held before the hotkey replaced it with "/w "; given back on exit.
  let savedDraft: string | null = null
  // Bumped on every listing and on close, so a late answer never lands in a newer state.
  let listSeq = 0

  const active = computed(() => query.value !== null)
  const entries = computed(() => rankWindows(windows.value, query.value ?? ''))

  async function refresh() {
    const seq = ++listSeq
    loading.value = true
    const res = await callApi('list_windows')
    if (seq !== listSeq) return
    loading.value = false
    if (!res?.ok) {
      windows.value = []
      if (res?.error) showToast(res.error)
      return
    }
    windows.value = res.windows
    activeIdx.value = defaultSelection(entries.value, query.value ?? '')
    // The list carries the icons the host remembers. A second call, after the list is
    // shown, reads them from the windows: the ones still missing and any that changed.
    if (!res.windows.length) return
    const icons = await callApi('get_window_icons', res.windows.map((w) => w.hwnd))
    if (seq !== listSeq || !icons) return
    if (!windows.value.some((w) => icons[String(w.hwnd)] && icons[String(w.hwnd)] !== w.icon)) return
    windows.value = windows.value.map((w) => {
      const icon = icons[String(w.hwnd)]
      return icon && icon !== w.icon ? { ...w, icon } : w
    })
  }

  watch(active, (on) => {
    if (on) {
      void refresh()
      return
    }
    listSeq++
    windows.value = []
    loading.value = false
    const draft = savedDraft
    savedDraft = null
    // Only restore the saved draft if the user backspaced out of "/w " (leaving an empty
    // or partial slash command), never clobbering unrelated text set by another action.
    if (draft && /^\/?(?:w|win)?$/i.test(inputText.value.trim())) {
      inputText.value = draft
      resizeTextarea()
    }
  })

  watch(query, (q, old) => {
    if (q !== null && old !== null && q !== old) activeIdx.value = defaultSelection(entries.value, q)
  })

  /** The switch hotkey, through the host. `fresh`: Flit was just brought up. */
  function openFromHotkey(fresh: boolean) {
    if (active.value) {
      // Pressed again while the list is up: step down, like a second Alt+Tab.
      if (fresh) void refresh()
      else move(1)
      focusInput()
      return
    }
    const cmd = command.value
    if (!cmd) {
      showToast('「/w」和「/win」都被自訂指令佔用，無法開啟切換視窗')
      focusInput()
      return
    }
    savedDraft = inputText.value
    inputText.value = `/${cmd} `
    resizeTextarea()
    focusInput()
  }

  /** Back to the chat: the composer gets its earlier text back. */
  function exit() {
    if (!active.value) return
    const draft = savedDraft ?? ''
    savedDraft = null
    inputText.value = draft
    resizeTextarea()
  }

  function move(step: number) {
    const n = entries.value.length
    if (n) activeIdx.value = (activeIdx.value + step + n) % n
  }

  async function pick(idx: number, mode: SwitchMode) {
    const entry = entries.value[idx]
    if (!entry || busy.value) return
    activeIdx.value = idx
    let text = ''
    if (mode === 'paste') {
      text = latestReplyText()
      if (!text) {
        showToast('目前沒有可貼上的回覆')
        return
      }
    }
    busy.value = true
    const res =
      mode === 'paste'
        ? await callApi('paste_to_window', entry.win.hwnd, text)
        : await callApi('switch_window', entry.win.hwnd, mode === 'move-here' ? 'move-here' : '')
    busy.value = false
    if (!res) return // no host, or the call failed (already reported)
    if (res.ok) {
      exit() // the host has hidden Flit
      return
    }
    if (res.error) showToast(res.error)
    if (res.gone) void refresh()
  }

  /** Composer keys while the switcher is open; true when the key was used. */
  function handleKeydown(e: KeyboardEvent): boolean {
    if (!active.value || e.isComposing) return false
    if (e.key === 'ArrowDown' || (e.key === 'Tab' && !e.shiftKey)) {
      e.preventDefault()
      move(1)
      return true
    }
    if (e.key === 'ArrowUp' || (e.key === 'Tab' && e.shiftKey)) {
      e.preventDefault()
      move(-1)
      return true
    }
    if (e.key === 'Enter') {
      e.preventDefault()
      void pick(activeIdx.value, e.ctrlKey ? 'paste' : e.shiftKey ? 'move-here' : 'switch')
      return true
    }
    // Top-row digits only: Alt + numpad digits type characters (Alt codes) on Windows.
    const digit = /^Digit([1-9])$/.exec(e.code)
    if (digit && e.altKey && !e.ctrlKey && !e.metaKey && !e.shiftKey) {
      e.preventDefault()
      void pick(Number(digit[1]) - 1, 'switch')
      return true
    }
    return false
  }

  function hover(idx: number) {
    if (idx >= 0 && idx < entries.value.length) activeIdx.value = idx
  }

  return {
    active,
    entries,
    activeIdx,
    loading,
    busy,
    openFromHotkey,
    exit,
    pick,
    hover,
    handleKeydown,
  }
}
