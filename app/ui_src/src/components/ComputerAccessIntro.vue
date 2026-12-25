<script setup lang="ts">
import { LaptopMinimal } from 'lucide-vue-next'
import OverlayModal from './OverlayModal.vue'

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
  <OverlayModal title="開啟操作電腦" :width="480" @close="emit('close')">
    <template #icon><LaptopMinimal :size="15" /></template>
    <div class="intro-body">
      <p>Claude 可以在你選的<strong>工作資料夾</strong>裡讀寫檔案、執行指令。</p>
      <ul>
        <li>改檔案、連網，或執行可能有影響的指令前，先問你。</li>
        <li>讀取資料夾裡的檔案，和無害的指令（例如等待幾秒），不會問。</li>
        <li>危險的動作直接封鎖。</li>
        <li>停止或清空對話時，它開的程式會一起關閉。</li>
      </ul>
      <p class="intro-warn">允許的指令能存取整台電腦。看不懂就拒絕。</p>
    </div>
    <template #footer>
      <footer class="intro-foot">
        <button type="button" class="act-btn" @click="emit('close')">取消</button>
        <button type="button" class="act-btn primary" @click="emit('confirm')">
          {{ props.hasFolder ? '開啟' : '選擇資料夾並開啟' }}
        </button>
      </footer>
    </template>
  </OverlayModal>
</template>

<style scoped>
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
