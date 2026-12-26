<script setup lang="ts">
import { computed } from 'vue'
import { Check, ClipboardPaste, Copy, Loader2, Square, Volume2 } from 'lucide-vue-next'
import { useCopied } from '../composables/useCopied'
import { loadingKey, playingKey, toggleSpeak } from '../utils/tts'
import { pasteTerm, type WordEntry } from '../utils/translationParser'

/** A word's dictionary entry (DESIGN.md "Word Card"); the toolbar draws the same one
 *  (selection_tooltip.py `_lay_out_word`). Its words look themselves up when clicked. */
const props = defineProps<{
  entry: WordEntry
  messageId: string
  canPasteBack?: boolean
  /** Still being written, or another reply is: nothing can be looked up or copied yet. */
  busy: boolean
  streaming: boolean
}>()

const emit = defineEmits<{
  (e: 'copy', text: string): void
  (e: 'paste-back', text: string): void
  (e: 'lookup', word: string): void
}>()

const { copied, mark } = useCopied<string>()
const term = computed(() => pasteTerm(props.entry))
/** The translation is there to take, though the rest may still be coming. */
const ready = computed(() => !props.streaming || props.entry.means.length > 0)
const keyOf = (slow: boolean) => `${props.messageId}:word:${slow ? 'slow' : 'norm'}`
const speak = (slow: boolean) => toggleSpeak(keyOf(slow), props.entry.word, props.entry.lang, slow)

const chipRows = computed(() => [
  { name: '同義', words: props.entry.synonyms.map((w) => ({ word: w, note: '' })) },
  { name: '反義', words: props.entry.antonyms.map((w) => ({ word: w, note: '' })) },
  { name: '詞形', words: props.entry.forms },
])
/** While it is written, the rows most entries have stand as grey lines until their words
 *  come; one that never comes leaves with the end of the reply. */
const waiting = (name: string) => props.streaming && name !== '反義'

function copyTerm() {
  emit('copy', term.value)
  mark('term')
}
</script>

<template>
  <div class="word-card">
    <div class="word-head">
      <span class="word-term">{{ entry.word }}</span>
      <span v-if="entry.sound" class="word-sound">{{ entry.sound }}</span>
    </div>

    <div class="word-rows">
      <div class="word-row">
        <template v-for="(m, i) in entry.means" :key="i">
          <span class="word-label">{{ i && m.pos === entry.means[i - 1].pos ? '' : m.pos || '意思' }}</span>
          <div class="word-body">{{ m.text }}</div>
        </template>
        <template v-if="streaming && !entry.means.length">
          <span class="word-label">意思</span>
          <div class="word-body"><i class="word-bar" style="width: 38%" /></div>
        </template>
      </div>

      <div v-if="entry.examples.length || waiting('例句')" class="word-row">
        <span class="word-label">例句</span>
        <div class="word-body">
          <template v-for="(ex, i) in entry.examples" :key="i">
            <div>{{ ex.text }}</div>
            <div v-if="ex.translation" class="word-dim">{{ ex.translation }}</div>
          </template>
          <template v-if="!entry.examples.length">
            <i class="word-bar" style="width: 82%" />
            <i class="word-bar" style="width: 56%" />
          </template>
        </div>
      </div>

      <template v-for="row in chipRows" :key="row.name">
        <div v-if="row.words.length || waiting(row.name)" class="word-row">
          <span class="word-label in-chips">{{ row.name }}</span>
          <div class="word-body word-chips">
            <button
              v-for="w in row.words"
              :key="w.word"
              type="button"
              class="act-btn word-chip"
              :disabled="busy"
              :title="`查「${w.word}」`"
              @click="emit('lookup', w.word)"
            >
              <span>{{ w.word }}</span>
              <span v-if="w.note" class="word-dim">{{ w.note }}</span>
            </button>
            <template v-if="!row.words.length">
              <i class="word-bar chip" />
              <i class="word-bar chip" />
            </template>
          </div>
        </div>
      </template>

      <div v-if="entry.usage || waiting('用法')" class="word-row">
        <span class="word-label">用法</span>
        <div class="word-body">
          <template v-if="entry.usage">{{ entry.usage }}</template>
          <i v-else class="word-bar" style="width: 68%" />
        </div>
      </div>
    </div>

    <div class="word-tools">
      <button
        type="button"
        class="act-btn"
        :class="{ active: playingKey === keyOf(false) }"
        title="朗讀"
        @click="speak(false)"
      >
        <Loader2 v-if="loadingKey === keyOf(false)" :size="12" class="spin" />
        <Square v-else-if="playingKey === keyOf(false)" :size="10" class="icon-w12" />
        <Volume2 v-else :size="12" />
        <span>{{ playingKey === keyOf(false) ? '停止' : '朗讀' }}</span>
      </button>
      <button
        type="button"
        class="act-btn mono-tag"
        :class="{ active: playingKey === keyOf(true) }"
        title="慢速朗讀"
        @click="speak(true)"
      >
        <Loader2 v-if="loadingKey === keyOf(true)" :size="12" class="spin" />
        <span v-else>0.75x</span>
      </button>
      <span class="word-source label-w4" title="內容由 AI 產生，不是來自字典">{{ streaming ? '補充中…' : 'AI 產生' }}</span>
      <span class="word-tools-end">
      <button
        v-if="canPasteBack"
        type="button"
        class="act-btn"
        :disabled="!ready || !term"
        :title="`貼回「${term}」 (Ctrl + Shift + V)`"
        @click="emit('paste-back', term)"
      >
        <ClipboardPaste :size="12" />
        <span>貼回</span>
      </button>
      <button
        type="button"
        class="act-btn primary"
        :class="{ copied: copied === 'term' }"
        :disabled="!ready || !term"
        :title="copied === 'term' ? '已複製' : `複製「${term}」`"
        @click="copyTerm"
      >
        <Check v-if="copied === 'term'" :size="12" />
        <Copy v-else :size="12" />
        <span>複製</span>
      </button>
      </span>
    </div>
  </div>
