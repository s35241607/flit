import { reactive, watch, type Ref } from 'vue'

/** Where the gliding row highlight sits, in the list's own layout pixels. */
export interface GlideBox {
  x: number
  y: number
  w: number
  h: number
  on: boolean
}

/**
 * One background that glides between the rows of a list (main.css `.qc-glide`,
 * DESIGN.md "Motion"). The rows are laid out in `container`, which is positioned, so
 * their offsetLeft / offsetTop are measured from it in the list's own zoomed CSS
 * pixels and the box lines up at every UI zoom. Render it as
 * `<span class="qc-glide" :class="{ off: !glide.on }" :style="glideStyle(glide)" />`
 * inside the container.
 */
export function useGlide(container: Ref<HTMLElement | null>) {
  const glide = reactive<GlideBox>({ x: 0, y: 0, w: 0, h: 0, on: false })
  let row: HTMLElement | null = null

  /** Moves the highlight under `el`, or fades it out for null. */
  function place(el: HTMLElement | null | undefined) {
    row = el ?? null
    if (!row?.isConnected) {
      glide.on = false
      return
    }
    glide.x = row.offsetLeft
    glide.y = row.offsetTop
    glide.w = row.offsetWidth
    glide.h = row.offsetHeight
    glide.on = true
  }

  watch(
    container,
    (el, _old, onCleanup) => {
      // A closed list starts hidden next time, so it appears in place rather than
      // gliding over from where it was last.
      if (!el) {
        row = null
        glide.on = false
        return
      }
      // A zoom or window resize while the list is open moves the rows: follow them.
      if (typeof ResizeObserver === 'undefined') return
      const observer = new ResizeObserver(() => {
        if (row?.isConnected) place(row)
      })
      observer.observe(el)
      onCleanup(() => observer.disconnect())
    },
    { immediate: true, flush: 'post' }
  )

  return { glide, place }
}

export function glideStyle(g: GlideBox): Record<string, string> {
  return {
    width: `${g.w}px`,
    height: `${g.h}px`,
    transform: `translate(${g.x}px, ${g.y}px)`,
  }
}
