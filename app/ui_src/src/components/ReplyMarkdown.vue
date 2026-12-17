<script setup lang="ts">
import { computed, onMounted, onUnmounted, ref, watch } from 'vue'
import { renderMarkdownBlocks } from '../utils/markdown'
import { INK_SETTLE_MS, inkRendered, nextInkRuns, unwrapInk, type InkRun } from '../utils/motion'
import { stripStreamingTags } from '../utils/translationParser'

/** One run of a reply's text: MessageBubble splits a reply where it searched or used a
 *  tool (utils/replySteps.ts) and shows each run with one of these. */
const props = defineProps<{
  text: string
  /** This run is the reply's end and the reply is still streaming. */
  streaming: boolean
}>()

function fullMotion(): boolean {
  return document.documentElement.dataset.motion === 'full'
}

const renderedBlocks = computed<string[]>(() => {
  const raw = props.streaming ? stripStreamingTags(props.text) : props.text
  return renderMarkdownBlocks(raw, props.streaming)
})

// The markdown body is patched by top-level block (utils/markdown.ts): the blocks from
// the first one that changed are replaced, the ones before stay. A streaming reply then
// lays out its last block at each step instead of all of it; re-rendering the whole
// reply cost ~30 ms a step at 11K characters on a fast PC, and grew with the reply.
const markdownRef = ref<HTMLElement | null>(null)
let patchedRoot: HTMLElement | null = null
let shownBlocks: string[] = []
let blockNodes: ChildNode[][] = []
let blockTexts: string[] = []
let blockChars: number[] = []

/** Show `blocks` in `root`; returns where the replaced part starts (offset and first DOM node). */
function patchMarkdown(root: HTMLElement, blocks: string[]): { from: number; startNode: Node | null } {
  if (root !== patchedRoot) {
    root.textContent = ''
    patchedRoot = root
    shownBlocks = []
    blockNodes = []
    blockTexts = []
    blockChars = []
  }
  let same = 0
  while (same < shownBlocks.length && same < blocks.length && shownBlocks[same] === blocks[same]) same++
  for (let k = same; k < blockNodes.length; k++) for (const node of blockNodes[k]) node.remove()
  blockNodes.length = same
  blockTexts.length = same
  blockChars.length = same
  let from = 0
  for (let k = 0; k < same; k++) from += blockChars[k]
  const tpl = document.createElement('template')
  for (let k = same; k < blocks.length; k++) {
    tpl.innerHTML = blocks[k]
    const nodes = [...tpl.content.childNodes]
    const text = nodes.map((node) => node.textContent ?? '').join('')
    blockTexts.push(text)
    blockChars.push(text.length)
    blockNodes.push(nodes)
    root.append(tpl.content)
  }
  shownBlocks = blocks
  return { from, startNode: blockNodes[same]?.[0] ?? null }
}

// Ink (full motion): streamed text appears in the accent and settles into its own colour
// over INK_SETTLE_MS. Only the replaced blocks are new DOM, so the text still settling
// there is wrapped again, its animation picked up where it was (utils/motion.ts); the
// kept blocks keep their spans.
let inkRuns: InkRun[] = []
let inkText = ''
let settleTimer = 0

function syncMarkdown(mounting = false) {
  const root = markdownRef.value
  if (!root) return
  const { from, startNode } = patchMarkdown(root, renderedBlocks.value)
  const text = blockTexts.join('')
  // Text already there when the run mounts (history, switching back mid-reply) is settled.
  if (mounting || !(props.streaming || inkRuns.length) || !fullMotion()) {
    inkRuns = []
    inkText = text
    if (!fullMotion() && root.querySelector('.qc-ink')) unwrapInk(root)
  } else {
    const now = performance.now()
    inkRuns = nextInkRuns(inkRuns, inkText, text, now)
    inkText = text
    inkRendered(root, inkRuns, now, from, startNode, from)
  }
  // The run is done: once its last text has settled, its spans go.
  window.clearTimeout(settleTimer)
  if (!props.streaming && root.querySelector('.qc-ink')) {
    settleTimer = window.setTimeout(() => {
      if (markdownRef.value !== root || props.streaming) return
      inkRuns = []
      unwrapInk(root)
    }, INK_SETTLE_MS + 100)
  }
}
onUnmounted(() => window.clearTimeout(settleTimer))

watch(
  [renderedBlocks, markdownRef],
  ([, root], [, oldRoot]) => syncMarkdown(root !== oldRoot && !props.streaming),
  { flush: 'post' }
)
onMounted(() => syncMarkdown(true))
</script>

<template>
  <div ref="markdownRef" class="markdown-body" />
</template>
