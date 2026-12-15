<script setup lang="ts">
import { computed, ref } from 'vue'
import {
  Moon,
  Sun,
  ZoomIn,
  RotateCcw,
  Sparkles,
  Feather,
  CircleSlash,
  Layers,
} from 'lucide-vue-next'
import { THEME_SKINS, type MotionLevel, type ThemeSkin } from '../../types'
import { graphicsCap } from '../../utils/gpu'
import { useSettingsContext } from './context'
import ThemeSkinCard from '../ThemeSkinCard.vue'
import ThemeAmbience from '../ThemeAmbience.vue'
import MotionPreview from './MotionPreview.vue'
import GlassPreview from './GlassPreview.vue'

const {
  draft,
  glassSupported,
  previewTheme,
  previewMotion,
  previewAmbience,
  previewGlass,
  previewZoom,
} = useSettingsContext()

const motionOptions = [
  { value: 'full', label: '完整', icon: Sparkles, desc: '彈出、滑動與流光' },
  { value: 'reduced', label: '精簡', icon: Feather, desc: '只淡入淡出' },
  { value: 'off', label: '關閉', icon: CircleSlash, desc: '瞬間切換，保留進度提示' },
] as const

// The card thumbnails play only while hovered or keyboard-focused (a mouse click's
// focus does not keep them looping).
const motionHover = ref<MotionLevel | null>(null)
const motionFocus = ref<MotionLevel | null>(null)
const ambHover = ref(false)
const ambFocus = ref(false)

function isFocusVisible(e: FocusEvent): boolean {
  return e.target instanceof HTMLElement && e.target.matches(':focus-visible')
}

function onMotionFocus(e: FocusEvent, level: MotionLevel) {
  if (isFocusVisible(e)) motionFocus.value = level
}

const systemReducedMotion =
  typeof window.matchMedia === 'function' &&
  window.matchMedia('(prefers-reduced-motion: reduce)').matches

// Mirrors resolveMotion(): say why "完整" currently runs as "精簡".
const motionCapNote = computed(() => {
  if (draft.value.motionLevel !== 'full') return ''
  if (draft.value.theme === 'contrast') return '高對比主題會自動改用精簡動畫'
  if (systemReducedMotion) return 'Windows 已關閉「動畫效果」，目前以精簡動畫執行'
  if (graphicsCap.value === 'software') return '沒有偵測到 GPU 加速，目前以精簡動畫執行'
  if (graphicsCap.value === 'slow') return '畫面更新跟不上，這次執行改用精簡動畫'
  return ''
})

function pickMotion(level: MotionLevel) {
  draft.value.motionLevel = level
  previewMotion(level)
}

// Mirrors App.vue (ambienceEnabled + ambienceKind): say why the effects would not play.
const ambienceBlocker = computed(() => {
  if (draft.value.motionLevel !== 'full') return '需要「完整」動畫效果才會播放'
  if (draft.value.theme === 'contrast') return '高對比主題不顯示氛圍特效'
  if (systemReducedMotion) return 'Windows 已關閉「動畫效果」，目前不會播放'
  if (graphicsCap.value === 'software') return '沒有偵測到 GPU 加速，目前不會播放'
  if (graphicsCap.value === 'slow') return '畫面更新跟不上，這次執行不會播放'
  return ''
})

function toggleAmbience() {
  draft.value.ambientEffects = !draft.value.ambientEffects
  previewAmbience(draft.value.ambientEffects)
}

// Mirrors App.vue glassWanted: say why the glass would not show.
const glassBlocker = computed(() => {
  if (!glassSupported.value) return '需要 Windows 11 22H2 或更新版本'
  if (draft.value.theme === 'contrast') return '高對比主題維持不透明背景'
  return ''
})

function toggleGlass() {
  draft.value.glassBackdrop = !draft.value.glassBackdrop
  previewGlass(draft.value.glassBackdrop)
}

const zoomPresets = [80, 90, 100, 110, 125]

const darkSkins = computed(() => THEME_SKINS.filter((s) => !s.isLight))
const lightSkins = computed(() => THEME_SKINS.filter((s) => s.isLight))

function pickTheme(skinId: ThemeSkin) {
  draft.value.theme = skinId
  previewTheme(skinId)
}

function updateDraftZoom(nextZoom: number, commitPreview = true) {
  const clamped = Math.max(70, Math.min(150, Math.round(nextZoom)))
  draft.value.uiZoom = clamped
  if (commitPreview) {
    previewZoom(clamped, draft.value.scaleWindowWithZoom)
  }
}

function onZoomSliderInput(e: Event) {
  const val = Number((e.target as HTMLInputElement).value)
  // Only update numeric readout while dragging so the window/slider never jumps under the cursor
  if (!Number.isNaN(val)) updateDraftZoom(val, false)
}

function onZoomSliderCommit(e: Event) {
  const val = Number((e.target as HTMLInputElement).value)
  if (!Number.isNaN(val)) updateDraftZoom(val, true)
}

function toggleScaleWindowWithZoom() {
  draft.value.scaleWindowWithZoom = !draft.value.scaleWindowWithZoom
  previewZoom(draft.value.uiZoom, draft.value.scaleWindowWithZoom)
}
</script>

