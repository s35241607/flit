import { onUnmounted, ref, watch, type Ref } from 'vue'
import type { AppSettings } from '../types'
import { callApi, hasBridge } from '../utils/bridge'

export const MIN_ZOOM = 70
export const MAX_ZOOM = 150

/** Accepts a percentage (70-150) or a legacy factor (0.7-1.5); returns a clamped percentage. */
export function clampZoom(val: unknown): number {
  const num = Number(val)
  if (Number.isNaN(num)) return 100
  const pct = num >= 0.5 && num <= 2.0 ? Math.round(num * 100) : Math.round(num)
  return Math.max(MIN_ZOOM, Math.min(MAX_ZOOM, pct))
}

/**
 * UI zoom: CSS zoom on <html> plus native window resize via the host. Settings
 * previews (`previewZoom`) are reverted with `revertZoomPreview` when cancelled.
 */
export function useZoom(settings: Ref<AppSettings>, showToast: (msg: string) => void) {
  const zoomPreviewDirty = ref(false)
  let persistTimer: number | null = null

  function applyZoom(zoomPct?: number) {
    const pct = clampZoom(zoomPct ?? settings.value.uiZoom ?? 100)
    document.documentElement.style.zoom = String(pct / 100)
  }

  function setZoom(nextZoom: number, showFeedback = true) {
    const clamped = clampZoom(nextZoom)
    const changed = clamped !== settings.value.uiZoom
    settings.value.uiZoom = clamped
    applyZoom(clamped)
    if (showFeedback) {
      showToast(`介面縮放：${clamped}%`)
    }
    if (!changed && !zoomPreviewDirty.value) return
    if (hasBridge()) {
      // Immediately resize native window without disk I/O, then debounce persistence.
      void callApi('set_zoom', clamped, settings.value.scaleWindowWithZoom, false)
      if (persistTimer !== null) {
        window.clearTimeout(persistTimer)
      }
      persistTimer = window.setTimeout(() => {
        persistTimer = null
        void callApi('set_zoom', settings.value.uiZoom, settings.value.scaleWindowWithZoom, true)
      }, 220)
    }
  }

  function adjustZoom(delta: number) {
    setZoom((settings.value.uiZoom || 100) + delta)
  }

  function resetZoom() {
    setZoom(100)
  }

  function previewZoom(zoom: number, scaleWindow: boolean) {
    if (persistTimer !== null) {
      window.clearTimeout(persistTimer)
      persistTimer = null
    }
    zoomPreviewDirty.value = true
    applyZoom(zoom)
    void callApi('preview_zoom', zoom, scaleWindow)
  }

  function revertZoomPreview() {
    if (persistTimer !== null) {
      window.clearTimeout(persistTimer)
      persistTimer = null
    }
    if (!zoomPreviewDirty.value) return
    zoomPreviewDirty.value = false
    applyZoom(settings.value.uiZoom)
    void callApi('preview_zoom', settings.value.uiZoom, settings.value.scaleWindowWithZoom)
  }

  watch(
    () => settings.value.uiZoom,
    () => applyZoom(),
    { immediate: true }
  )

  onUnmounted(() => {
    if (persistTimer !== null) {
      window.clearTimeout(persistTimer)
      persistTimer = null
    }
  })

  return { zoomPreviewDirty, applyZoom, setZoom, adjustZoom, resetZoom, previewZoom, revertZoomPreview }
}
