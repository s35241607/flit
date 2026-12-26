<script setup lang="ts">
import { computed, onMounted, onUnmounted, ref } from 'vue'
import { callApi } from '../../utils/bridge'
import type { FineTextStatus, TextModel } from '../../types'

// Alt+Q reads text with Windows' own recognition, one engine per language: say which of
// the languages is not installed. Asked each time the pane opens (it may just have been).
const missingLanguages = ref<string[] | null>(null)
onMounted(async () => {
  missingLanguages.value = await callApi('missing_text_languages')
})

// 加強文字辨識: applied at once, not with 儲存. Asked again only while something is going on
// (a download goes on when the pane is closed).
const fineText = ref<FineTextStatus | null>(null)
let fineTextTimer: number | undefined
function showFineText(status: FineTextStatus | null) {
  window.clearTimeout(fineTextTimer)
  if (status) fineText.value = status
  if (fineText.value?.step && !paneClosed) {
    fineTextTimer = window.setTimeout(async () => showFineText(await callApi('fine_text_status')), 400)
  }
}
let paneClosed = false
onMounted(async () => showFineText(await callApi('fine_text_status')))
onUnmounted(() => {
  paneClosed = true
  window.clearTimeout(fineTextTimer)
})
const megabytes = (bytes: number) => Math.round(bytes / 1e6)
type FineModel = Exclude<TextModel, 'windows'>
const fineModels: { name: FineModel; title: string; what: string }[] = [
  { name: 'small', title: '加強文字辨識（PP-OCRv6）', what: '小字、藝術字和整頁文字更準，文字多時要幾秒' },
  { name: 'medium', title: '高精度（PP-OCRv6 medium）', what: '沒把握的行再用大模型重讀，模糊、歪斜的字更準' },
]
const has = (name: FineModel) => !!fineText.value?.installed.includes(name)
const working = (name: FineModel) => !!fineText.value?.step && fineText.value.target === name
function noteOf(m: (typeof fineModels)[number]) {
  const s = fineText.value
  if (!s) return ''
  if (s.error && s.target === m.name) return s.error
  if (working(m.name)) {
    return s.step === 'download' ? `下載中：${megabytes(s.done)} / ${megabytes(s.total)} MB` : '檢查與安裝中…'
  }
  if (!s.supported) return '這台電腦不支援'
  return has(m.name) ? m.what : `${m.what}。下載 ${megabytes(s.sizes[m.name])} MB，在本機辨識`
}
const buttonOf = (name: FineModel) =>
  working(name) ? '取消' : has(name) ? '移除' : fineText.value?.error && fineText.value.target === name ? '重試' : '下載'
// One download at a time; the larger model needs the small one, which then stays.
const waits = (name: FineModel) => {
  const s = fineText.value
  return !s?.supported || s.step === 'install' || (!!s.step && !working(name)) || (name === 'small' && has('medium'))
}
// A model that is not there leaves the reading to the next one down: show what really reads.
const reads = computed<TextModel>(() => {
  const chosen = fineText.value?.chosen
  if (chosen === 'medium' && has('medium')) return 'medium'
  return chosen !== 'windows' && has('small') ? 'small' : 'windows'
})
async function choose(name: TextModel) {
  showFineText(await callApi('choose_text_model', name))
}
async function press(name: FineModel) {
  if (working(name)) showFineText(await callApi('cancel_fine_text'))
  else showFineText(await callApi(has(name) ? 'remove_fine_text' : 'install_fine_text', name))
}
</script>

<template>
  <div class="part-body">
    <div class="set-title">文字辨識模型</div>
    <div class="set-card" role="radiogroup" aria-label="文字辨識模型" data-set="fineText">
      <label class="set-row fine press">
        <input type="radio" name="text-model" class="model-radio" :checked="reads === 'windows'" @change="choose('windows')" />
        <div class="set-text">
          <div class="toggle-title">Windows 內建</div>
          <div class="toggle-desc">最快，不用下載；小字和藝術字較容易漏</div>
        </div>
      </label>
      <div v-for="m in fineModels" :key="m.name" class="set-row fine">
        <label class="model-pick" :class="{ off: !has(m.name) }">
          <input type="radio" name="text-model" class="model-radio" :checked="reads === m.name" :disabled="!has(m.name)" @change="choose(m.name)" />
          <div class="set-text">
            <div class="toggle-title">{{ m.title }}</div>
            <div class="toggle-desc" :class="{ 'hint-error': fineText?.error && fineText.target === m.name }" role="status">{{ noteOf(m) }}</div>
          </div>
        </label>
        <button type="button" class="btn-secondary api-clear-btn set-btn" :disabled="waits(m.name)" :title="m.name === 'small' && has('medium') ? '高精度也要用到，請先移除高精度' : undefined" @click="press(m.name)">{{ buttonOf(m.name) }}</button>
      </div>
    </div>
    <div class="set-card">
      <div class="set-row" data-set="languages">
        <div class="set-text">
          <div class="toggle-title">文字辨識語言</div>
          <div v-if="missingLanguages?.length && reads === 'windows'" class="toggle-desc">缺少{{ missingLanguages.join('、') }}，到 Windows 設定的「語言與地區」新增</div>
        </div>
        <span class="set-value">繁中、簡中、英文、日文</span>
      </div>
    </div>
  </div>
</template>

<style scoped>
.set-btn:disabled { opacity: 0.45; cursor: default; }
.model-pick { display: flex; align-items: center; gap: 10px; flex: 1; min-width: 0; cursor: pointer; }
.model-pick.off { cursor: default; }
.model-radio { appearance: none; flex-shrink: 0; width: 15px; height: 15px; margin: 0; box-sizing: border-box; border: 1.5px solid var(--text-secondary); border-radius: 50%; background: transparent; cursor: inherit; }
.model-radio:checked { border: 4.5px solid var(--skin-accent); }
.model-radio:disabled { opacity: 0.45; }
.model-radio:focus-visible { outline: 2px solid var(--skin-accent); outline-offset: 2px; }
</style>
