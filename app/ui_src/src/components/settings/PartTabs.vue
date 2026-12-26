<script setup lang="ts">
import { part } from './nav'
defineProps<{ page: string; tabs: { id: string; label: string }[] }>()
</script>
<template>
  <div class="subtab-pills part-tabs" role="tablist">
    <button v-for="t in tabs" :key="t.id" type="button" class="subtab-btn" role="tab" :aria-selected="part[page] === t.id" :class="{ active: part[page] === t.id }" @click="part[page] = t.id">{{ t.label }}</button>
  </div>
</template>
