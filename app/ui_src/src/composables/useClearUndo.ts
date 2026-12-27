import { computed, ref, shallowRef, type Ref } from 'vue'
import type { ChatMessage, ImageAttachment } from '../types'

/** How long 復原 is offered after 清空. The host keeps its part a little longer
 *  (agy_bridge.py CLEARED_KEEP_S). Both are in memory only, never on disk. */
export const UNDO_CLEAR_MS = 10_000

/** Everything 清空 took off the screen. */
export interface ClearedChat {
  presetId: string
  presetName: string
  messages: ChatMessage[]
  draft: string
  files: ImageAttachment[]
  quote: string
  /** The saved conversation it belongs to, so new turns join it again. */
  conversationId?: string
}

export interface ClearOffer extends ClearedChat {
  /** Names the clear to the host, which keeps what the engines knew under it. */
  id: string
  /** Settles once the host has cleared: only then can it put anything back. */
  cleared: Promise<unknown>
}

/** Two pieces of text for one box: neither is lost, the older one comes first. */
export function joinDrafts(older: string, newer: string): string {
  if (!older.trim()) return newer
  return newer.trim() ? `${older}\n\n${newer}` : older
}

/** `again`: cleared once more while the last clear could still be undone, in a chat with
 *  no new messages (Ctrl + L pressed twice). One undo then brings back both. */
export function mergeCleared(earlier: ClearedChat, again: ClearedChat): ClearedChat {
  return {
    ...earlier,
    draft: joinDrafts(earlier.draft, again.draft),
    files: [...earlier.files, ...again.files],
    quote: again.quote || earlier.quote,
  }
}

/** 復原 after 清空: the last cleared chat, for UNDO_CLEAR_MS or until its preset goes on. */
export function useClearUndo(activePresetId: Ref<string>) {
  const offer = shallowRef<ClearOffer | null>(null)
  const visible = computed(() => offer.value?.presetId === activePresetId.value)
  const undoing = ref(false)
  let timer = 0

  function drop(presetId?: string) {
    if (presetId !== undefined && offer.value?.presetId !== presetId) return
    window.clearTimeout(timer)
    offer.value = null
  }

  /** Offers to undo a clear that `clearHost` carries out under the id it is given.
   *  Nothing on screen and nothing to go back to: cleared without an offer (false). */
  async function clear(chat: ClearedChat, clearHost: (undoId: string) => Promise<unknown>): Promise<boolean> {
    const last = offer.value
    const again = !!last && last.presetId === chat.presetId && !chat.messages.length
    if (!again && !chat.messages.length && !chat.draft.trim() && !chat.files.length && !chat.quote) {
      await clearHost('')
      return false
    }
    const id = again ? last.id : `${Date.now().toString(36)}-${Math.random().toString(36).slice(2, 8)}`
    const cleared = Promise.all([again ? last.cleared : null, clearHost(id)])
    drop()
    offer.value = { ...(again ? mergeCleared(last, chat) : chat), id, cleared }
    timer = window.setTimeout(() => drop(), UNDO_CLEAR_MS)
    await cleared
    return true
  }

  /** Takes the offer (it can be used once) after the host has put its part back through
   *  `undoHost`. `known`: the engines know the conversation again. */
  async function take(
    undoHost: (presetId: string, undoId: string) => Promise<boolean>
  ): Promise<{ chat: ClearedChat; known: boolean } | null> {
    const chat = visible.value ? offer.value : null
    if (!chat || undoing.value) return null
    drop()
    undoing.value = true
    try {
      await chat.cleared
      return { chat, known: await undoHost(chat.presetId, chat.id) }
    } finally {
      undoing.value = false
    }
  }

  /** A saved conversation was deleted (all of them without `conv`): an undo brings the
   *  chat back, but its next turn must not write the deleted one again. */
  function forgetConversation(conv?: string) {
    const o = offer.value
    if (o?.conversationId && (conv === undefined || o.conversationId === conv)) {
      offer.value = { ...o, conversationId: undefined }
    }
  }

  return { offer, visible, undoing, clear, take, drop, forgetConversation }
}
