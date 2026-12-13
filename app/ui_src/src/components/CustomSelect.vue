<script setup lang="ts">
import { computed, onMounted, onUnmounted, ref } from 'vue'
import { Check, ChevronDown } from 'lucide-vue-next'

export interface SelectOption {
  value: string | number
  label: string
}

const props = defineProps<{
  modelValue: string | number
  options: SelectOption[]
  placeholder?: string
}>()

const emit = defineEmits<{
  (e: 'update:modelValue', val: string | number): void
}>()

const open = ref(false)
const rootRef = ref<HTMLElement | null>(null)

const selectedLabel = computed(() => {
  const found = props.options.find((o) => o.value === props.modelValue)
  return found ? found.label : props.placeholder || String(props.modelValue)
})

function pick(val: string | number) {
  emit('update:modelValue', val)
  open.value = false
}

function handleOutsideClick(e: MouseEvent) {
  if (!open.value) return
  if (rootRef.value && !rootRef.value.contains(e.target as Node)) {
    open.value = false
  }
}

// Esc closes only this dropdown (capture phase), not the Settings modal behind it.
function handleKeydown(e: KeyboardEvent) {
  if (!open.value || e.key !== 'Escape') return
  e.preventDefault()
  e.stopImmediatePropagation()
  open.value = false
}

onMounted(() => {
  window.addEventListener('mousedown', handleOutsideClick)
  window.addEventListener('keydown', handleKeydown, true)
})

onUnmounted(() => {
  window.removeEventListener('mousedown', handleOutsideClick)
  window.removeEventListener('keydown', handleKeydown, true)
})
</script>

<template>
  <div ref="rootRef" class="cselect" :class="{ open }">
    <button
      type="button"
      class="cselect-trigger"
      aria-haspopup="listbox"
      :aria-expanded="open"
      @click="open = !open"
    >
      <span class="cselect-label">{{ selectedLabel }}</span>
      <ChevronDown :size="13" class="cselect-chev" />
    </button>

    <transition name="qc-pop">
      <div v-if="open" class="cselect-menu">
        <button
          v-for="opt in options"
          :key="String(opt.value)"
          type="button"
          class="cselect-item"
          :class="{ selected: opt.value === modelValue }"
          @click="pick(opt.value)"
        >
          <span class="cselect-item-text">{{ opt.label }}</span>
          <Check v-if="opt.value === modelValue" :size="13" class="cselect-check" />
        </button>
      </div>
    </transition>
  </div>
</template>

<style scoped>
.cselect {
  position: relative;
  width: 100%;
}

.cselect-trigger {
  width: 100%;
  height: 34px;
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  padding: 0 10px;
  border-radius: 8px;
  border: 1px solid var(--border-subtle);
  background: var(--bg-elevated);
  color: var(--text-primary);
  font-size: 12.5px;
  cursor: pointer;
  transition: border-color 0.14s ease, background 0.14s ease;
}

.cselect-trigger:hover,
.cselect.open .cselect-trigger {
  border-color: var(--skin-composer-focus);
}

.cselect-label {
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.cselect-chev {
  color: var(--text-muted);
  flex-shrink: 0;
  transition: transform 0.14s ease;
}

.cselect.open .cselect-chev {
  transform: rotate(180deg);
  color: var(--skin-accent);
}

.cselect-menu {
  position: absolute;
  top: calc(100% + 5px);
  left: 0;
  right: 0;
  max-height: 215px;
  overflow-y: auto;
  padding: 4px;
  border-radius: 10px;
  background: var(--bg-popover);
  background-image: var(--grain);
  box-shadow: var(--shadow-popover), var(--specular);
  z-index: 80;
}

@supports (corner-shape: squircle) {
  .cselect-menu {
    border-radius: 16px;
    corner-shape: squircle;
  }
}

.cselect-item {
  width: 100%;
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  padding: 6px 9px;
  border-radius: 6px;
  border: none;
  background: transparent;
  color: var(--text-secondary);
  font-size: 12.5px;
  text-align: left;
  cursor: pointer;
}

.cselect-item:hover {
  background: var(--bg-hover);
  color: var(--text-primary);
}

.cselect-item.selected {
  background: var(--bg-active);
  color: var(--text-primary);
  font-weight: 600;
}

.cselect-item-text {
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.cselect-check {
  color: var(--skin-accent);
  flex-shrink: 0;
}
</style>
