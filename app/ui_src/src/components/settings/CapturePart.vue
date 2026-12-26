<script setup lang="ts">
import { computed, onMounted, onUnmounted, ref } from 'vue'
import { callApi } from '../../utils/bridge'
import type { FineTextStatus } from '../../types'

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
  if (s.installed) return '已安裝'
  return `藝術字和小字更準。下載 ${megabytes(s.total)} MB，在本機辨識`
})
const fineTextButton = computed(() => {
  const s = fineText.value
  return s?.step ? '取消' : s?.installed ? '移除' : s?.error ? '重試' : '下載'
})
async function pressFineText() {
  const s = fineText.value
  if (!s) return
  showFineText(await callApi(s.step ? 'cancel_fine_text' : s.installed ? 'remove_fine_text' : 'install_fine_text'))
}
</script>

<template>
  <div class="part-body">
    <div class="set-card">
      <div class="set-row fine" data-set="fineText">
        <div class="set-text">
          <div class="toggle-title">加強文字辨識</div>
          <div class="toggle-desc" :class="{ 'hint-error': fineText?.error }" role="status">{{ fineTextNote }}</div>
        </div>
        <button type="button" class="btn-secondary api-clear-btn set-btn" :disabled="!fineText?.supported || fineText.step === 'install'" @click="pressFineText">{{ fineTextButton }}</button>
      </div>
      <div class="set-row" data-set="languages">
        <div class="set-text">
          <div class="toggle-title">文字辨識語言</div>
          <div v-if="missingLanguages?.length && !fineText?.installed" class="toggle-desc">缺少{{ missingLanguages.join('、') }}，到 Windows 設定的「語言與地區」新增</div>
        </div>
        <span class="set-value">繁中、簡中、英文、日文</span>
      </div>
    </div>
  </div>
</template>
