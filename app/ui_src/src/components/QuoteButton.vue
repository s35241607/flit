<script setup lang="ts">
import { nextTick, onMounted, onUnmounted, ref } from 'vue'
import { Quote } from 'lucide-vue-next'
import { zoomOf } from '../utils/dom'
import { selectedReplyText } from '../utils/quote'

/** 引用追問: appears at the end of text selected in a reply and hands it to the composer. */
const props = defineProps<{ root: HTMLElement | null }>()
const emit = defineEmits<{ (e: 'quote', text: string): void }>()

const EDGE = 8
const text = ref('')
const pos = ref({ left: 0, top: 0 })
const buttonRef = ref<HTMLButtonElement | null>(null)

function hide() {
  text.value = ''
}

async function update() {
  const root = props.root
  const found = root && selectedReplyText(root)
  if (!root || !found) return hide()
  text.value = found.text
  await nextTick()
  const btn = buttonRef.value
  if (!btn) return
  const view = root.getBoundingClientRect()
  const zoom = zoomOf(root, view)
  const width = btn.offsetWidth * zoom
  const height = btn.offsetHeight * zoom
  const below = found.rect.bottom + 6
  const top = below + height > view.bottom - EDGE ? found.rect.top - height - 6 : below
  const left = Math.min(found.rect.right - width / 2, view.right - width - EDGE)
  pos.value = {
    left: Math.round(Math.max(view.left + EDGE, left) / zoom),
    top: Math.round(Math.max(view.top + EDGE, top) / zoom),
  }
}

// The selection is final once the button or key is up; until then the pill would chase it.
function onPointerUp(e: PointerEvent) {
  if (e.button === 0 && !buttonRef.value?.contains(e.target as Node)) window.setTimeout(update)
}
function onKeyUp(e: KeyboardEvent) {
  if (e.key === 'Shift' || (e.shiftKey && e.key.startsWith('Arrow'))) void update()
}
function onSelectionChange() {
  if (text.value && window.getSelection()?.isCollapsed) hide()
}

function quote() {
  const picked = text.value
  hide()
  window.getSelection()?.removeAllRanges()
  if (picked) emit('quote', picked)
}

onMounted(() => {
  document.addEventListener('pointerup', onPointerUp)
  document.addEventListener('keyup', onKeyUp)
  document.addEventListener('selectionchange', onSelectionChange)
  // Capture: the chat canvas and the scrolling blocks inside a reply.
  document.addEventListener('scroll', hide, true)
  window.addEventListener('resize', hide)
})
onUnmounted(() => {
  document.removeEventListener('pointerup', onPointerUp)
  document.removeEventListener('keyup', onKeyUp)
  document.removeEventListener('selectionchange', onSelectionChange)
  document.removeEventListener('scroll', hide, true)
  window.removeEventListener('resize', hide)
})
</script>

<template>
  <Teleport to="body">
    <Transition name="qc-pop">
      <button
        v-if="text"
        ref="buttonRef"
        type="button"
        class="quote-pill"
        :style="{ left: `${pos.left}px`, top: `${pos.top}px` }"
        title="針對選取的這段追問&#10;引用 (Ctrl + Shift + Q)"
        @pointerdown.prevent
        @click="quote"
      >
        <Quote :size="12" />
        <span>引用追問</span>
      </button>
    </Transition>
  </Teleport>
</template>

<style scoped>
.quote-pill {
  position: fixed;
  z-index: 40;
  display: inline-flex;
  align-items: center;
  gap: 5px;
  height: 28px;
  padding: 0 10px;
  border-radius: 8px;
  border: 1px solid var(--border-strong);
  background: var(--bg-surface);
  box-shadow: var(--shadow-popover), var(--specular);
  color: var(--text-primary);
  font-size: 12px;
  font-weight: 500;
  white-space: nowrap;
  cursor: pointer;
}

.quote-pill svg {
  color: var(--skin-accent);
  flex-shrink: 0;
}

.quote-pill:hover {
  background: var(--bg-hover);
}
</style>
