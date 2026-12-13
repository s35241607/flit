/**
 * Whether WebView2's graphics cap full motion at reduced (DESIGN.md "Motion"):
 * - 'software': it draws without the GPU (no hardware driver, a GPU on Chromium's
 *   blocklist, a remote desktop or a VM), probed once when the page is idle;
 * - 'slow': frames fell behind while a reply streamed at full motion
 *   (utils/framePacing.ts), for the rest of the session.
 * Full motion's blurs, masks and conic borders then cost more than they give.
 */
import { ref } from 'vue'

export type GraphicsCap = '' | 'software' | 'slow'

/** Why full motion runs as reduced; '' when nothing caps it. */
export const graphicsCap = ref<GraphicsCap>('')

/** Renderer names of the software rasterizers Chromium falls back to. */
const SOFTWARE_RENDERER = /swiftshader|basic render driver|llvmpipe|softpipe|\bwarp\b/i

/** True for a software renderer's name, and when there is no accelerated context at
 *  all (`null`): WebGL refused one that would be slow, or is off altogether. */
export function isSoftwareRenderer(renderer: string | null): boolean {
  return renderer === null || SOFTWARE_RENDERER.test(renderer)
}

let probed: boolean | null = null

/** The renderer's name from a throwaway WebGL context, or null without an accelerated
 *  one. `failIfMajorPerformanceCaveat` makes Chromium refuse a context it would draw in
 *  software. The context is released at once. */
function probeRenderer(): string | null {
  const canvas = document.createElement('canvas')
  canvas.width = canvas.height = 1
  const gl = canvas.getContext('webgl', { failIfMajorPerformanceCaveat: true })
  if (!gl) return null
  try {
    const info = gl.getExtension('WEBGL_debug_renderer_info')
    const name = info ? gl.getParameter(info.UNMASKED_RENDERER_WEBGL) : gl.getParameter(gl.RENDERER)
    return typeof name === 'string' ? name : ''
  } finally {
    gl.getExtension('WEBGL_lose_context')?.loseContext()
  }
}

/** Probes once (a WebGL context costs some milliseconds: call it when idle); later
 *  calls return the first answer. Sets `graphicsCap` to 'software' when it is. */
export function detectSoftwareRendering(): boolean {
  if (probed === null) {
    try {
      probed = isSoftwareRenderer(probeRenderer())
    } catch {
      probed = false // unknown: keep the user's choice
    }
    if (probed) graphicsCap.value = 'software'
  }
  return probed
}

/** Frames fell behind at full motion: reduced for the rest of the session. */
export function markSlowFrames(): void {
  if (!graphicsCap.value) graphicsCap.value = 'slow'
}
