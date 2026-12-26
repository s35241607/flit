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
const fineTextNote = computed(() => {
  const s = fineText.value
  if (!s) return ''
  if (s.error) return s.error
  if (s.step === 'download') return `下載中：${megabytes(s.done)} / ${megabytes(s.total)} MB`
  if (s.step === 'install') return '檢查與安裝中…'
  if (!s.supported) return '這台電腦不支援'
  const what = '小字、藝術字和整頁文字更準，文字多時要幾秒'
  return s.installed ? what : `${what}。下載 ${megabytes(s.total)} MB，在本機辨識`
})
const fineTextButton = computed(() => {
  const s = fineText.value
  return s?.step ? '取消' : s?.installed ? '移除' : s?.error ? '重試' : '下載'
})
// A model that is not there leaves the reading to Windows: show what really reads.
const reads = computed<TextModel>(() =>
  fineText.value?.installed && fineText.value.chosen === 'small' ? 'small' : 'windows'
)
async function choose(name: TextModel) {
  showFineText(await callApi('choose_text_model', name))
}
async function pressFineText() {
  const s = fineText.value
  if (!s) return
  showFineText(await callApi(s.step ? 'cancel_fine_text' : s.installed ? 'remove_fine_text' : 'install_fine_text'))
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
      <div class="set-row fine">
        <label class="model-pick" :class="{ off: !fineText?.installed }">
          <input type="radio" name="text-model" class="model-radio" :checked="reads === 'small'" :disabled="!fineText?.installed" @change="choose('small')" />
          <div class="set-text">
            <div class="toggle-title">加強文字辨識（PP-OCRv6）</div>
            <div class="toggle-desc" :class="{ 'hint-error': fineText?.error }" role="status">{{ fineTextNote }}</div>
          </div>
        </label>
        <button type="button" class="btn-secondary api-clear-btn set-btn" :disabled="!fineText?.supported || fineText.step === 'install'" @click="pressFineText">{{ fineTextButton }}</button>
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
.model-pick { display: flex; align-items: center; gap: 10px; flex: 1; min-width: 0; cursor: pointer; }
.model-pick.off { cursor: default; }
.model-radio { appearance: none; flex-shrink: 0; width: 15px; height: 15px; margin: 0; box-sizing: border-box; border: 1.5px solid var(--text-secondary); border-radius: 50%; background: transparent; cursor: inherit; }
.model-radio:checked { border: 4.5px solid var(--skin-accent); }
.model-radio:disabled { opacity: 0.45; }
.model-radio:focus-visible { outline: 2px solid var(--skin-accent); outline-offset: 2px; }
</style>
