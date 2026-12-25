<script setup lang="ts">
import { X } from 'lucide-vue-next'

/** A small dialog over the window (shortcuts, the 操作電腦 explanation): the shared
 *  scrim, card, title and close button (main.css "Modals"). App.vue handles Esc. */
defineProps<{ title: string; label?: string; width: number }>()
const emit = defineEmits<{ (e: 'close'): void }>()
</script>

<template>
  <div class="qc-scrim overlay-scrim" @click="emit('close')">
    <div
      class="qc-modal overlay-card qc-modal-in"
      role="dialog"
      aria-modal="true"
      :aria-label="label || title"
      :style="{ width: `min(${width}px, 100%)` }"
      @click.stop
    >
      <header class="overlay-head">
        <slot name="icon" />
        <span class="qc-modal-title overlay-title">{{ title }}</span>
        <button type="button" class="qc-close" title="關閉 (Esc)" aria-label="關閉" @click="emit('close')">
          <X :size="14" />
        </button>
      </header>
      <slot />
      <slot name="footer" />
    </div>
  </div>
</template>

<style scoped>
.overlay-scrim {
  z-index: 3000;
}

.overlay-card {
  display: flex;
  flex-direction: column;
}

.overlay-head {
  display: flex;
  align-items: center;
  gap: 8px;
  padding: 12px 14px;
  border-bottom: 1px solid var(--border-subtle);
  color: var(--skin-accent);
  flex-shrink: 0;
}

.overlay-head :deep(svg) {
  flex-shrink: 0;
}

.overlay-title {
  flex: 1;
  white-space: nowrap;
}
</style>
