<script setup lang="ts">
/**
 * Thumbnail of one motion level (Settings → 外觀與縮放 → 動畫效果): a tab highlight that
 * moves, a popover that opens and closes, and a composer whose reply is generating.
 * It holds a still frame until `playing` (card hovered or keyboard-focused), so the
 * page runs nothing on its own. The still frame already hints at the level: a motion
 * trail and a light on the border (full), a fading copy (reduced), a plain jump (off).
 * The demo loops play at any `data-motion`: they show a level, they are not the UI's.
 */
import type { MotionLevel } from '../../types'

defineProps<{ level: MotionLevel; playing: boolean }>()
</script>

<template>
  <div class="mp" :class="[`mp-${level}`, { playing }]" aria-hidden="true">
    <span class="mp-tabs">
      <span class="mp-ghost" />
      <span class="mp-ind" />
      <span class="mp-tab" />
      <span class="mp-tab" />
      <span class="mp-tab" />
    </span>
    <span class="mp-pop">
      <i />
      <i class="short" />
    </span>
    <span class="mp-composer">
      <span class="mp-flow" />
      <i />
      <span class="mp-send" />
    </span>
  </div>
</template>

<style scoped>
.mp {
  position: relative;
  height: 56px;
  overflow: hidden;
  background: var(--bg-root);
  border-bottom: 1px solid var(--border-subtle);
  pointer-events: none;
}

.mp::before {
  content: '';
  position: absolute;
  inset: 0;
  background: var(--skin-glow);
}

/* Three tabs; the highlight is one slot wide, so translateX(100%) moves it one tab. */
.mp-tabs {
  position: absolute;
  top: 7px;
  left: 6%;
  width: 54%;
  height: 14px;
  display: flex;
}

.mp-tab {
  position: relative;
  flex: 1;
  margin: 3px 4px;
  border-radius: 4px;
  background: color-mix(in srgb, var(--text-muted) 45%, transparent);
}

.mp-ind,
.mp-ghost {
  position: absolute;
  top: 0;
  left: 0;
  width: calc(100% / 3);
  height: 100%;
  border-radius: 6px;
  background: var(--skin-accent-soft);
  border: 1px solid color-mix(in srgb, var(--skin-accent) 60%, transparent);
}

/* Still frame: the second tab is active. */
.mp-ind {
  transform: translateX(100%);
}

.mp-ghost {
  display: none;
}

.mp-pop {
  position: absolute;
  top: 5px;
  right: 6%;
  width: 28%;
  height: 25px;
  border-radius: 5px;
  background: var(--bg-popover);
  border: 1px solid var(--border-strong);
  transform-origin: top right;
}

.mp-pop i,
.mp-composer i {
  display: block;
  height: 3px;
  border-radius: 2px;
  background: color-mix(in srgb, var(--text-muted) 60%, transparent);
}

.mp-pop i {
  margin: 6px 6px 0;
}

.mp-pop i.short {
  width: 45%;
  margin-top: 4px;
}

.mp-composer {
  position: absolute;
  left: 6%;
  right: 6%;
  bottom: 7px;
  height: 14px;
  border-radius: 5px;
  background: var(--bg-surface);
  border: 1px solid var(--border-strong);
  overflow: hidden;
}

.mp-composer i {
  position: absolute;
  left: 6px;
  top: 4px;
  width: 42%;
}

.mp-send {
  position: absolute;
  right: 3px;
  top: 2px;
  width: 8px;
  height: 8px;
  border-radius: 50%;
  background: var(--skin-accent);
}

/* The light that runs along the composer's border while a reply is generated. */
.mp-flow {
  display: none;
  position: absolute;
  top: 0;
  left: 0;
  width: 40%;
  height: 1.5px;
  background: linear-gradient(
    90deg,
    transparent,
    color-mix(in srgb, var(--skin-accent) 30%, transparent),
    var(--skin-accent),
    transparent
  );
  transform: translateX(90%);
}

/* ---- Still frames ---- */

/* Full: a trail behind the highlight, and the light on the border. */
.mp-full:not(.playing) .mp-ghost {
  display: block;
  top: 5px;
  left: calc(100% / 6);
  width: calc(100% / 3);
  height: 4px;
  border: none;
  border-radius: 2px;
  background: linear-gradient(
    90deg,
    transparent,
    color-mix(in srgb, var(--skin-accent) 45%, transparent)
  );
}

