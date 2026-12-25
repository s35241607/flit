<script setup lang="ts">
import { useId } from 'vue'

/**
 * Flit's mark, the small-size drawing (assets/brand/flit-mark-small.svg): the window's
 * layout (rail, title bar, lit content) as an F. Gradient ids are unique per
 * instance so several marks on one page never share a definition.
 */
withDefaults(defineProps<{ size?: number }>(), { size: 18 })

const uid = `flit-mark-${useId()}`
</script>

<template>
  <svg
    class="flit-mark"
    :width="size"
    :height="size"
    viewBox="0 0 32 32"
    aria-hidden="true"
    focusable="false"
  >
    <defs>
      <linearGradient :id="`${uid}-tile`" x1="0" y1="0" x2="1" y2="1">
        <stop offset="0" stop-color="#3a4bb0" />
        <stop offset="0.6" stop-color="#2a2370" />
        <stop offset="1" stop-color="#5a1f62" />
      </linearGradient>
      <linearGradient :id="`${uid}-accent`" x1="0" y1="0" x2="1" y2="1">
        <stop offset="0" stop-color="#86a9ff" />
        <stop offset="0.5" stop-color="#b98cff" />
        <stop offset="1" stop-color="#f683c6" />
      </linearGradient>
    </defs>
    <rect x="1" y="1" width="30" height="30" rx="8" :fill="`url(#${uid}-tile)`" />
    <rect x="6" y="6" width="6" height="20" rx="1.75" fill="#ffffff" />
    <rect x="14" y="6" width="12" height="6" rx="1.75" fill="#ffffff" />
    <rect x="14" y="14" width="8" height="6" rx="1.75" :fill="`url(#${uid}-accent)`" />
  </svg>
</template>

<style scoped>
.flit-mark {
  display: block;
  flex-shrink: 0;
}
</style>
