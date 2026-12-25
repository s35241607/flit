<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { FilePen, FilePlus, FileSearch, Globe, ShieldAlert, SquareTerminal } from 'lucide-vue-next'
import type { PendingApproval } from '../types'
import {
  APPROVAL_ARM_MS,
  REMEMBER_LABELS,
  RISK_LABELS,
  approvalTitle,
  lineCount,
  revealText,
} from '../utils/toolCalls'

/**
 * An action Claude wants to take with computer access, waiting for the user. Everything
 * here is plain text interpolation (never v-html): the command, paths and file
 * contents come from the model.
 */
const props = defineProps<{
  approval: PendingApproval
  /** The oldest card still waiting: Ctrl+Shift+Y / N answer it. */
  first?: boolean
}>()

const emit = defineEmits<{
  (e: 'resolve', approved: boolean): void
  (e: 'remember', checked: boolean): void
}>()

const card = computed(() => props.approval.card)
const title = computed(() => approvalTitle(card.value, props.approval.labels))
const rememberLabel = computed(() => (props.approval.remember ? REMEMBER_LABELS[props.approval.remember] : ''))
const risks = computed(() => props.approval.labels.map((l) => RISK_LABELS[l]).filter(Boolean))
const expiresAt = computed(() =>
  new Date(props.approval.expiresAt).toLocaleTimeString('zh-TW', { hour: '2-digit', minute: '2-digit' })
)

// 允許 works only once the card has been on screen for a moment (see APPROVAL_ARM_MS).
const armed = ref(false)
let armTimer = 0
const cmdCodeRef = ref<HTMLElement | null>(null)
const commandOverflows = ref(false)
function measureOverflow() {
  const el = cmdCodeRef.value
  commandOverflows.value = Boolean(el && el.scrollHeight > el.clientHeight + 2)
}
onMounted(() => {
  armTimer = window.setTimeout(() => (armed.value = true), APPROVAL_ARM_MS)
  void nextTick(measureOverflow)
})
onBeforeUnmount(() => window.clearTimeout(armTimer))

// Model text, made safe to read: what would not show is shown as a marker.
const shown = computed(() => {
  const c = card.value
  return {
    command: revealText(c.command || ''),
    note: revealText(c.note || ''),
    preview: revealText(c.preview || ''),
    before: revealText(c.before || ''),
    after: revealText(c.after || ''),
    query: revealText(c.query || ''),
    pattern: revealText(c.pattern || ''),
    path: revealText(c.path || ''),
    fallback: revealText(c.path || c.tool || ''),
  }
})
watch(() => card.value.command, () => void nextTick(measureOverflow))
// Lines as shown (a folded run of blank lines is one): past about ten the box scrolls.
const commandLines = computed(() => lineCount(shown.value.command.map((seg) => seg.text).join('')))

function answer(approved: boolean) {
  if (props.approval.sending || (approved && !armed.value)) return
  emit('resolve', approved)
}
</script>

