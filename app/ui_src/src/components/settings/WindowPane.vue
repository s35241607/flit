<script setup lang="ts">
import SetSwitch from './SetSwitch.vue'
import { useSettingsContext } from './context'
const { draft } = useSettingsContext()
</script>
<template>
  <div class="pane-body">
    <div class="set-group">
      <div class="set-title">顯示</div>
      <div class="set-card">
        <SetSwitch v-model="draft.alwaysOnTop" data-set="alwaysOnTop" label="永遠置頂" />
        <SetSwitch v-model="draft.hideOnBlur" data-set="hideOnBlur" label="點到視窗外時收起" :muted="draft.alwaysOnTop" :note="draft.alwaysOnTop ? '已永遠置頂，不會收起' : ''" />
        <SetSwitch v-model="draft.hideAfterCopy" data-set="hideAfterCopy" label="複製回覆後收起"><kbd class="set-key">Ctrl + Shift + C</kbd></SetSwitch>
      </div>
    </div>
    <div class="set-group">
      <div class="set-title">通知與啟動</div>
      <div class="set-card">
        <SetSwitch v-model="draft.notifyWhenDone" data-set="notifyWhenDone" label="回覆完成時通知" />
        <SetSwitch v-model="draft.launchAtLogin" data-set="launchAtLogin" label="開機時啟動" />
      </div>
    </div>
  </div>
</template>
