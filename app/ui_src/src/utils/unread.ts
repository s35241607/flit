/**
 * The rail's unread dot (DESIGN.md "Rail"): a preset whose reply ended while the user
 * was not looking at it (another preset in front, or the window without focus) keeps a
 * still dot until its chat is in view in a focused window. Lists of preset ids, so a
 * ref holding one changes only when it is replaced.
 */

/** A turn of `presetId` ended (done or failed). */
export function unreadAfterTurn(unread: readonly string[], presetId: string, activeId: string, focused: boolean): string[] {
  const seen = focused && presetId === activeId
  if (!presetId || seen || unread.includes(presetId)) return [...unread]
  return [...unread, presetId]
}

/** The active preset or the window's focus changed: the chat in view is read. */
export function unreadAfterView(unread: readonly string[], activeId: string, focused: boolean): string[] {
  return focused ? unread.filter((id) => id !== activeId) : [...unread]
}
