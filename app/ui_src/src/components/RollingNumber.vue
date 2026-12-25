<script setup lang="ts">
import { computed, onMounted, ref, watch } from 'vue'
import { ROLL_CELLS, rollDigit } from '../utils/motion'

/**
 * A number whose digits roll to their new value at full motion (DESIGN.md "Motion"):
 * up when it rises, down when it falls, and a new leading digit grows in. Below full
 * motion, while Flit is hidden, and on the first render the digits just change.
 */
const props = withDefaults(
  defineProps<{
    /** The text to show, such as "110%" or "3.4": its digits roll, the rest stays put. */
    value: string
    /** Roll time in ms; 0 uses the --glide spring (--dur-glide). */
    duration?: number
  }>(),
  { duration: 0 }
)

/** Height of one cell of a strip, in em (the column shows exactly one). */
const CELL_EM = 1.25

// Columns are keyed from the right, so a new leading digit leaves the others in place.
const cols = computed(() => {
  const chars = Array.from(props.value)
  return chars.map((ch, i) => ({
    key: chars.length - 1 - i,
    ch,
    digit: ch >= '0' && ch <= '9' ? ch.charCodeAt(0) - 48 : -1,
  }))
})

const strips = new Map<number, HTMLElement>()
/** The cell each strip was last sent to. */
const targets = new Map<number, number>()
const ready = ref(false)
/** Columns whose strip is rolling now. At rest a column shows its digit as plain text:
 *  a strip shifted by N × 1.25em lands on fractional pixels at most zoom levels, and
 *  each digit then sat a little higher or lower than the next (110% looked crooked). */
const rolling = ref(new Set<number>())
function setRolling(key: number, on: boolean) {
  const next = new Set(rolling.value)
  if (on) next.add(key)
  else next.delete(key)
  rolling.value = next
}

function setStrip(key: number, el: unknown) {
  if (el instanceof HTMLElement) {
    strips.set(key, el)
  } else {
    strips.delete(key)
    targets.delete(key)
  }
}

const cellTransform = (cell: number) => `translateY(${-cell * CELL_EM}em)`

function rolls(): boolean {
  const root = document.documentElement
  return ready.value && root.dataset.motion === 'full' && root.dataset.paused === undefined
}

/** The cell a strip shows right now, a fraction while it rolls. */
function shownCell(el: HTMLElement, fallback: number): number {
  const style = getComputedStyle(el)
  const cellPx = parseFloat(style.fontSize) * CELL_EM
  if (!(cellPx > 0)) return fallback
  const ty = style.transform === 'none' ? 0 : new DOMMatrixReadOnly(style.transform).m42
  return -ty / cellPx
}

// Cache root CSS --glide / --dur-glide so 100 ms wait ticks don't call getComputedStyle +
// CSS.supports on documentElement every frame.
let cachedGlideKey = ''
let cachedEasing = 'ease-out'
let cachedDur = 350

function readGlideMotion(): { easing: string; duration: number } {
  const root = document.documentElement
  const key = `${root.dataset.motion || ''}|${root.dataset.theme || ''}`
  if (key !== cachedGlideKey) {
    cachedGlideKey = key
    const rootStyle = getComputedStyle(root)
    const glide = rootStyle.getPropertyValue('--glide').trim()
    cachedEasing = glide && CSS.supports('transition-timing-function', glide) ? glide : 'ease-out'
    cachedDur = parseFloat(rootStyle.getPropertyValue('--dur-glide')) || 350
  }
  return { easing: cachedEasing, duration: cachedDur }
}

function sync(dir: number) {
  const animate = rolls()
  let easing = 'ease-out'
  let duration = props.duration
  if (animate) {
    const cached = readGlideMotion()
    easing = cached.easing
    if (!duration) duration = cached.duration
  }
  for (const col of cols.value) {
    if (col.digit < 0) continue
    const el = strips.get(col.key)
    if (!el) continue
    const target = targets.get(col.key)
    if (target === undefined || !animate) {
      if (rolling.value.has(col.key)) {
        el.getAnimations().forEach((a) => a.cancel())
        setRolling(col.key, false)
      }
      el.style.transform = cellTransform(col.digit + 10)
      targets.set(col.key, col.digit + 10)
      continue
    }
    if (((target % 10) + 10) % 10 === col.digit) continue
    const { from, to } = rollDigit(shownCell(el, target), target, col.digit, dir)
    el.getAnimations().forEach((a) => a.cancel())
    el.style.transform = cellTransform(to)
    const anim = el.animate([{ transform: cellTransform(from) }, { transform: cellTransform(to) }], {
      duration,
      easing,
    })
    const key = col.key
    setRolling(key, true)
    anim.onfinish = () => {
      if (!el.getAnimations().some((a) => a !== anim && a.playState === 'running')) setRolling(key, false)
    }
    targets.set(col.key, to)
  }
}

watch(
  () => props.value,
  (next, prev) => {
    const a = parseFloat(next)
    const b = parseFloat(prev)
    sync(Number.isFinite(a) && Number.isFinite(b) && a < b ? -1 : 1)
  },
  { flush: 'post' }
)

onMounted(() => {
  sync(1)
  ready.value = true
})
</script>

<template>
  <span class="rn" :class="{ ready }">
    <span class="rn-sr">{{ value }}</span>
    <span
      v-for="col in cols"
      :key="col.key"
      class="rn-col"
      :class="{ digit: col.digit >= 0, rolling: rolling.has(col.key) }"
      aria-hidden="true"
    >
      <template v-if="col.digit >= 0">
        <span :ref="(el) => setStrip(col.key, el)" class="rn-strip">
          <span v-for="n in ROLL_CELLS" :key="n" class="rn-cell">{{ (n - 1) % 10 }}</span>
        </span>
        <span class="rn-still">{{ col.ch }}</span>
      </template>
      <template v-else>{{ col.ch }}</template>
    </span>
  </span>
</template>

<style scoped>
.rn {
  position: relative;
  display: inline-flex;
  align-items: center;
  font-variant-numeric: tabular-nums;
  white-space: nowrap;
}

.rn-col {
  display: inline-block;
  height: 1.25em;
  line-height: 1.25em;
  overflow: hidden;
  flex-shrink: 0;
}

.rn-col.digit {
  position: relative;
  width: 1ch;
  text-align: center;
}

/* At rest: the digit as plain text, on the same line box as "%". */
.rn-col.digit:not(.rolling) .rn-strip {
  visibility: hidden;
}

.rn-still {
  position: absolute;
  inset: 0;
}

.rn-col.rolling .rn-still {
  visibility: hidden;
}

.rn-strip,
.rn-cell {
  display: block;
}

.rn-cell {
  height: 1.25em;
}

/* Full motion: a digit that appears (99 → 100) widens into place. */
html[data-motion='full'] .rn.ready .rn-col.digit {
  transition: width var(--dur-glide) var(--glide);
}

@starting-style {
  html[data-motion='full'] .rn.ready .rn-col.digit {
    width: 0;
  }
}

.rn-sr {
  position: absolute;
  width: 1px;
  height: 1px;
  overflow: hidden;
  clip-path: inset(50%);
  white-space: nowrap;
}
</style>
