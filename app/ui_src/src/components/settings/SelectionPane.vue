<script setup lang="ts">
import { ref, computed, nextTick, watch, onBeforeUnmount, onDeactivated } from 'vue'
import {
  X,
  Plus,
  MessageSquare,
  MousePointerClick,
  PanelTop,
} from 'lucide-vue-next'
import CustomSelect from '../CustomSelect.vue'
import { type SelectionAction } from '../../types'
import { useSettingsContext } from './context'
import SetSwitch from './SetSwitch.vue'
import PartTabs from './PartTabs.vue'
import CapturePart from './CapturePart.vue'
import { part } from './nav'
import { zoomOf } from '../../utils/dom'

const { draft, actionPresetOptions } = useSettingsContext()

const selectedActionId = ref<string>(draft.value.selectionActions[0]?.id || '')

const selectedAction = computed<SelectionAction | undefined>(() =>
  draft.value.selectionActions.find((a) => a.id === selectedActionId.value)
)

watch(
  () => draft.value.selectionActions,
  (list) => {
    if (!list.some((a) => a.id === selectedActionId.value)) {
      selectedActionId.value = list[0]?.id || ''
    }
  }
)

// Why 先看修改再取代 does nothing right now ("" when it does).
const reviewNote = computed(() => {
  if (draft.value.selectionActionMode !== 'tooltip') return '只在浮動工具列有效'
  return selectedAction.value?.outputMode === 'chat' ? '結果在主視窗顯示，不會取代原文' : ''
})

function addSelectionAction() {
  const id = `act-${Date.now()}`
  draft.value.selectionActions.push({
    id,
    name: '新動作',
    description: '自訂反白文字處理指令',
    icon: 'sparkles',
    presetId: draft.value.presets[0]?.id || 'translate',
    outputMode: 'replace',
    prompt: '請用繁體中文簡潔處理以下內容：',
  })
  selectedActionId.value = id
}

function deleteSelectionAction(id: string) {
  if (draft.value.selectionActions.length <= 1) return
  const idx = draft.value.selectionActions.findIndex((a) => a.id === id)
  if (idx === -1) return
  draft.value.selectionActions.splice(idx, 1)
  selectedActionId.value = draft.value.selectionActions[Math.max(0, idx - 1)]?.id || ''
}

// Drag-to-reorder for selection action chips (order = 1-9 quick keys).
// Pointer-based (not native HTML5 DnD): the chip lifts into a floating ghost that
// follows the pointer while the others slide out of the way live (FLIP via
// TransitionGroup), leaving a dashed slot where it will land. All geometry uses
// offsetLeft/offsetTop in the bar's own CSS pixels, so it stays correct under the
// root `zoom` and ignores in-flight FLIP transforms (no swap jitter).
interface ChipSortState {
  id: string
  pointerId: number
  startX: number
  startY: number
  active: boolean
  settling: boolean
  grabX: number
  grabY: number
  x: number
  y: number
  w: number
}

const actionBarEl = ref<HTMLElement | null>(null)
const chipEls = new Map<string, HTMLElement>()
const chipSort = ref<ChipSortState | null>(null)
let suppressChipClick = false
let settleTimer: number | undefined

const sortingActionIndex = computed(() =>
  chipSort.value ? draft.value.selectionActions.findIndex((a) => a.id === chipSort.value!.id) : -1,
)
const sortingAction = computed(() =>
  sortingActionIndex.value >= 0 ? draft.value.selectionActions[sortingActionIndex.value] : null,
)

function setChipEl(id: string, el: unknown) {
  if (el instanceof HTMLElement) chipEls.set(id, el)
  else chipEls.delete(id)
}

function toBarPoint(e: PointerEvent): { x: number; y: number } | null {
  const bar = actionBarEl.value
  if (!bar) return null
  const rect = bar.getBoundingClientRect()
  const scale = zoomOf(bar, rect)
  return { x: (e.clientX - rect.left) / scale, y: (e.clientY - rect.top) / scale }
}

function onChipPointerDown(e: PointerEvent, id: string) {
  if (e.button !== 0 || chipSort.value?.settling) return
  if ((e.target as HTMLElement).closest('.chip-remove')) return
  const p = toBarPoint(e)
  if (!p) return
  window.clearTimeout(settleTimer)
  chipSort.value = {
    id, pointerId: e.pointerId, startX: p.x, startY: p.y,
    active: false, settling: false, grabX: 0, grabY: 0, x: 0, y: 0, w: 0,
  }
  window.addEventListener('pointermove', onChipPointerMove)
  window.addEventListener('pointerup', onChipPointerUp)
  window.addEventListener('pointercancel', onChipPointerCancel)
}

