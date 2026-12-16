<script setup lang="ts">
import { computed, nextTick, onMounted, onUnmounted, ref, watch } from 'vue'
import { ChevronDown } from 'lucide-vue-next'
import ModelPicker from './ModelPicker.vue'
import { effortLabel, useModelFamilies } from '../composables/useModelFamilies'
import { ENGINE_LABELS, engineOfModel, type ModelEngine, type ModelOption, type QuotaGroup } from '../types'
import { headlinePercent, quotaFor, quotaTone } from '../utils/quota'

/**
 * Unified model selector shared by the composer's tool row (`variant="composer"`) and
 * Settings form fields (`variant="field"`). Handles zoom-safe viewport
 * positioning, Escape-key layering, and hosts the shared ModelPicker popover.
 */
const props = withDefaults(
  defineProps<{
    modelValue: string
    models: ModelOption[]
    quotaGroups: QuotaGroup[]
    /** Official system app icons keyed by tab id ('agy' | 'claude' | 'codex'). */
    engineIcons?: Record<string, string>
    /** 'composer' = compact control in the composer's tool row; 'field' = full-width Settings input. */
    variant?: 'composer' | 'field'
    /** Default model slug; enables the "follow default" choice ("" value). */
    followDefault?: string
    refreshable?: boolean
    refreshing?: boolean
  }>(),
  {
    variant: 'field',
    followDefault: undefined,
    refreshable: false,
    refreshing: false,
  }
)

const emit = defineEmits<{
  (e: 'update:modelValue', slug: string): void
  (e: 'refresh'): void
  (e: 'open-change', open: boolean): void
}>()

const COMPACT_ENGINE_PREFIX: Record<ModelEngine, string> = {
  agy: '',
  'claude-code': 'Claude · ',
  'claude-api': 'API · ',
  'gemini-api': 'API · ',
  codex: 'Codex · ',
}

const open = ref(false)
const openedAt = ref(0)
const triggerRef = ref<HTMLElement | null>(null)
const popRef = ref<HTMLElement | null>(null)
const popStyle = ref<Record<string, string>>({})
const openDirection = ref<'down' | 'up'>('down')

const effective = computed(() => props.modelValue || props.followDefault || '')
const { familyOf, effortOf } = useModelFamilies(
  computed(() => props.models),
  effective
)

const activeGroup = computed(() => {
  const slug = effective.value
  return quotaFor(props.quotaGroups, engineOfModel(slug), slug)
})

const activeQuotaPercent = computed(() => headlinePercent(activeGroup.value))

const dotColor = computed(() =>
  activeGroup.value?.status === 'disconnected'
    ? 'var(--danger)'
    : quotaTone(activeQuotaPercent.value)
)

const display = computed(() => {
  const slug = effective.value
  const fam = familyOf(slug)
  const effort = fam ? effortOf(slug) : ''
  const following = props.followDefault !== undefined && !props.modelValue

  if (props.variant === 'composer') {
    let name: string
    if (!fam) {
      name = slug.replace(/^(cc|capi|codex|gapi):/, '').split('@')[0]
    } else {
      const short = fam.label.replace(/^Gemini 4 /, 'G4 ').replace(/^Claude /, '')
      name = (COMPACT_ENGINE_PREFIX[fam.engine] ?? '') + short
    }
    return {
      prefix: '',
      name,
      effort: effort ? effortLabel(effort) : '',
      engine: fam ? ENGINE_LABELS[fam.engine] : '',
    }
  }

  return {
    prefix: following ? '跟隨預設 · ' : '',
    name: fam?.label ?? slug,
    effort: effort ? effortLabel(effort) : '',
    engine: fam ? ENGINE_LABELS[fam.engine] : '',
  }
})

/**
 * Measure the effective CSS zoom ratio between getBoundingClientRect() viewport
 * pixels and unscaled layout CSS pixels inside `<html style="zoom: ...">`.
 */
function getZoomScale(el: HTMLElement): number {
  if (el.offsetWidth > 0) {
    const measured = el.getBoundingClientRect().width / el.offsetWidth
    if (Number.isFinite(measured) && measured > 0.25 && measured < 4) {
      return measured
    }
  }
  const raw = parseFloat(getComputedStyle(document.documentElement).zoom || '1')
  return Number.isFinite(raw) && raw > 0 ? raw : 1
}