<template>
  <section
    class="approval"
    :class="{ sending: approval.sending }"
    role="group"
    :aria-label="title"
    :data-interrupt-id="approval.interruptId"
  >
    <header class="approval-head">
      <span class="approval-icon" aria-hidden="true">
        <SquareTerminal v-if="card.kind === 'command'" :size="13" />
        <FilePlus v-else-if="card.kind === 'write'" :size="13" />
        <FilePen v-else-if="card.kind === 'edit'" :size="13" />
        <Globe v-else-if="card.kind === 'search'" :size="13" />
        <FileSearch v-else-if="card.kind === 'read' || card.kind === 'find' || card.kind === 'grep'" :size="13" />
        <ShieldAlert v-else :size="13" />
      </span>
      <div class="approval-head-text">
        <span class="approval-title">{{ title }}</span>
        <span v-for="risk in risks" :key="risk" class="risk-chip">{{ risk }}</span>
      </div>
    </header>

    <template v-if="card.kind === 'command'">
      <pre ref="cmdCodeRef" class="approval-code"><template v-for="(seg, i) in shown.command" :key="i"><span v-if="seg.mark" class="hidden-mark">{{ seg.text }}</span><template v-else>{{ seg.text }}</template></template></pre>
      <p v-if="commandLines > 10 || commandOverflows" class="approval-note">{{ commandLines > 10 ? `共 ${commandLines} 行，請捲動看完整個指令。` : '指令內容較長，請捲動看完整個指令。' }}</p>
      <p v-if="card.note" class="approval-note">Claude 的說明：<template v-for="(seg, i) in shown.note" :key="i"><span v-if="seg.mark" class="hidden-mark">{{ seg.text }}</span><template v-else>{{ seg.text }}</template></template></p>
    </template>

    <template v-else-if="card.kind === 'write'">
      <div class="approval-path">
        <span class="path-text"><template v-for="(seg, i) in shown.path" :key="i"><span v-if="seg.mark" class="hidden-mark">{{ seg.text }}</span><template v-else>{{ seg.text }}</template></template></span>
        <span class="path-meta">{{ card.exists ? '覆寫既有檔案' : '新檔案' }} · {{ card.lines ?? 0 }} 行</span>
      </div>
      <pre class="approval-code"><template v-for="(seg, i) in shown.preview" :key="i"><span v-if="seg.mark" class="hidden-mark">{{ seg.text }}</span><template v-else>{{ seg.text }}</template></template></pre>
      <p v-if="card.truncated" class="approval-note">內容較長，只顯示開頭。</p>
    </template>

    <template v-else-if="card.kind === 'edit'">
      <div class="approval-path">
        <span class="path-text"><template v-for="(seg, i) in shown.path" :key="i"><span v-if="seg.mark" class="hidden-mark">{{ seg.text }}</span><template v-else>{{ seg.text }}</template></template></span>
        <span v-if="card.all" class="path-meta">取代所有相同的內容</span>
      </div>
      <div class="diff">
        <div class="diff-label">原本</div>
        <pre class="approval-code before"><template v-for="(seg, i) in shown.before" :key="i"><span v-if="seg.mark" class="hidden-mark">{{ seg.text }}</span><template v-else>{{ seg.text }}</template></template></pre>
        <div class="diff-label">改成</div>
        <pre class="approval-code after"><template v-for="(seg, i) in shown.after" :key="i"><span v-if="seg.mark" class="hidden-mark">{{ seg.text }}</span><template v-else>{{ seg.text }}</template></template></pre>
      </div>
      <p v-if="card.truncated" class="approval-note">變更較長，只顯示開頭。</p>
    </template>

    <template v-else-if="card.kind === 'search'">
      <pre class="approval-code"><template v-for="(seg, i) in shown.query" :key="i"><span v-if="seg.mark" class="hidden-mark">{{ seg.text }}</span><template v-else>{{ seg.text }}</template></template></pre>
      <p class="approval-note">搜尋字詞會送到搜尋服務。</p>
    </template>

    <template v-else-if="card.kind === 'find' || card.kind === 'grep'">
      <pre class="approval-code"><template v-for="(seg, i) in shown.pattern" :key="i"><span v-if="seg.mark" class="hidden-mark">{{ seg.text }}</span><template v-else>{{ seg.text }}</template></template></pre>
      <div class="approval-path after-code">
        <span class="path-text"><template v-for="(seg, i) in shown.path" :key="i"><span v-if="seg.mark" class="hidden-mark">{{ seg.text }}</span><template v-else>{{ seg.text }}</template></template></span>
      </div>
    </template>

    <template v-else>
      <pre class="approval-code"><template v-for="(seg, i) in shown.fallback" :key="i"><span v-if="seg.mark" class="hidden-mark">{{ seg.text }}</span><template v-else>{{ seg.text }}</template></template></pre>
    </template>

    <footer class="approval-foot">
      <label v-if="rememberLabel" class="remember">
        <input
          type="checkbox"
          :checked="approval.rememberChecked === true"
          :disabled="approval.sending"
          @change="emit('remember', ($event.target as HTMLInputElement).checked)"
        />
        <span>{{ rememberLabel }}</span>
      </label>
      <span class="expiry">{{ expiresAt }} 自動拒絕</span>
      <div class="approval-actions">
        <button
          type="button"
          class="act-btn"
          :disabled="approval.sending"
          :title="first ? '拒絕 (Ctrl + Shift + N)' : '拒絕'"
          @click="answer(false)"
        >
          拒絕
        </button>
        <button
          type="button"
          class="act-btn primary"
          :disabled="approval.sending || !armed"
          :title="first ? '允許 (Ctrl + Shift + Y)' : '允許'"
          @click="answer(true)"
        >
          允許
        </button>
      </div>
    </footer>
  </section>
