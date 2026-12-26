<script setup lang="ts">
/**
 * Optional background mood per theme (Settings → 外觀 → 動畫與背景), drawn
 * behind every surface. Budget (DESIGN.md "Motion"): only transform / opacity animate,
 * soft edges come from gradients (no filter / backdrop-filter), large areas stay at or
 * below 0.25 opacity, and nothing runs while the window is hidden (html[data-paused])
 * or in the background (`active` false). App.vue mounts it only at full motion.
 */
import { computed } from 'vue'
import type { ThemeSkin } from '../types'
import { ambienceKind } from '../utils/motion'

const props = defineProps<{
  skin: ThemeSkin
  /** false while Flit is not the foreground window: every effect holds still. */
  active: boolean
  /** Settings thumbnail (AppearancePane): the same scene, faster and a little stronger
   *  so a glance at a small box shows it. */
  preview?: boolean
}>()

const kind = computed(() => ambienceKind(props.skin))
// Petals and stars take their timing from the arrays below; the thumbnail runs them faster.
const tempo = computed(() => (props.preview ? 0.32 : 1))

// Fixed positions (no randomness): the scene looks the same on every show. Negative
// delays start each element part-way through its cycle instead of all at once.
const PETALS = [
  { left: 7, size: 9, fall: 15, sway: 4.2, delay: -2 },
  { left: 20, size: 7, fall: 17, sway: 3.6, delay: -9 },
  { left: 34, size: 10, fall: 13, sway: 4.8, delay: -5 },
  { left: 51, size: 8, fall: 18, sway: 3.9, delay: -12 },
  { left: 65, size: 9, fall: 14, sway: 4.4, delay: -7 },
  { left: 79, size: 7, fall: 16, sway: 3.3, delay: -1 },
  { left: 92, size: 8, fall: 12, sway: 4.6, delay: -10 },
]

const STARS = [
  { left: 11, top: 16, dur: 4.2, delay: -1.1 },
  { left: 27, top: 38, dur: 5.6, delay: -3.4 },
  { left: 45, top: 10, dur: 3.8, delay: -0.6 },
  { left: 62, top: 30, dur: 6.1, delay: -2.2 },
  { left: 78, top: 8, dur: 4.9, delay: -4 },
  { left: 90, top: 24, dur: 5.2, delay: -1.8 },
]
</script>

<template>
  <div
    v-if="kind"
    class="theme-ambience"
    :class="[`kind-${kind}`, { idle: !active, preview }]"
    aria-hidden="true"
  >
    <template v-if="kind === 'aurora'">
      <span class="amb-blob b1" />
      <span class="amb-blob b2" />
      <span class="amb-blob b3" />
    </template>

    <template v-else-if="kind === 'petals'">
      <span
        v-for="(p, i) in PETALS"
        :key="i"
        class="amb-petal-track"
        :style="{
          left: `${p.left}%`,
          animationDuration: `${p.fall * tempo}s`,
          animationDelay: `${p.delay * tempo}s`,
        }"
      >
        <span
          class="amb-petal"
          :style="{
            width: `${p.size}px`,
            height: `${p.size}px`,
            animationDuration: `${p.sway * tempo}s`,
            animationDelay: `${p.delay * tempo}s`,
          }"
        />
      </span>
    </template>

    <template v-else-if="kind === 'stars'">
      <span
        v-for="(s, i) in STARS"
        :key="i"
        class="amb-star"
        :style="{
          left: `${s.left}%`,
          top: `${s.top}%`,
          animationDuration: `${s.dur * tempo}s`,
          animationDelay: `${s.delay * tempo}s`,
        }"
      />
    </template>

    <template v-else-if="kind === 'scanlines' || kind === 'neon'">
      <span class="amb-scan" />
      <span v-if="kind === 'scanlines'" class="amb-band" />
      <span v-else class="amb-neon" />
    </template>

    <span v-else class="amb-breathe" />
  </div>
</template>

<style scoped>
.theme-ambience {
  position: absolute;
  inset: 0;
  z-index: 0;
  overflow: hidden;
  pointer-events: none;
  contain: strict;
}

/* In the background (pinned on top while you work elsewhere) the scene holds still:
   no frames are produced for it. */
.theme-ambience.idle * {
  animation-play-state: paused;
}

/* Aurora: three soft colour fields drifting across the top. */
.amb-blob {
  position: absolute;
  top: -90px;
  width: 62%;
  height: 240px;
  border-radius: 50%;
  opacity: 0.22;
  animation: ambDrift 30s ease-in-out infinite alternate;
}

.amb-blob.b1 {
  left: -12%;
  background: radial-gradient(closest-side, var(--skin-accent), transparent);
}

.amb-blob.b2 {
  left: 22%;
  top: -110px;
  background: radial-gradient(closest-side, var(--skin-accent-2), transparent);
  animation-duration: 36s;
  animation-delay: -12s;
  animation-direction: alternate-reverse;
}

.amb-blob.b3 {
  right: -14%;
  background: radial-gradient(
    closest-side,
    color-mix(in srgb, var(--skin-accent) 55%, var(--skin-accent-2)),
    transparent
  );
  animation-duration: 42s;
  animation-delay: -20s;
}

@keyframes ambDrift {
  0% {
    transform: translate3d(0, 0, 0) scale(1);
  }
  50% {
    transform: translate3d(8%, 18px, 0) scale(1.12);
  }
  100% {
    transform: translate3d(-6%, 6px, 0) scale(0.94);
  }
}