<template>
  <div class="pane-body appearance-body">
    <div class="zoom-card">
      <div class="zoom-card-head">
        <div class="skin-section-head">
          <ZoomIn :size="13" />
          <span>介面縮放</span>
          <span class="skin-count">{{ draft.uiZoom }}%</span>
        </div>
        <button
          v-if="draft.uiZoom !== 100"
          type="button"
          class="zoom-reset-link"
          @click="updateDraftZoom(100)"
        >
          <RotateCcw :size="11" />
          <span>重設 100%</span>
        </button>
      </div>

      <div class="zoom-slider-row">
        <span class="zoom-bound">70%</span>
        <input
          type="range"
          class="zoom-slider"
          min="70"
          max="150"
          step="5"
          :value="draft.uiZoom"
          @input="onZoomSliderInput"
          @change="onZoomSliderCommit"
        />
        <span class="zoom-bound">150%</span>
      </div>

      <div class="zoom-presets">
        <button
          v-for="pct in zoomPresets"
          :key="pct"
          type="button"
          class="zoom-preset-btn"
          :class="{ active: draft.uiZoom === pct }"
          @click="updateDraftZoom(pct)"
        >
          {{ pct }}%
        </button>
      </div>

      <div class="zoom-toggle-row" @click="toggleScaleWindowWithZoom">
        <div>
          <div class="toggle-title">視窗隨縮放等比調整尺寸</div>
          <div class="toggle-desc">
            縮放時以視窗中心等比調整大小，並自動限制在目前螢幕工作區內
          </div>
        </div>
        <button
          type="button"
          class="switch"
          :class="{ on: draft.scaleWindowWithZoom }"
          role="switch"
          :aria-checked="draft.scaleWindowWithZoom"
        >
          <span class="switch-thumb" />
        </button>
      </div>
    </div>

    <div class="skin-section">
      <div class="section-head-row">
        <div class="skin-section-head">
          <Sparkles :size="13" />
          <span>動畫效果</span>
        </div>
        <span class="section-hint">移到卡片上預覽</span>
      </div>
      <div class="mode-grid">
        <button
          v-for="opt in motionOptions"
          :key="opt.value"
          type="button"
          class="mode-card has-preview"
          :class="{ active: draft.motionLevel === opt.value }"
          :aria-pressed="draft.motionLevel === opt.value"
          @click="pickMotion(opt.value)"
          @mouseenter="motionHover = opt.value"
          @mouseleave="motionHover = null"
          @focus="onMotionFocus($event, opt.value)"
          @blur="motionFocus = null"
        >
          <MotionPreview
            :level="opt.value"
            :playing="motionHover === opt.value || motionFocus === opt.value"
          />
          <div class="mode-card-body">
            <div class="mode-head">
              <component :is="opt.icon" :size="14" class="mode-icon" />
              <span class="mode-title">{{ opt.label }}</span>
            </div>
            <p>{{ opt.desc }}</p>
          </div>
        </button>
      </div>
      <p v-if="motionCapNote" class="toggle-desc">{{ motionCapNote }}</p>
    </div>

    <div class="skin-section">
      <div class="skin-section-head">
        <Layers :size="13" />
        <span>背景效果</span>
      </div>
      <div class="fx-grid">
        <div
          class="fx-card"
          :class="{ on: draft.ambientEffects, muted: Boolean(ambienceBlocker) }"
          @click="toggleAmbience"
          @mouseenter="ambHover = true"
          @mouseleave="ambHover = false"
          @focusin="ambFocus = isFocusVisible($event)"
          @focusout="ambFocus = false"
        >
          <div class="amb-thumb" aria-hidden="true">
            <ThemeAmbience :skin="draft.theme" :active="ambHover || ambFocus" preview />
            <span class="amb-ui"><i /><i /></span>
          </div>
          <div class="fx-body">
            <div class="fx-head">
              <span class="toggle-title">主題氛圍特效</span>
              <button
                type="button"
                class="switch"
                :class="{ on: draft.ambientEffects }"
                role="switch"
                :aria-checked="draft.ambientEffects"
                aria-label="主題氛圍特效"
              >
                <span class="switch-thumb" />
              </button>
            </div>
            <div class="toggle-desc">
              {{ ambienceBlocker || '依主題飄落櫻花、閃爍星空或流動極光；收起視窗即停止' }}
            </div>
          </div>
        </div>

        <div
          class="fx-card"
          :class="{ on: draft.glassBackdrop, muted: Boolean(glassBlocker) }"
          title="只在視窗使用中顯示"
          @click="toggleGlass"
        >
          <GlassPreview :on="draft.glassBackdrop && !glassBlocker" />
          <div class="fx-body">
            <div class="fx-head">
              <span class="toggle-title">毛玻璃背景</span>
              <button
                type="button"
                class="switch"
                :class="{ on: draft.glassBackdrop }"
                role="switch"
                :aria-checked="draft.glassBackdrop"
                aria-label="毛玻璃背景"
              >
                <span class="switch-thumb" />
              </button>
            </div>
            <div class="toggle-desc">
              {{ glassBlocker || '透出桌面色彩，卡片維持不透明；文字邊緣略柔和' }}
            </div>
          </div>
        </div>
      </div>
    </div>

    <div class="skin-section">
      <div class="skin-section-head">
        <Moon :size="13" />
        <span>暗色系</span>
        <span class="skin-count">{{ darkSkins.length }}</span>
      </div>
      <div class="skin-grid">
        <ThemeSkinCard
          v-for="skin in darkSkins"
          :key="skin.id"
          :skin="skin"
          :selected="draft.theme === skin.id"
          @pick="pickTheme(skin.id)"
        />
      </div>
    </div>

    <div class="skin-section">
      <div class="skin-section-head">
        <Sun :size="13" />
        <span>亮色系</span>
        <span class="skin-count">{{ lightSkins.length }}</span>
      </div>
      <div class="skin-grid">
        <ThemeSkinCard
          v-for="skin in lightSkins"
          :key="skin.id"
          :skin="skin"
          :selected="draft.theme === skin.id"
          @pick="pickTheme(skin.id)"
        />
      </div>
    </div>
  </div>
</template>
