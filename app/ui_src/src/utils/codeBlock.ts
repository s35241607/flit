/**
 * Code blocks in a reply (DESIGN.md "Code Blocks"): utils/markdown.ts renders them with
 * line numbers, a fold for long ones and a save button; MessageBubble hands their
 * clicks here. Line numbers and the fold change no text in the reply (ink offsets).
 */

/** A block of at least this many lines shows line numbers. */
export const LINE_NUMBERS_MIN = 5
/** A block of more lines than this can fold to its first FOLD_SHOWN_LINES. */
export const FOLD_MIN_LINES = 20
export const FOLD_SHOWN_LINES = 12

export function lineCount(text: string): number {
  return text ? text.split('\n').length : 0
}

/** The gutter's text, drawn by CSS from an attribute (`content: attr(data-ln)`). */
export function lineNumbers(count: number): string {
  return Array.from({ length: count }, (_, i) => i + 1).join('\n')
}

// A code block's language (its fence label, or highlight.js's name) to the extension it
// is saved under. Only these: app.py EXPORT_FILE_TYPES lists the same ones
// (tests/test_export_types.py checks), and leaves out the types Windows runs or merges
// on a double click without an editor in between (.vbs, .wsf, .hta, .reg...). Anything
// else is saved as .txt.
const EXTENSIONS: Record<string, string> = {
  text: 'txt',
  txt: 'txt',
  plaintext: 'txt',
  python: 'py',
  py: 'py',
  javascript: 'js',
  js: 'js',
  mjs: 'mjs',
  cjs: 'cjs',
  typescript: 'ts',
  ts: 'ts',
  tsx: 'tsx',
  jsx: 'jsx',
  json: 'json',
  jsonc: 'json',
  html: 'html',
  xml: 'xml',
  svg: 'svg',
  css: 'css',
  scss: 'scss',
  less: 'less',
  vue: 'vue',
  bash: 'sh',
  sh: 'sh',
  shell: 'sh',
  zsh: 'sh',
  powershell: 'ps1',
  pwsh: 'ps1',
  ps1: 'ps1',
  ps: 'ps1',
  bat: 'bat',
  batch: 'bat',
  dos: 'bat',
  cmd: 'cmd',
  sql: 'sql',
  yaml: 'yaml',
  yml: 'yaml',
  toml: 'toml',
  ini: 'ini',
  markdown: 'md',
  md: 'md',
  csv: 'csv',
  java: 'java',
  kotlin: 'kt',
  kt: 'kt',
  c: 'c',
  h: 'h',
  cpp: 'cpp',
  'c++': 'cpp',
  hpp: 'hpp',
  csharp: 'cs',
  cs: 'cs',
  go: 'go',
  golang: 'go',
  rust: 'rs',
  rs: 'rs',
  ruby: 'rb',
  rb: 'rb',
  php: 'php',
  swift: 'swift',
  r: 'r',
  lua: 'lua',
  perl: 'pl',
  pl: 'pl',
  dart: 'dart',
  scala: 'scala',
  diff: 'diff',
  patch: 'diff',
  graphql: 'graphql',
  gql: 'graphql',
}

export function codeExtension(language: string): string {
  return EXTENSIONS[language.trim().toLowerCase()] ?? 'txt'
}

/** Every extension a code block can be saved under (for the backend's list). */
export function codeExtensions(): string[] {
  return [...new Set(Object.values(EXTENSIONS))].sort()
}

/** What is written for a block saved as `ext`: a final line break; CRLF for cmd's
 *  batch files (its labels and GOTO misread LF-only lines); a BOM for PowerShell, which
 *  in Windows PowerShell 5.1 reads UTF-8 without one as the ANSI code page. */
export function codeFileText(text: string, ext: string): string {
  const body = text.endsWith('\n') ? text : `${text}\n`
  if (ext === 'bat' || ext === 'cmd') return body.replace(/\r?\n/g, '\r\n')
  if (ext === 'ps1') return `﻿${body}`
  return body
}

/** Whether a long block shows folded: folded by a click, or in a reply that was already
 *  finished when it was shown (`.reply-settled`) and not opened since. */
export function isFolded(block: Element): boolean {
  if (block.classList.contains('folded')) return true
  return !!block.closest('.reply-settled') && !block.classList.contains('unfolded')
}

/** The fold button: open a folded block, fold an open one (and bring its top back into
 *  view if folding moved it above the window). */
export function toggleFold(block: HTMLElement): void {
  const fold = !isFolded(block)
  block.classList.toggle('folded', fold)
  block.classList.toggle('unfolded', !fold)
  block.querySelector('.code-fold-btn')?.setAttribute('aria-expanded', String(!fold))
  const view = block.closest('.chat-canvas')
  if (fold && block.getBoundingClientRect().top < (view?.getBoundingClientRect().top ?? 0)) {
    block.scrollIntoView({ block: 'nearest' })
  }
}
