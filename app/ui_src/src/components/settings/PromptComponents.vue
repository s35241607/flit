<script setup lang="ts">
import { computed, ref } from 'vue'
import { Check, ChevronRight, Code2, Languages, Link2, Plus, Table2 } from 'lucide-vue-next'
import {
  OUTPUT_COMPONENTS,
  snippetState,
  toggleSnippet,
  type OutputComponent,
  type OutputComponentId,
} from '../../utils/outputComponents'

/** Under a preset's System Prompt: chips that add or remove the line asking for a reply
 *  component, and what each component needs in a reply (DESIGN.md "Reply Components"). */
const prompt = defineModel<string>({ required: true })

const ICONS: Record<OutputComponentId, typeof Table2> = {
  table: Table2,
  code: Code2,
  card: Languages,
  link: Link2,
}

// Open for the time Settings is; most people read it once.
const helpOpen = ref(false)

const chipItems = computed(() => {
  const text = prompt.value || ''
  return OUTPUT_COMPONENTS.map((c) => {
    const state = snippetState(text, c)
    const title =
      state === 'on'
        ? `從 Prompt 拿掉「${c.name}」這一行`
        : state === 'covered'
          ? `Prompt 裡已經有${c.name}的寫法；再加一行標準寫法`
          : `在 Prompt 最後加一行，請模型用${c.name}回覆`
    return { c, state, title }
  })
})

function toggle(c: OutputComponent) {
  prompt.value = toggleSnippet(prompt.value || '', c.snippet)
}
</script>

<template>
  <div class="prompt-components">
    <div class="pc-row">
      <span class="pc-label">回覆元件</span>
      <button
        v-for="item in chipItems"
        :key="item.c.id"
        type="button"
        class="pc-chip"
        :class="item.state"
        :aria-pressed="item.state === 'on'"
        :title="item.title"
        @click="toggle(item.c)"
      >
        <Check v-if="item.state !== 'off'" :size="11" :stroke-width="2.5" />
        <Plus v-else :size="11" :stroke-width="2.5" />
        <component :is="ICONS[item.c.id]" :size="12" />
        <span>{{ item.c.name }}</span>
      </button>
      <button
        type="button"
        class="pc-help-toggle"
        :aria-expanded="helpOpen"
        @click="helpOpen = !helpOpen"
      >
        <ChevronRight :size="12" class="pc-chevron" :class="{ open: helpOpen }" />
        <span>哪些回覆會變成元件？</span>
      </button>
    </div>

    <div v-if="helpOpen" class="pc-help">
      <div v-for="c in OUTPUT_COMPONENTS" :key="c.id" class="pc-item">
        <div class="pc-item-head">
          <component :is="ICONS[c.id]" :size="13" />
          <span>{{ c.name }}</span>
        </div>
        <div class="pc-item-body">
          <div class="pc-caption">回覆裡寫成</div>
          <pre class="pc-syntax">{{ c.syntax }}</pre>
          <div class="pc-caption">會變成</div>
          <div class="pc-result">{{ c.result }}</div>
        </div>
      </div>
      <p class="pc-note">
        標記要完整（例如有 [/MAIN] 結尾）才會轉換；回覆還在產生時先顯示文字，完成後才變成元件。網路搜尋的步驟和操作電腦的審核卡由上面的開關產生，不用寫進
        Prompt。
      </p>
    </div>
  </div>
</template>

<style scoped>
.prompt-components {
  display: flex;
  flex-direction: column;
  gap: 8px;
}

.pc-row {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 6px;
}

.pc-label {
  margin-right: 2px;
  font-size: 11px;
  font-weight: 600;
  color: var(--text-muted);
  white-space: nowrap;
  flex-shrink: 0;
}

.pc-chip {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  height: 24px;
  padding: 0 9px 0 7px;
  border-radius: 999px;
  border: 1px solid var(--border-subtle);
  background: var(--bg-elevated);
  color: var(--text-secondary);
  font: inherit;
  font-size: 11.5px;
  white-space: nowrap;
  flex-shrink: 0;
  cursor: pointer;
  transition:
    background var(--dur-fast) ease-out,
    border-color var(--dur-fast) ease-out,
    color var(--dur-fast) ease-out;
}

.pc-chip:hover {
  border-color: var(--skin-accent);
  color: var(--text-primary);
}

.pc-chip.on {
  border-color: color-mix(in oklab, var(--skin-accent) 55%, transparent);
  background: var(--skin-accent-soft);
  color: var(--skin-accent);
}

.pc-chip.covered {
  border-style: dashed;
  color: var(--skin-accent);
}

.pc-help-toggle {
  display: inline-flex;
  align-items: center;
  gap: 3px;
  margin-left: auto;
  padding: 2px 4px;
  border: 0;
  background: transparent;
  color: var(--text-muted);
  font: inherit;
  font-size: 11.5px;
  white-space: nowrap;
  flex-shrink: 0;
  cursor: pointer;
}

.pc-help-toggle:hover {
  color: var(--skin-accent);
}

.pc-chevron {
  transition: transform var(--dur-fast) ease-out;
}

.pc-chevron.open {
  transform: rotate(90deg);
}

.pc-help {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(230px, 1fr));
  gap: 8px;
  padding: 10px;
  border-radius: 9px;
  border: 1px solid var(--border-subtle);
  background: var(--bg-elevated);
}

.pc-item {
  min-width: 0;
  display: flex;
  flex-direction: column;
  gap: 6px;
  padding: 9px 10px;
  border-radius: 8px;
  background: var(--bg-surface);
  border: 1px solid var(--border-subtle);
}

.pc-item-head {
  display: flex;
  align-items: center;
  gap: 6px;
  font-size: 12px;
  font-weight: 600;
  color: var(--text-primary);
}

.pc-item-head svg {
  color: var(--skin-accent);
}

.pc-item-body {
  display: flex;
  flex-direction: column;
  gap: 4px;
}

.pc-caption {
  font-size: 10.5px;
  font-weight: 600;
  color: var(--text-muted);
}

.pc-syntax {
  margin: 0 0 4px;
  padding: 6px 8px;
  border-radius: 6px;
  background: var(--bg-code);
  color: var(--text-primary);
  font-family: var(--font-mono);
  font-size: 11px;
  line-height: 1.5;
  white-space: pre-wrap;
  overflow-wrap: anywhere;
}

.pc-result {
  font-size: 11.5px;
  line-height: 1.55;
  color: var(--text-secondary);
}

.pc-note {
  grid-column: 1 / -1;
  margin: 2px 2px 0;
  font-size: 11px;
  line-height: 1.55;
  color: var(--text-muted);
}
</style>
