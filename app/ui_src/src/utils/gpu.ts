/**
 * Whether WebView2 is drawing without the GPU (DESIGN.md "Motion"): no hardware
 * driver, a GPU on Chromium's blocklist, a remote desktop or a VM. Full motion then
 * runs as reduced, since its blurs, masks and conic borders are painted on the CPU.
 */

/** Renderer names of the software rasterizers Chromium falls back to. */
const SOFTWARE_RENDERER = /swiftshader|basic render driver|llvmpipe|softpipe|\bwarp\b/i

/** True for a software renderer's name, and when there is no accelerated context at
 *  all (`null`): WebGL refused one that would be slow, or is off altogether. */
export function isSoftwareRenderer(renderer: string | null): boolean {
  return renderer === null || SOFTWARE_RENDERER.test(renderer)
}

let cached: boolean | null = null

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
 *  calls return the first answer. */
export function detectSoftwareRendering(): boolean {
  if (cached === null) {
    try {
      cached = isSoftwareRenderer(probeRenderer())
    } catch {
      cached = false // unknown: keep the user's choice
    }
  }
  return cached
}

/** The answer of an earlier probe; false before one ran. */
export function softwareRenderingDetected(): boolean {
  return cached === true
}
