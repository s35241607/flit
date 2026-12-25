<script setup lang="ts">
import { Check } from 'lucide-vue-next'
import type { SkinMeta } from '../types'

// Theme preview card shared by Settings → 外觀與縮放 and the title-bar theme menu.
defineProps<{
  skin: SkinMeta
  selected?: boolean
  compact?: boolean
}>()

defineEmits<{ (e: 'pick'): void }>()
</script>

<template>
  <button
    type="button"
    class="skin-card"
    :class="{ selected, compact }"
    :title="`${skin.name}・${skin.subtitle}`"
    @click="$emit('pick')"
  >
    <div class="skin-preview" :style="{ background: skin.previewBg }">
      <div
        class="skin-preview-glow"
        :style="{
          background: `radial-gradient(circle at 25% 20%, ${skin.previewAccent}55, transparent 60%), radial-gradient(circle at 80% 20%, ${skin.previewAccent2}44, transparent 60%)`,
        }"
      />
      <div class="skin-preview-bar">
        <span class="sp-dot" :style="{ background: skin.previewAccent }" />
        <span class="sp-dot" :style="{ background: skin.previewAccent2 }" />
      </div>
      <div
        class="skin-preview-line"
        :style="{ background: skin.isLight ? 'rgba(0,0,0,0.14)' : 'rgba(255,255,255,0.18)' }"
      />
      <div class="skin-preview-line short" :style="{ background: skin.previewAccent + '90' }" />
    </div>
    <div class="skin-meta">
      <div class="skin-name-row">
        <span class="skin-name">{{ skin.name }}</span>
        <Check v-if="selected" :size="13" class="skin-check" />
      </div>
      <span class="skin-sub">{{ skin.subtitle }}</span>
    </div>
  </button>
</template>

<style scoped>
.skin-card {
  display: flex;
  flex-direction: column;
  min-width: 0;
  padding: 0;
  text-align: left;
  font: inherit;
  border-radius: 10px;
  border: 1px solid var(--border-subtle);
  background: var(--bg-elevated);
  overflow: hidden;
  cursor: pointer;
  transition: border-color var(--dur-fast) ease, transform var(--dur-fast) ease, box-shadow var(--dur-fast) ease;
}

.skin-card:hover {
  border-color: var(--border-strong);
  transform: translateY(-1px);
}

.skin-card:focus-visible {
  outline: none;
  border-color: var(--skin-accent);
  box-shadow: 0 0 0 2px var(--skin-composer-ring);
}

.skin-card.selected {
  border-color: var(--skin-accent);
  box-shadow: 0 0 0 1px var(--skin-accent);
}

.skin-preview {
  height: 50px;
  padding: 8px;
  position: relative;
  overflow: hidden;
  display: flex;
  flex-direction: column;
  justify-content: flex-end;
  gap: 4px;
  border-bottom: 1px solid var(--border-subtle);
}

.compact .skin-preview {
  height: 40px;
  padding: 7px;
}

.skin-preview-glow {
  position: absolute;
  inset: 0;
  pointer-events: none;
}

.skin-preview-bar {
  position: relative;
  display: flex;
  gap: 4px;
  margin-bottom: auto;
}

.sp-dot {
  width: 6px;
  height: 6px;
  border-radius: 50%;
}

.skin-preview-line {
  position: relative;
  height: 4px;
  width: 76%;
  border-radius: 999px;
}

.skin-preview-line.short {
  width: 44%;
}

.skin-meta {
  padding: 7px 8px;
  display: flex;
  flex-direction: column;
  gap: 1px;
  min-width: 0;
}

.compact .skin-meta {
  padding: 6px 7px;
}

.skin-name-row {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 4px;
}

.skin-name {
  font-size: 11.5px;
  font-weight: 600;
  color: var(--text-primary);
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}

.skin-check {
  color: var(--skin-accent);
  flex-shrink: 0;
}

.skin-sub {
  font-size: 10px;
  line-height: 1.35;
  color: var(--text-muted);
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}
</style>