function onChipPointerMove(e: PointerEvent) {
  const st = chipSort.value
  if (!st || e.pointerId !== st.pointerId || st.settling) return
  const p = toBarPoint(e)
  if (!p) return
  if (!st.active) {
    if (Math.hypot(p.x - st.startX, p.y - st.startY) < 4) return
    const el = chipEls.get(st.id)
    if (!el) return
    st.active = true
    st.w = el.offsetWidth
    st.grabX = st.startX - el.offsetLeft
    st.grabY = st.startY - el.offsetTop
  }
  e.preventDefault()
  st.x = p.x - st.grabX
  st.y = p.y - st.grabY
  reorderUnderPointer(st, p)
}

// Hit-test with the pointer itself (not the ghost's centre): wherever the user grabbed
// the chip, the slot follows the cursor. Positions are final layout offsets, so
// in-flight FLIP transforms never cause a swap back-and-forth.
function reorderUnderPointer(st: ChipSortState, p: { x: number; y: number }) {
  const list = draft.value.selectionActions
  const from = list.findIndex((a) => a.id === st.id)
  if (from === -1) return
  let to = -1
  let first: { idx: number; left: number } | null = null
  let last: { idx: number; right: number } | null = null
  for (let i = 0; i < list.length; i++) {
    const el = chipEls.get(list[i].id)
    if (!el) continue
    const top = el.offsetTop
    if (p.y < top - 6 || p.y > top + el.offsetHeight + 6) continue
    const left = el.offsetLeft
    const right = left + el.offsetWidth
    if (!first || left < first.left) first = { idx: i, left }
    if (!last || right > last.right) last = { idx: i, right }
    if (i === from) {
      if (p.x >= left && p.x <= right) return
      continue
    }
    if (p.x >= left && p.x <= right) {
      const before = p.x < left + el.offsetWidth / 2
      to = before ? (i < from ? i : i - 1) : i < from ? i + 1 : i
      break
    }
  }
  if (to === -1 && first && p.x < first.left) to = first.idx <= from ? first.idx : first.idx - 1
  if (to === -1 && last && p.x > last.right) to = last.idx >= from ? last.idx : last.idx + 1
  if (to === -1 || to === from) return
  const [moved] = list.splice(from, 1)
  list.splice(to, 0, moved)
}

function onChipPointerUp(e: PointerEvent) {
  const st = chipSort.value
  if (!st || e.pointerId !== st.pointerId) return
  detachChipListeners()
  if (!st.active) {
    chipSort.value = null
    return
  }
  // Fast flicks may deliver the final position only with pointerup.
  const p = toBarPoint(e)
  if (p) {
    st.x = p.x - st.grabX
    st.y = p.y - st.grabY
    reorderUnderPointer(st, p)
  }
  // Swallow the click that follows a drag so it doesn't count as a chip click.
  suppressChipClick = true
  window.setTimeout(() => (suppressChipClick = false), 0)
  selectedActionId.value = st.id
  // Glide the ghost into its slot after Vue flushes the final reorder, then drop it.
  st.settling = true
  void nextTick(() => {
    if (chipSort.value !== st) return
    const el = chipEls.get(st.id)
    if (el) {
      st.x = el.offsetLeft
      st.y = el.offsetTop
    }
  })
  settleTimer = window.setTimeout(() => (chipSort.value = null), 170)
}

function onChipPointerCancel() {
  detachChipListeners()
  chipSort.value = null
}

function onChipClickCapture(e: MouseEvent) {
  if (!suppressChipClick) return
  e.stopPropagation()
  e.preventDefault()
}

function detachChipListeners() {
  window.removeEventListener('pointermove', onChipPointerMove)
  window.removeEventListener('pointerup', onChipPointerUp)
  window.removeEventListener('pointercancel', onChipPointerCancel)
}

function moveSelectionAction(id: string, delta: number) {
  const list = draft.value.selectionActions
  const from = list.findIndex((a) => a.id === id)
  const to = from + delta
  if (from === -1 || to < 0 || to >= list.length) return
  const [moved] = list.splice(from, 1)
  list.splice(to, 0, moved)
}

onBeforeUnmount(() => {
  detachChipListeners()
  window.clearTimeout(settleTimer)
})

onDeactivated(() => {
  detachChipListeners()
  window.clearTimeout(settleTimer)
  chipSort.value = null
})
</script>

