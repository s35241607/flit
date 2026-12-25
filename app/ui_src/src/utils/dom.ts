/** Full motion is on (App.vue writes the effective level to <html data-motion>). */
export function fullMotion(): boolean {
  return document.documentElement.dataset.motion === 'full'
}

/** The key goes into a text field other than `own` (the history search, a table's filter). */
export function typesInField(target: EventTarget | null, own: HTMLElement | null): boolean {
  return target !== own && !!(target as HTMLElement | null)?.matches?.('input, textarea, select, [contenteditable]')
}

/** Viewport pixels per layout pixel of `el` (the UI zoom is CSS zoom on <html>). Pass
 *  the element's rect when it is already measured. */
export function zoomOf(el: HTMLElement, rect: DOMRect = el.getBoundingClientRect()): number {
  return el.offsetWidth ? rect.width / el.offsetWidth : 1
}