</template>

<style scoped>
.approval {
  margin-top: 8px;
  padding: 9px 10px 8px;
  border-radius: 10px;
  background: var(--bg-elevated);
  border: 1px solid var(--warning);
  box-shadow: var(--specular);
}

.approval.sending {
  opacity: 0.6;
}

.approval-head {
  display: flex;
  align-items: flex-start;
  gap: 7px;
  margin-bottom: 7px;
}

/* The question and its risk labels; in a narrow window the question wraps beside the
   icon and the labels go under it. */
.approval-head-text {
  flex: 1;
  min-width: 0;
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 3px 6px;
  min-height: 20px;
}

.approval-icon {
  width: 20px;
  height: 20px;
  border-radius: 6px;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  flex-shrink: 0;
  color: var(--warning);
  background: color-mix(in srgb, var(--warning) 14%, transparent);
}

.approval-title {
  min-width: 0;
  font-size: 12.5px;
  font-weight: 600;
  line-height: 20px;
  color: var(--text-primary);
  margin-right: 2px;
}

.risk-chip {
  height: 19px;
  padding: 0 7px;
  border-radius: 999px;
  display: inline-flex;
  align-items: center;
  font-size: 11px;
  color: var(--warning);
  background: color-mix(in srgb, var(--warning) 12%, transparent);
  white-space: nowrap;
  flex-shrink: 0;
}

.approval-code {
  margin: 0;
  padding: 7px 9px;
  max-height: 220px;
  overflow: auto;
  border-radius: 7px;
  background: var(--bg-code);
  border: 1px solid var(--border-subtle);
  color: var(--text-primary);
  font-family: var(--font-mono);
  font-size: 12px;
  line-height: 1.5;
  white-space: pre-wrap;
  overflow-wrap: anywhere;
}

/* Something the text would not show (an invisible character, blank lines, a run of
   spaces), drawn as a marker so it is seen. */
.hidden-mark {
  padding: 0 3px;
  border-radius: 4px;
  color: var(--warning);
  background: color-mix(in srgb, var(--warning) 14%, transparent);
  font-size: 11px;
}

.approval-note {
  margin: 6px 0 0;
  font-size: 11.5px;
  color: var(--text-muted);
  overflow-wrap: anywhere;
}

.approval-path {
  display: flex;
  align-items: baseline;
  flex-wrap: wrap;
  gap: 4px 8px;
  margin-bottom: 6px;
}

.approval-path.after-code {
  margin: 6px 0 0;
}

.path-text {
  font-family: var(--font-mono);
  font-size: 12px;
  color: var(--text-primary);
  overflow-wrap: anywhere;
  min-width: 0;
}

.path-meta {
  font-size: 11px;
  color: var(--text-muted);
  white-space: nowrap;
  flex-shrink: 0;
}

.diff {
  display: grid;
  gap: 4px;
}

.diff-label {
  font-size: 11px;
  color: var(--text-muted);
}

.approval-code.before {
  border-color: color-mix(in srgb, var(--danger) 35%, var(--border-subtle));
}

.approval-code.after {
  border-color: color-mix(in srgb, var(--success) 35%, var(--border-subtle));
}

.approval-foot {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 6px 10px;
  margin-top: 8px;
}

.remember {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  font-size: 11.5px;
  color: var(--text-secondary);
  cursor: pointer;
  min-width: 0;
}

.remember input {
  margin: 0;
  flex-shrink: 0;
  accent-color: var(--skin-accent);
}

.expiry {
  font-size: 11px;
  color: var(--text-muted);
  white-space: nowrap;
  flex-shrink: 0;
}

.approval-actions {
  display: flex;
  gap: 6px;
  margin-left: auto;
  flex-shrink: 0;
}

.approval-actions .act-btn {
  min-width: 56px;
}

.approval-actions .act-btn:disabled {
  cursor: default;
}
</style>