<template>
  <div class="pane-body">
    <PartTabs page="selection" :tabs="[{ id: 'text', label: '反白文字' }, { id: 'capture', label: '框選畫面' }]" />
    <CapturePart v-if="part.selection === 'capture'" />
    <div v-show="part.selection === 'text'" class="part-body">
      <div class="set-title">顯示方式</div>
      <div class="mode-grid" data-set="selMode">
        <button
          type="button"
          class="mode-card"
          :class="{ active: draft.selectionActionMode === 'tooltip' }"
          @click="draft.selectionActionMode = 'tooltip'"
        >
          <div class="mode-head">
            <MousePointerClick :size="14" class="mode-icon" />
            <span class="mode-title">浮動工具列</span>
          </div>
          <p>在文字旁選動作</p>
        </button>

        <button
          type="button"
          class="mode-card"
          :class="{ active: draft.selectionActionMode === 'menu' }"
          @click="draft.selectionActionMode = 'menu'"
        >
          <div class="mode-head">
            <PanelTop :size="14" class="mode-icon" />
            <span class="mode-title">視窗內動作列</span>
          </div>
          <p>在 Flit 視窗裡選動作</p>
        </button>

        <button
          type="button"
          class="mode-card"
          :class="{ active: draft.selectionActionMode === 'direct-translate' }"
          @click="draft.selectionActionMode = 'direct-translate'"
        >
          <div class="mode-head">
            <MessageSquare :size="14" class="mode-icon" />
            <span class="mode-title">直接翻譯</span>
          </div>
          <p>不選動作，直接翻譯</p>
        </button>
      </div>

      <div class="set-title">動作</div>
      <div
        ref="actionBarEl" data-set="actions"
        class="chip-bar action-bar"
        :class="{ sorting: chipSort?.active }"
        @click.capture="onChipClickCapture"
      >
        <TransitionGroup name="chip-move">
          <div
            v-for="(act, idx) in draft.selectionActions"
            :key="act.id"
            :ref="(el) => setChipEl(act.id, el)"
            class="chip-wrap"
            :class="{ placeholder: chipSort?.active && chipSort.id === act.id }"
            title="拖曳排序 (Alt + ← / →)"
            @pointerdown="onChipPointerDown($event, act.id)"
          >
            <button
              type="button"
              class="entity-chip draggable"
              :class="{ active: act.id === selectedActionId }"
              @click="selectedActionId = act.id"
              @keydown.alt.left.prevent="moveSelectionAction(act.id, -1)"
              @keydown.alt.right.prevent="moveSelectionAction(act.id, 1)"
            >
              <span class="act-idx">{{ idx + 1 }}</span>
              <span>{{ act.name || '未命名' }}</span>
            </button>
            <button
              v-if="draft.selectionActions.length > 1"
              type="button"
              class="chip-remove"
              :title="`刪除「${act.name || '未命名'}」`"
              :aria-label="`刪除「${act.name || '未命名'}」`"
              @click.stop="deleteSelectionAction(act.id)"
            >
              <X :size="10" />
            </button>
          </div>
        </TransitionGroup>
        <div
          v-if="chipSort?.active && sortingAction"
          class="chip-ghost"
          :class="{ settling: chipSort.settling }"
          :style="{ transform: `translate(${chipSort.x}px, ${chipSort.y}px)`, width: `${chipSort.w}px` }"
          aria-hidden="true"
        >
          <span class="entity-chip draggable active">
            <span class="act-idx">{{ sortingActionIndex + 1 }}</span>
            <span>{{ sortingAction.name || '未命名' }}</span>
          </span>
        </div>
        <button type="button" class="entity-chip add" @click="addSelectionAction">
          <Plus :size="12" />
          <span>新增動作</span>
        </button>
      </div>

      <div v-if="selectedAction" class="editor-stack">
        <div class="two-col">
          <label class="field">
            <span>名稱</span>
            <input v-model="selectedAction.name" type="text" placeholder="例如：中文潤飾" />
          </label>
          <div class="field">
            <span>結果</span>
            <div class="kind-switch full">
              <button
                type="button"
                class="kind-pill"
                :class="{ active: (selectedAction.outputMode || 'replace') === 'replace' }"
                @click="selectedAction.outputMode = 'replace'"
              >
                取代原文
              </button>
              <button
                type="button"
                class="kind-pill"
                :class="{ active: selectedAction.outputMode === 'chat' }"
                @click="selectedAction.outputMode = 'chat'"
              >
                在主視窗顯示
              </button>
            </div>
          </div>
        </div>

        <div class="set-card">
          <SetSwitch
            :model-value="selectedAction.review === true"
            data-set="review"
            label="先看修改再取代"
            :note="reviewNote"
            :muted="!!reviewNote"
            @update:model-value="(v) => (selectedAction!.review = v)"
          />
        </div>

        <div class="field">
          <span>使用的分頁</span>
          <CustomSelect
            :model-value="selectedAction.presetId"
            :options="actionPresetOptions"
            @update:model-value="(v) => (selectedAction!.presetId = String(v))"
          />
        </div>

        <label class="field">
          <span>Prompt</span>
          <textarea
            v-model="selectedAction.prompt"
            rows="4"
            placeholder="留空則沿用分頁的規則"
          />
        </label>

      </div>
      <div class="set-title">反白時</div>
      <div class="set-card">
        <SetSwitch
          v-model="draft.quickAnswers"
          data-set="quickAnswers"
          label="時間戳記、算式、色碼直接給答案"
          :note="draft.selectionActionMode === 'tooltip' ? '' : '只在浮動工具列有效'"
          :muted="draft.selectionActionMode !== 'tooltip'"
        />
        <SetSwitch v-model="draft.autoSpeakWord" data-set="autoSpeak" label="單字自動發音" />
      </div>
    </div>
  </div>
</template>