.mp-full .mp-flow {
  display: block;
}

/* Reduced: a fading copy where the highlight was; the popover mid-fade. */
.mp-reduced:not(.playing) .mp-ghost {
  display: block;
  opacity: 0.35;
}

.mp-reduced:not(.playing) .mp-pop {
  opacity: 0.6;
}

/* ---- Demo loops (2.8s) ---- */

.playing .mp-send {
  animation: mpPulse 1.4s ease-in-out infinite;
}

.mp-full.playing .mp-ind {
  animation: mpSlide 2.8s infinite;
}

.mp-full.playing .mp-pop {
  animation: mpPop 2.8s infinite;
}

.mp-full.playing .mp-flow {
  animation: mpFlow 1.4s linear infinite;
}

.mp-reduced.playing .mp-ind {
  animation: mpFade 2.8s linear infinite;
}

.mp-reduced.playing .mp-pop {
  animation: mpPopFade 2.8s linear infinite;
}

.mp-off.playing .mp-ind {
  animation: mpJump 2.8s step-end infinite;
}

.mp-off.playing .mp-pop {
  animation: mpPopJump 2.8s step-end infinite;
}

/* Springs past the next tab and settles, like the app's --spring (this cubic-bezier is
   the curve main.css falls back to where linear() easing is missing). */
@keyframes mpSlide {
  0%,
  12% {
    transform: translateX(0);
    animation-timing-function: cubic-bezier(0.34, 1.56, 0.64, 1);
  }
  30%,
  52% {
    transform: translateX(100%);
    animation-timing-function: cubic-bezier(0.34, 1.56, 0.64, 1);
  }
  70%,
  88% {
    transform: translateX(200%);
    animation-timing-function: cubic-bezier(0.22, 1, 0.36, 1);
  }
  100% {
    transform: translateX(0);
  }
}

@keyframes mpPop {
  0%,
  34% {
    opacity: 0;
    transform: translateY(-4px) scale(0.86);
    animation-timing-function: cubic-bezier(0.34, 1.56, 0.64, 1);
  }
  48%,
  84% {
    opacity: 1;
    transform: none;
    animation-timing-function: ease-in;
  }
  92%,
  100% {
    opacity: 0;
    transform: translateY(-3px) scale(0.96);
  }
}

@keyframes mpFlow {
  from {
    transform: translateX(-100%);
  }
  to {
    transform: translateX(250%);
  }
}

/* Fades out, moves while invisible, fades back in. */
@keyframes mpFade {
  0%,
  12% {
    transform: translateX(0);
    opacity: 1;
  }
  19% {
    transform: translateX(0);
    opacity: 0;
  }
  19.1% {
    transform: translateX(100%);
    opacity: 0;
  }
  26%,
  55% {
    transform: translateX(100%);
    opacity: 1;
  }
  62% {
    transform: translateX(100%);
    opacity: 0;
  }
  62.1% {
    transform: translateX(200%);
    opacity: 0;
  }
  69%,
  88% {
    transform: translateX(200%);
    opacity: 1;
  }
  94% {
    transform: translateX(200%);
    opacity: 0;
  }
  94.1% {
    transform: translateX(0);
    opacity: 0;
  }
  100% {
    transform: translateX(0);
    opacity: 1;
  }
}

@keyframes mpPopFade {
  0%,
  34% {
    opacity: 0;
  }
  44%,
  84% {
    opacity: 1;
  }
  92%,
  100% {
    opacity: 0;
  }
}

/* step-end: every change lands at once. */
@keyframes mpJump {
  0% {
    transform: translateX(0);
  }
  19% {
    transform: translateX(100%);
  }
  62% {
    transform: translateX(200%);
  }
  94%,
  100% {
    transform: translateX(0);
  }
}

@keyframes mpPopJump {
  0% {
    opacity: 0;
  }
  38% {
    opacity: 1;
  }
  88%,
  100% {
    opacity: 0;
  }
}

/* The generating indicator: it runs at every level in the app too. */
@keyframes mpPulse {
  50% {
    opacity: 0.4;
  }
}
</style>
