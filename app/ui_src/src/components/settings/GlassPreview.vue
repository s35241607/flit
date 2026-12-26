<script setup lang="ts">
/**
 * Thumbnail for the glass setting (Settings → 外觀 → 動畫與背景): a small window
 * over a colourful desktop. With `on` its background lets the desktop through,
 * blurred, while its card stays opaque, as in the app (DESIGN.md "Glass"). Nothing
 * here animates except the one fade when the switch flips.
 */
defineProps<{ on: boolean }>()
</script>

<template>
  <div class="gp" :class="{ on }" aria-hidden="true">
    <span class="gp-win">
      <span class="gp-frost" />
      <span class="gp-solid" />
      <span class="gp-bar">
        <i />
        <i />
        <i />
      </span>
      <span class="gp-card">
        <i />
        <i class="short" />
      </span>
    </span>
  </div>
</template>

<style scoped>
/* The "desktop" behind the window: theme colours, so it suits every skin. */
.gp {
  position: relative;
  height: 56px;
  overflow: hidden;
  border-bottom: 1px solid var(--border-subtle);
  pointer-events: none;
  background:
    radial-gradient(34% 80% at 16% 72%, color-mix(in srgb, var(--skin-accent) 85%, transparent), transparent),
    radial-gradient(30% 70% at 52% 18%, color-mix(in srgb, var(--warning) 80%, transparent), transparent),
    radial-gradient(34% 80% at 86% 66%, color-mix(in srgb, var(--success) 80%, transparent), transparent),
    var(--bg-elevated);
}

.gp-win {
  position: absolute;
  top: 9px;
  left: 14%;
  right: 14%;
  bottom: -6px;
  border-radius: 7px 7px 0 0;
  border: 1px solid var(--border-strong);
  overflow: hidden;
}

/* Static blur of the thumbnail's own backdrop: nothing behind it moves. */
.gp-frost {
  position: absolute;
  inset: 0;
  background: color-mix(in srgb, var(--bg-root) 62%, transparent);
  backdrop-filter: blur(5px);
}

.gp-solid {
  position: absolute;
  inset: 0;
  background: var(--bg-root);
  transition: opacity var(--dur-slow) ease;
}

.gp.on .gp-solid {
  opacity: 0;
}

.gp-bar {
  position: relative;
  display: flex;
  gap: 3px;
  padding: 5px 6px 0;
}

.gp-bar i {
  width: 5px;
  height: 5px;
  border-radius: 50%;
  background: color-mix(in srgb, var(--text-muted) 70%, transparent);
}

/* Cards stay opaque with glass on (legibility). */
.gp-card {
  position: absolute;
  left: 10%;
  right: 10%;
  top: 17px;
  height: 22px;
  border-radius: 5px;
  background: var(--bg-surface);
  border: 1px solid var(--border-subtle);
}

.gp-card i {
  display: block;
  height: 3px;
  margin: 6px 7px 0;
  border-radius: 2px;
  background: color-mix(in srgb, var(--text-muted) 60%, transparent);
}

.gp-card i.short {
  width: 40%;
  margin-top: 4px;
}
</style>