/* Petals: each track is as tall as the window, so translateY(100%) is one full fall
   whatever the window size or UI zoom; the petal itself sways and turns. */
.amb-petal-track {
  position: absolute;
  top: 0;
  width: 14px;
  height: 100%;
  animation-name: ambFall;
  animation-timing-function: linear;
  animation-iteration-count: infinite;
}

.amb-petal {
  position: absolute;
  top: -18px;
  left: 0;
  border-radius: 80% 0 80% 0;
  background: linear-gradient(135deg, var(--skin-accent-2), var(--skin-accent));
  opacity: 0.24;
  animation-name: ambSway;
  animation-timing-function: ease-in-out;
  animation-iteration-count: infinite;
  animation-direction: alternate;
}

@keyframes ambFall {
  from {
    transform: translate3d(0, 0, 0);
  }
  to {
    transform: translate3d(26px, calc(100% + 24px), 0);
  }
}

@keyframes ambSway {
  from {
    transform: translateX(-6px) rotate(-25deg);
  }
  to {
    transform: translateX(8px) rotate(35deg);
  }
}

/* Stars: point lights, so they may reach 0.45 where large areas stay at 0.25. */
.amb-star {
  position: absolute;
  width: 2px;
  height: 2px;
  border-radius: 50%;
  background: var(--text-primary);
  box-shadow: 0 0 4px 1px color-mix(in srgb, var(--skin-accent) 60%, transparent);
  opacity: 0.08;
  animation-name: ambTwinkle;
  animation-timing-function: ease-in-out;
  animation-iteration-count: infinite;
}

@keyframes ambTwinkle {
  0%,
  100% {
    opacity: 0.08;
    transform: scale(0.8);
  }
  50% {
    opacity: 0.45;
    transform: scale(1.15);
  }
}

/* Terminal / cyberpunk: still CRT lines plus one moving element each. */
.amb-scan {
  position: absolute;
  inset: 0;
  background: repeating-linear-gradient(
    to bottom,
    transparent 0 2px,
    color-mix(in srgb, var(--skin-accent) 5%, transparent) 2px 3px
  );
}

.kind-neon .amb-scan {
  background: repeating-linear-gradient(
    to bottom,
    transparent 0 2px,
    color-mix(in srgb, var(--skin-accent) 3.5%, transparent) 2px 3px
  );
}

/* A refresh band sweeping down: 18% tall, so 556% of its own height is the window. */
.amb-band {
  position: absolute;
  top: 0;
  left: 0;
  right: 0;
  height: 18%;
  background: linear-gradient(
    to bottom,
    transparent,
    color-mix(in srgb, var(--skin-accent) 9%, transparent),
    transparent
  );
  animation: ambSweep 8s linear infinite;
}

@keyframes ambSweep {
  from {
    transform: translate3d(0, -100%, 0);
  }
  to {
    transform: translate3d(0, 556%, 0);
  }
}

/* Neon: the top glow now and then stutters like a failing tube. */
.amb-neon {
  position: absolute;
  top: 0;
  left: 0;
  right: 0;
  height: 150px;
  background: var(--skin-glow);
  opacity: 0.55;
  animation: ambFlicker 7s linear infinite;
}

@keyframes ambFlicker {
  0%,
  89%,
  100% {
    opacity: 0.55;
  }
  90% {
    opacity: 0.12;
  }
  91% {
    opacity: 0.5;
  }
  93% {
    opacity: 0.18;
  }
  95% {
    opacity: 0.55;
  }
}

/* Every other theme: its top glow slowly breathes. */
.amb-breathe {
  position: absolute;
  top: 0;
  left: 0;
  right: 0;
  height: 160px;
  background: var(--skin-glow);
  transform-origin: 50% 0;
  opacity: 0;
  animation: ambBreathe 12s ease-in-out infinite;
}

@keyframes ambBreathe {
  0%,
  100% {
    opacity: 0;
    transform: scaleY(0.9);
  }
  50% {
    opacity: 0.5;
    transform: scaleY(1.15);
  }
}

/* Settings thumbnail: about three times faster, and the faint layers a little
   stronger, so a 56px box shows the effect. The negative delays make the still
   frame (not playing) a representative one instead of an empty first frame. */
.preview .amb-blob {
  opacity: 0.34;
  animation-duration: 9s;
}

.preview .amb-blob.b2 {
  animation-duration: 11s;
  animation-delay: -4s;
}

.preview .amb-blob.b3 {
  animation-duration: 13s;
  animation-delay: -7s;
}

.preview .amb-petal {
  opacity: 0.4;
}

.preview .amb-band {
  background: linear-gradient(
    to bottom,
    transparent,
    color-mix(in srgb, var(--skin-accent) 24%, transparent),
    transparent
  );
  animation-duration: 2.6s;
  animation-delay: -1.1s;
}

.preview .amb-scan {
  background: repeating-linear-gradient(
    to bottom,
    transparent 0 2px,
    color-mix(in srgb, var(--skin-accent) 12%, transparent) 2px 3px
  );
}

.preview .amb-neon {
  animation-duration: 3s;
  animation-delay: -2.6s;
}

.preview .amb-breathe {
  animation-duration: 4s;
  animation-delay: -2s;
}
</style>
