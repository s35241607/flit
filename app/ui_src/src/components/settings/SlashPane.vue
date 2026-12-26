<script setup lang="ts">
import PartTabs from './PartTabs.vue'
import ToolsPane from './ToolsPane.vue'
import ShortcutsPane from './ShortcutsPane.vue'
import { part } from './nav'
</script>
<template>
  <div class="pane-body">
    <PartTabs page="slash" :tabs="[{ id: 'builtin', label: '內建工具' }, { id: 'custom', label: '自訂指令' }, { id: 'urls', label: '快捷網址' }, { id: 'ext', label: '外掛' }]" />
    <ShortcutsPane v-if="part.slash === 'urls'" />
    <ToolsPane v-else />
  </div>
</template>
