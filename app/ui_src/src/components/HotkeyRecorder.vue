<script setup lang="ts">
import { computed, onUnmounted, ref } from 'vue'
import { Keyboard, X } from 'lucide-vue-next'

const props = defineProps<{
  modelValue: string
  allowEmpty?: boolean
  placeholder?: string
}>()

const emit = defineEmits<{
  (e: 'update:modelValue', val: string): void
}>()

const rootRef = ref<HTMLElement | null>(null)
const recording = ref(false)
const tipText = ref('')

const parts = computed(() =>
  (props.modelValue || '')
    .split('+')
    .map((s) => s.trim())
    .filter(Boolean)
)

function normalizeKey(e: KeyboardEvent): string | null {
  const code = e.code || ''
  if (code === 'Space') return 'Space'
  if (code.startsWith('Key') && code.length === 4) return code.slice(3).toUpperCase()
  if (code.startsWith('Digit') && code.length === 6) return code.slice(5)
  if (/^F([1-9]|1[0-2])$/.test(code)) return code
  const map: Record<string, string> = {
    Backquote: '`',
    Minus: '-',
    Equal: '=',
    BracketLeft: '[',
    BracketRight: ']',
    Backslash: '\\',
    Semicolon: ';',
    Quote: "'",
    Comma: ',',
    Period: '.',
    Slash: '/',
    Tab: 'Tab',
    Backspace: 'Backspace',
    Insert: 'Insert',
    Delete: 'Delete',
    Home: 'Home',
    End: 'End',
    PageUp: 'PageUp',
    PageDown: 'PageDown',
    ArrowUp: 'Up',
    ArrowDown: 'Down',
    ArrowLeft: 'Left',
    ArrowRight: 'Right',
  }
  return map[code] || null
}

function stopRecording() {
  recording.value = false
  tipText.value = ''
  window.removeEventListener('keydown', onKeydown, true)
  window.removeEventListener('mousedown', onOutsideMouse, true)
}

function onOutsideMouse(e: MouseEvent) {
  const target = e.target as Node | null
  if (target && rootRef.value?.contains(target)) return
  stopRecording()
}

function onKeydown(e: KeyboardEvent) {
  e.preventDefault()
  e.stopImmediatePropagation()
  e.stopPropagation()

  if (e.key === 'Escape') {
    stopRecording()
    return
  }

  // Ignore bare modifier presses until a main key is pressed
  if (['Control', 'Alt', 'Shift', 'Meta'].includes(e.key)) {
    return
  }

  const mods: string[] = []
  if (e.ctrlKey) mods.push('Ctrl')
  if (e.altKey) mods.push('Alt')
  if (e.shiftKey) mods.push('Shift')

  if (mods.length === 0) {
    tipText.value = '請搭配 Ctrl / Alt / Shift 組合鍵'
    return
  }

  const mainKey = normalizeKey(e)
  if (!mainKey) {
    tipText.value = '不支援此按鍵，請換一組'
    return
  }

  emit('update:modelValue', [...mods, mainKey].join('+'))
  stopRecording()
}

function startRecording() {
  if (recording.value) {
    stopRecording()
    return
  }
  recording.value = true
  tipText.value = '請直接按下組合鍵（Esc 取消）'
  window.addEventListener('keydown', onKeydown, true)
  window.addEventListener('mousedown', onOutsideMouse, true)
}

function clearHotkey() {
  stopRecording()
  emit('update:modelValue', '')
}

onUnmounted(() => {
  stopRecording()
})
</script>

<template>
  <div ref="rootRef" class="hk-wrap">
    <div
      class="hk-recorder"
      :class="{ recording }"
      role="button"
      tabindex="0"
      @click="startRecording"
      @keydown.enter.self.prevent="startRecording"
      @keydown.space.self.prevent="startRecording"
    >
      <div class="hk-content">
        <template v-if="recording">
          <span class="rec-dot" />
          <span class="rec-text">{{ tipText }}</span>
        </template>
        <template v-else-if="parts.length">
          <span v-for="p in parts" :key="p" class="kbd hk-cap">{{ p }}</span>
        </template>
        <template v-else>
          <span class="hk-empty">{{ placeholder || '已停用（點擊錄製熱鍵）' }}</span>
        </template>
      </div>

      <div class="hk-right">
        <button
          v-if="allowEmpty && modelValue && !recording"
          type="button"
          class="hk-clear"
          title="停用"
          @click.stop="clearHotkey"
        >
          <X :size="12" />
        </button>
        <Keyboard v-else :size="13" class="hk-icon" />
      </div>
    </div>
  </div>
</template>

<style scoped>
.hk-wrap {
  width: 100%;
}

.hk-recorder {
  width: 100%;
  height: 34px;
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  padding: 0 9px;
  border-radius: 8px;
  border: 1px solid var(--border-subtle);
  background: var(--bg-elevated);
  cursor: pointer;
  transition: all var(--dur-fast) ease;
  user-select: none;
}

.hk-recorder:hover {
  border-color: var(--border-strong);
}

.hk-recorder.recording {
  border-color: var(--skin-accent);
  box-shadow: 0 0 0 3px var(--skin-accent-soft);
  background: var(--bg-surface);
}

.hk-content {
  display: flex;
  align-items: center;
  gap: 4px;
  min-width: 0;
  overflow: hidden;
}

.hk-cap {
  height: 21px;
  padding: 0 6px;
  font-size: 11px;
}

.rec-dot {
  width: 7px;
  height: 7px;
  border-radius: 50%;
  background: var(--skin-accent);
  animation: pulseRec 0.9s infinite;
  flex-shrink: 0;
}

@keyframes pulseRec {
  0%, 100% { opacity: 0.35; }
  50% { opacity: 1; }
}

.rec-text {
  font-size: 11.5px;
  color: var(--skin-accent);
  font-weight: 500;
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}

.hk-empty {
  font-size: 12px;
  color: var(--text-muted);
}

.hk-right {
  display: inline-flex;
  align-items: center;
  flex-shrink: 0;
}

.hk-icon {
  color: var(--text-muted);
}

.hk-clear {
  width: 20px;
  height: 20px;
  border-radius: 5px;
  border: none;
  background: transparent;
  color: var(--text-muted);
  display: inline-flex;
  align-items: center;
  justify-content: center;
  cursor: pointer;
}

.hk-clear:hover {
  background: var(--bg-hover);
  color: var(--danger);
}
</style>
