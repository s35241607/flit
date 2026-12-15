<script setup lang="ts">
import { LaptopMinimal, X } from 'lucide-vue-next'

/** Shown once, the first time 操作電腦 is turned on from the composer. */
const props = defineProps<{
  /** The preset already has a work folder: confirming turns it on without the dialog. */
  hasFolder: boolean
}>()

const emit = defineEmits<{
  (e: 'confirm'): void
  (e: 'close'): void
}>()
</script>

<template>
  <div class="intro-backdrop" @click="emit('close')">
    <div class="intro-card qc-modal-in" role="dialog" aria-modal="true" aria-label="開啟操作電腦" @click.stop>
      <header class="intro-head">
        <LaptopMinimal :size="15" />
        <span class="intro-title">開啟操作電腦</span>
        <button type="button" class="intro-close" title="關閉 (Esc)" aria-label="關閉" @click="emit('close')">
          <X :size="14" />
        </button>
      </header>
      <div class="intro-body">
        <p>Claude 可以在你選的<strong>工作資料夾</strong>裡讀寫檔案、執行指令。</p>
        <ul>
          <li>讀取不會問；改檔案、執行指令、連網前先問你。</li>
          <li>危險的動作直接封鎖。</li>
          <li>停止或清空對話時，它開的程式會一起關閉。</li>
        </ul>
        <p class="intro-warn">允許的指令能存取整台電腦。看不懂就拒絕。</p>
      </div>
      <footer class="intro-foot">
        <button type="button" class="act-btn" @click="emit('close')">取消</button>
        <button type="button" class="act-btn primary" @click="emit('confirm')">
          {{ props.hasFolder ? '開啟' : '選擇資料夾並開啟' }}
        </button>
      </footer>
    </div>
  </div>
</template>

<style scoped>
.intro-backdrop {
  position: fixed;
  inset: 0;
  z-index: 3000;
  display: flex;
  align-items: center;
  justify-content: center;
  padding: 14px;
  background: rgba(0, 0, 0, 0.45);
}

.intro-card {
  width: min(480px, 100%);
  max-height: 100%;
  display: flex;
  flex-direction: column;
  border-radius: 14px;
  background: var(--bg-popover);
  background-image: var(--grain);
  border: 1px solid var(--border-subtle);
  box-shadow: var(--shadow-modal), var(--specular);
  overflow: hidden;
}

.intro-head {
  display: flex;
  align-items: center;
  gap: 8px;
  padding: 12px 14px;
  border-bottom: 1px solid var(--border-subtle);
  color: var(--skin-accent);
  flex-shrink: 0;
}

.intro-head svg {
  flex-shrink: 0;
}

.intro-title {
  flex: 1;
  font-size: 14px;
  font-weight: 600;
  color: var(--text-primary);
  white-space: nowrap;
}

.intro-close {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 26px;
  height: 26px;
  border: none;
  border-radius: 7px;
  background: transparent;
  color: var(--text-muted);
  cursor: pointer;
  flex-shrink: 0;
}

.intro-close:hover {
  background: var(--bg-hover);
  color: var(--text-primary);
}

.intro-body {
  overflow-y: auto;
  padding: 12px 16px 4px;
  font-size: 13px;
  line-height: 1.6;
  color: var(--text-secondary);
}

.intro-body p {
  margin: 0 0 10px;
}

.intro-body ul {
  margin: 0 0 10px;
  padding-left: 18px;
  display: grid;
  gap: 5px;
}

.intro-body strong {
  color: var(--text-primary);
  font-weight: 600;
}

.intro-warn {
  padding: 8px 10px;
  border-radius: 8px;
  color: var(--text-primary);
  background: color-mix(in srgb, var(--warning) 12%, transparent);
  border: 1px solid color-mix(in srgb, var(--warning) 40%, transparent);
}

.intro-foot {
  display: flex;
  justify-content: flex-end;
  gap: 8px;
  padding: 10px 14px 12px;
  flex-shrink: 0;
}
</style>