function place() {
  const el = triggerRef.value
  if (!el) return

  const scale = getZoomScale(el)
  const rawRect = el.getBoundingClientRect()

  // Convert viewport coordinates into layout CSS pixels (zoom-invariant)
  const vw = window.innerWidth / scale
  const vh = window.innerHeight / scale
  const left = rawRect.left / scale
  const right = rawRect.right / scale
  const top = rawRect.top / scale
  const bottom = rawRect.bottom / scale

  const EDGE = 10
  const GAP = 6
  const IDEAL_W = 374
  const IDEAL_H = 505

  const popW = Math.min(IDEAL_W, Math.max(260, vw - EDGE * 2))

  // Align left edge with trigger when it fits; otherwise anchor to trigger's right edge
  let popLeft = left
  if (popLeft + popW > vw - EDGE) {
    popLeft = right - popW
  }
  popLeft = Math.max(EDGE, Math.min(popLeft, vw - popW - EDGE))

  const below = vh - bottom - GAP - EDGE
  const above = top - GAP - EDGE
  const bestSide = Math.max(below, above)

  let maxH: number
  const style: Record<string, string> = {
    left: `${Math.round(popLeft)}px`,
    '--mp-width': `${Math.round(popW)}px`,
  }

  if (bestSide < 280 && vh - EDGE * 2 > bestSide + 60) {
    // Trigger sits near vertical middle on a tight viewport: float cleanly within
    // the full viewport height instead of cramping into a tiny 180-220px strip.
    maxH = Math.max(220, Math.min(IDEAL_H, Math.floor(vh - EDGE * 2)))
    const idealTop = Math.max(EDGE, Math.min(top - 24, vh - maxH - EDGE))
    openDirection.value = 'down'
    style.top = `${Math.round(idealTop)}px`
  } else {
    const openBelow = below >= 320 || below >= above
    const availH = openBelow ? below : above
    maxH = Math.max(200, Math.min(IDEAL_H, Math.floor(availH)))
    openDirection.value = openBelow ? 'down' : 'up'
    if (openBelow) {
      style.top = `${Math.round(bottom + GAP)}px`
    } else {
      style.bottom = `${Math.round(vh - top + GAP)}px`
    }
  }

  style['--mp-max-height'] = `${maxH}px`
  // The opening (main.css qc-pop) grows out of the corner nearest the trigger.
  const alignX =
    Math.abs(popLeft - left) < 1 ? 'left' : Math.abs(popLeft + popW - right) < 1 ? 'right' : 'center'
  style['--pop-origin'] = `${openDirection.value === 'down' ? 'top' : 'bottom'} ${alignX}`

  popStyle.value = style
}

function setOpen(next: boolean) {
  if (open.value === next) return
  if (next) openedAt.value = performance.now()
  open.value = next
  emit('open-change', next)
}

async function toggle() {
  if (open.value) {
    setOpen(false)
    return
  }
  place()
  setOpen(true)
  // Move focus out of the chat textarea so ↑/↓/←/→/Tab/Enter drive the picker cleanly
  triggerRef.value?.focus()
  await nextTick()
  place()
}

function close() {
  setOpen(false)
}

function pick(slug: string, keepOpen = false) {
  emit('update:modelValue', slug)
  if (!keepOpen) {
    setOpen(false)
  }
  // Intentionally do NOT re-run place() when keepOpen is true: changing effort
  // alters the trigger badge width (e.g. Low -> Medium), which would shift the
  // popover horizontally while the user is actively stepping efforts with ←/→.
}

function onDown(e: MouseEvent) {
  if (!open.value) return
  const t = e.target as Node
  if (triggerRef.value?.contains(t) || popRef.value?.contains(t)) return
  setOpen(false)
}

function onKeydown(e: KeyboardEvent) {
  if (!open.value) return
  if (e.key === 'Escape') {
    e.preventDefault()
    e.stopImmediatePropagation()
    setOpen(false)
    triggerRef.value?.focus()
  }
}

function onScroll(e: Event) {
  if (!open.value) return
  const target = e.target as Node
  if (popRef.value?.contains(target)) return
  // Only a scroll of something that contains the trigger moves the anchor; the chat
  // auto-scrolling during a streamed reply must not close the picker.
  if (triggerRef.value && target !== document && !target.contains(triggerRef.value)) return
  // Ignore browser focus-scroll events fired right as the trigger is clicked
  if (performance.now() - openedAt.value < 180) {
    requestAnimationFrame(() => {
      if (open.value) place()
    })
    return
  }
  setOpen(false)
}

function onResize() {
  if (open.value) place()
}

// Re-place if root zoom changes while popover is open (e.g., topbar +/- or Ctrl+wheel)
let zoomObserver: MutationObserver | null = null

watch(open, (isOpen) => {
  if (isOpen) {
    zoomObserver?.disconnect()
    zoomObserver = new MutationObserver(() => {
      if (open.value) requestAnimationFrame(place)
    })
    zoomObserver.observe(document.documentElement, {
      attributes: true,
      attributeFilter: ['style'],
    })
  } else {
    zoomObserver?.disconnect()
    zoomObserver = null
  }
})

onMounted(() => {
  window.addEventListener('mousedown', onDown, true)
  window.addEventListener('keydown', onKeydown, true)
  window.addEventListener('scroll', onScroll, true)
  window.addEventListener('resize', onResize)
})

onUnmounted(() => {
  zoomObserver?.disconnect()
  window.removeEventListener('mousedown', onDown, true)
  window.removeEventListener('keydown', onKeydown, true)
  window.removeEventListener('scroll', onScroll, true)
  window.removeEventListener('resize', onResize)
})

defineExpose({ toggle, close, isOpen: open })
</script>

