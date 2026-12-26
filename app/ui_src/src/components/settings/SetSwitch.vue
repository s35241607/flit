<script setup lang="ts">
defineProps<{ label: string; note?: string; modelValue: boolean; muted?: boolean }>()
const emit = defineEmits<{ (e: 'update:modelValue', v: boolean): void }>()
</script>
<template>
  <div class="set-row press" :class="{ muted }" @click="emit('update:modelValue', !modelValue)">
    <div class="set-text">
      <div class="toggle-title">{{ label }}</div>
      <div v-if="note" class="toggle-desc">{{ note }}</div>
    </div>
    <slot />
    <button type="button" class="switch" :class="{ on: modelValue }" role="switch" :aria-label="label" :aria-checked="modelValue">
      <span class="switch-thumb" />
    </button>
  </div>
</template>