</template>

<style scoped>
.word-card {
  background: var(--bg-elevated);
  border: 1px solid var(--border-subtle);
  border-radius: 10px;
  padding: 12px 13px 10px;
  font-size: 13.5px;
  line-height: 1.58;
  color: var(--text-primary);
}

.word-head {
  display: flex;
  flex-wrap: wrap;
  align-items: baseline;
  gap: 2px 10px;
  user-select: text;
}

.word-term {
  font-size: 18px;
  font-weight: 600;
  line-height: 1.4;
  overflow-wrap: anywhere;
}

.word-sound,
.word-dim {
  color: var(--text-secondary);
}

/* One label column for the whole card, so every row's words start on one line. Wide enough
   for 形容詞 from the start: nothing moves when a part of speech arrives. */
.word-rows {
  display: grid;
  grid-template-columns: minmax(3.2em, auto) minmax(0, 1fr);
  column-gap: 12px;
  margin-top: 5px;
}

.word-row {
  display: grid;
  grid-column: 1 / -1;
  grid-template-columns: subgrid;
  align-items: baseline;
  row-gap: 3px;
}

.word-row + .word-row {
  margin-top: 8px;
  padding-top: 8px;
  border-top: 1px solid var(--border-subtle);
}

.word-label {
  white-space: nowrap;
  color: var(--text-muted);
}

/* Beside the first line of chips, also when they wrap. */
.word-label.in-chips {
  align-self: start;
  line-height: 26px;
}

.word-body {
  min-width: 0;
  overflow-wrap: anywhere;
  user-select: text;
}

/* A line of words still to come, as high as the line it stands for and on its baseline. */
.word-bar {
  display: block;
  position: relative;
  max-width: 100%;
  animation: wordWait 1.4s ease-in-out infinite;
}

.word-bar::before {
  content: '\200b';
}

.word-bar::after {
  content: '';
  position: absolute;
  inset: calc(50% - 4.5px) 0 auto;
  height: 9px;
  border-radius: 5px;
  background: var(--border-subtle);
}

.word-bar.chip {
  width: 74px;
  line-height: 26px;
}

.word-bar.chip::after {
  inset: 0;
  height: auto;
  border-radius: 7px;
}

@keyframes wordWait {
  50% {
    opacity: 0.45;
  }
}

.word-chips {
  display: flex;
  flex-wrap: wrap;
  gap: 5px;
}

.word-chip:disabled {
  cursor: default;
}

.word-tools {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 5px;
  margin-top: 10px;
  padding-top: 8px;
  border-top: 1px solid var(--border-subtle);
}

/* 貼回 and 複製 stay together when a narrow window wraps the row. */
.word-tools-end {
  display: inline-flex;
  gap: 5px;
  margin-left: auto;
}

.word-source {
  margin-left: 5px;
  font-size: 11px;
  color: var(--text-muted);
  white-space: nowrap;
  flex-shrink: 0;
}
</style>