<template>
  <div class="msel-host" :class="`msel-host--${variant}`">
    <button
      ref="triggerRef"
      type="button"
      class="msel"
      :class="[`msel--${variant}`, { open }]"
      :title="variant === 'composer' ? '模型 (Ctrl + M)\n思考強度 (Ctrl + Shift + E)' : undefined"
      :aria-expanded="open"
      aria-haspopup="dialog"
      @click.stop="toggle"
    >
      <span class="msel-dot" :style="{ background: dotColor }" />
      <span class="msel-name">{{ display.prefix }}{{ display.name }}</span>
      <span v-if="display.effort" class="msel-effort">{{ display.effort }}</span>
      <span
        v-if="variant === 'composer' && activeQuotaPercent !== null"
        class="msel-quota"
        :style="{ color: quotaTone(activeQuotaPercent) }"
      >
        {{ activeQuotaPercent }}%
      </span>
      <span v-else-if="variant === 'field' && display.engine" class="msel-engine">
        {{ display.engine }}
      </span>
      <ChevronDown :size="variant === 'composer' ? 12 : 13" class="msel-chev" />
    </button>
  </div>

  <Teleport to="body">
    <Transition :name="openDirection === 'down' ? 'qc-pop' : 'qc-pop-up'">
      <div v-if="open" ref="popRef" class="msel-pop" :style="popStyle">
        <ModelPicker
          :models="models"
          :model-value="modelValue"
          :quota-groups="quotaGroups"
          :engine-icons="engineIcons"
          :follow-default="followDefault"
          :refreshable="refreshable"
          :refreshing="refreshing"
          @select="pick"
          @close="close"
          @refresh="emit('refresh')"
        />
      </div>
    </Transition>
  </Teleport>
</template>

<style scoped>
.msel-host--composer {
  display: inline-flex;
  min-width: 0;
}

.msel-host--field {
  width: 100%;
  min-width: 0;
  container-type: inline-size;
}

/* Shared trigger base */
.msel {
  display: inline-flex;
  align-items: center;
  border: 1px solid var(--border-subtle);
  font-family: var(--font-sans);
  text-align: left;
  cursor: pointer;
  white-space: nowrap;
  transition: border-color 0.14s ease, background 0.14s ease, color 0.14s ease;
}

.msel-dot {
  width: 6px;
  height: 6px;
  border-radius: 50%;
  flex-shrink: 0;
}

.msel-name {
  min-width: 0;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.msel-effort {
  padding: 0 5px;
  border-radius: 4px;
  background: var(--bg-hover);
  color: var(--text-muted);
  font-size: 10.5px;
  font-weight: 500;
  line-height: 17px;
  white-space: nowrap;
  flex-shrink: 0;
}

.msel-chev {
  color: var(--text-muted);
  flex-shrink: 0;
  transition: transform 0.14s ease, color 0.14s ease;
}

.msel.open .msel-chev {
  transform: rotate(180deg);
  color: var(--skin-accent);
}

/* Variant: the composer's tool row. Quiet like the buttons beside it (no frame or fill
   until hovered or open), so the text box stays the composer's main surface. */
.msel--composer {
  gap: 6px;
  min-width: 0;
  height: 28px;
  padding: 0 7px 0 8px;
  border-color: transparent;
  border-radius: 7px;
  background: transparent;
  color: var(--text-secondary);
  font-size: 12px;
  font-weight: 500;
}

.msel--composer:hover,
.msel--composer.open {
  background: var(--bg-hover);
  color: var(--text-primary);
}

.msel--composer .msel-name {
  max-width: 150px;
}

.msel--composer .msel-effort {
  font-size: 10px;
  line-height: 16px;
}

.msel-quota {
  font-family: var(--font-mono);
  font-size: 10.5px;
  font-weight: 600;
  font-variant-numeric: tabular-nums;
  white-space: nowrap;
  flex-shrink: 0;
}

/* Variant: Settings form field */
.msel--field {
  width: 100%;
  min-width: 0;
  overflow: hidden;
  height: 34px;
  gap: 7px;
  padding: 0 10px;
  border-radius: 8px;
  background: var(--bg-elevated);
  color: var(--text-primary);
  font-size: 12.5px;
}

.msel--field:hover,
.msel--field.open {
  border-color: var(--skin-composer-focus);
}

.msel-engine {
  margin-left: auto;
  padding: 0 7px;
  border-radius: 999px;
  background: var(--skin-accent-soft);
  color: var(--skin-accent);
  font-size: 10.5px;
  font-weight: 600;
  line-height: 17px;
  white-space: nowrap;
  flex-shrink: 0;
}

.msel--field .msel-effort + .msel-chev,
.msel--field .msel-name + .msel-chev {
  margin-left: auto;
}

/* Narrow Settings columns (e.g., 130%-150% unscaled zoom): keep model name readable */
@container (max-width: 230px) {
  .msel--field .msel-engine {
    display: none;
  }

  .msel--field .msel-chev {
    margin-left: auto;
  }
}

@container (max-width: 155px) {
  .msel--field .msel-effort {
    display: none;
  }
}

/* Teleported popover host. It opens like every other popover (main.css qc-pop /
   qc-pop-up, origin from place()). */
.msel-pop {
  position: fixed;
  z-index: 3000;
}
</style>
