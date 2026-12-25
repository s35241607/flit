<script setup lang="ts">
import { Check, Copy, Wrench } from 'lucide-vue-next'
import { useCopied } from '../composables/useCopied'
import type { LocalToolResult } from '../types'

defineProps<{
  result: LocalToolResult
}>()

const emit = defineEmits<{
  (e: 'copy', text: string): void
}>()

const { copied: copiedIdx, mark: markCopied } = useCopied<number>()

function handleCopy(idx: number, val: string) {
  emit('copy', val)
  markCopied(idx)
}
</script>

<template>
  <div class="tool-card">
    <div class="tool-head">
      <div class="tool-head-left">
        <span class="icon-badge"><Wrench :size="12" /></span>
        <span class="tool-title">{{ result.title }}</span>
        <span v-if="result.subtitle" class="tool-sub">{{ result.subtitle }}</span>
      </div>
      <span class="local-pill">本地零額度</span>
    </div>

    <div class="tool-items">
      <div
        v-for="(item, idx) in result.items"
        :key="idx"
        class="tool-item"
        :class="{ block: Boolean(item.codeLang) || item.value.includes('\n') }"
      >
        <div class="item-top">
          <div class="item-label-row">
            <span v-if="item.swatch" class="color-swatch" :style="{ background: item.swatch }" />
            <span class="item-label">{{ item.label }}</span>
            <span
              v-if="item.badge"
              class="item-status-badge"
              :class="item.badgeTone || 'accent'"
            >
              {{ item.badge }}
            </span>
          </div>
          <button
            v-if="item.copyable !== false"
            type="button"
            class="act-btn"
            :class="{ copied: copiedIdx === idx }"
            @click="handleCopy(idx, item.value)"
          >
            <Check v-if="copiedIdx === idx" :size="12" />
            <Copy v-else :size="12" />
            <span class="label-w3">{{ copiedIdx === idx ? '已複製' : '複製' }}</span>
          </button>
        </div>

        <pre v-if="item.codeLang || item.value.includes('\n')" class="item-code">{{ item.value }}</pre>
        <div v-else class="item-val" :class="{ mono: item.mono }">{{ item.value }}</div>
      </div>
    </div>
  </div>
</template>

<style scoped>
.tool-card {
  width: 100%;
  padding: 10px 12px 11px;
  border-radius: 11px;
  background: var(--bg-surface);
  border: 1px solid var(--border-subtle);
  box-shadow: var(--specular);
}

.tool-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  margin-bottom: 9px;
}

.tool-head-left {
  display: flex;
  align-items: center;
  gap: 7px;
  min-width: 0;
}

.tool-title {
  font-size: 12.5px;
  font-weight: 600;
  color: var(--text-primary);
  white-space: nowrap;
}

.tool-sub {
  font-family: var(--font-mono);
  font-size: 11px;
  color: var(--text-muted);
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.local-pill {
  font-size: 10px;
  font-weight: 600;
  padding: 2px 7px;
  border-radius: 999px;
  background: var(--skin-accent-soft);
  color: var(--skin-accent);
  white-space: nowrap;
  flex-shrink: 0;
}

.tool-items {
  display: flex;
  flex-direction: column;
  gap: 6px;
}

.tool-item {
  padding: 7px 10px;
  border-radius: 8px;
  background: var(--bg-elevated);
  border: 1px solid var(--border-subtle);
}

.item-top {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  margin-bottom: 3px;
}

.item-label-row {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  min-width: 0;
}

.color-swatch {
  width: 13px;
  height: 13px;
  border-radius: 4px;
  border: 1px solid var(--border-strong);
  flex-shrink: 0;
}

.item-label {
  font-size: 11px;
  font-weight: 600;
  color: var(--text-muted);
}

.item-status-badge {
  font-size: 10px;
  font-weight: 600;
  padding: 1px 6px;
  border-radius: 999px;
  white-space: nowrap;
  flex-shrink: 0;
}

.item-status-badge.success {
  background: color-mix(in srgb, var(--success) 16%, transparent);
  color: var(--success);
}

.item-status-badge.danger {
  background: var(--danger-soft);
  color: var(--danger);
}

.item-status-badge.warning {
  background: color-mix(in srgb, var(--warning) 16%, transparent);
  color: var(--warning);
}

.item-status-badge.accent {
  background: var(--skin-accent-soft);
  color: var(--skin-accent);
}

.item-val {
  font-size: 13px;
  color: var(--text-primary);
  word-break: break-all;
  line-height: 1.5;
  user-select: text;
}

.item-val.mono {
  font-family: var(--font-mono);
  font-size: 12.5px;
}

.item-code {
  margin: 4px 0 0;
  padding: 8px 10px;
  border-radius: 7px;
  background: var(--bg-code);
  border: 1px solid var(--border-subtle);
  font-family: var(--font-mono);
  font-size: 12px;
  line-height: 1.52;
  color: var(--text-primary);
  overflow-x: auto;
  max-height: 240px;
  overflow-y: auto;
  scrollbar-gutter: stable;
  white-space: pre;
  user-select: text;
}
</style>
