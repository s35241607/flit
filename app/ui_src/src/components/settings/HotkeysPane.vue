<script setup lang="ts">
import HotkeyRecorder from '../HotkeyRecorder.vue'
import { useSettingsContext } from './context'
const { draft, hotkeyError, translateHotkeyError, switchHotkeyError, captureHotkeyError } = useSettingsContext()
</script>
<template>
  <div class="pane-body">
    <div class="set-group">
      <div class="set-title">在任何程式都能用</div>
      <div class="set-card">
        <div class="set-row" data-set="hotkey">
          <div class="set-text"><div class="toggle-title">顯示或隱藏 Flit</div><small v-if="hotkeyError" class="hint-error">{{ hotkeyError }}</small></div>
          <div class="set-control"><HotkeyRecorder v-model="draft.hotkey" /></div>
        </div>
        <div class="set-row" data-set="translateHotkey">
          <div class="set-text"><div class="toggle-title">反白動作</div><small v-if="translateHotkeyError" class="hint-error">{{ translateHotkeyError }}</small></div>
          <div class="set-control"><HotkeyRecorder v-model="draft.translateHotkey" :allow-empty="true" /></div>
        </div>
        <div class="set-row" data-set="captureHotkey">
          <div class="set-text"><div class="toggle-title">框選畫面</div><small v-if="captureHotkeyError" class="hint-error">{{ captureHotkeyError }}</small></div>
          <div class="set-control"><HotkeyRecorder v-model="draft.captureHotkey" :allow-empty="true" /></div>
        </div>
        <div class="set-row" data-set="switchHotkey">
          <div class="set-text"><div class="toggle-title">切換視窗</div><small v-if="switchHotkeyError" class="hint-error">{{ switchHotkeyError }}</small></div>
          <div class="set-control"><HotkeyRecorder v-model="draft.switchHotkey" :allow-empty="true" /></div>
        </div>
      </div>
    </div>
  </div>
</template>
