import { ref } from 'vue'
import type { AttachmentKind, ImageAttachment } from '../types'
import { callApi } from '../utils/bridge'

/** Most attachments sent with one message. */
export const MAX_ATTACHMENTS = 5
/** Per-file limit; files travel base64-encoded through the WebView bridge. */
export const MAX_ATTACHMENT_BYTES = 20 * 1024 * 1024

const TEXT_EXTENSIONS = new Set([
  'txt', 'md', 'markdown', 'csv', 'tsv', 'json', 'jsonl', 'xml', 'yaml', 'yml', 'toml', 'ini', 'cfg',
  'conf', 'log', 'srt', 'vtt', 'html', 'htm', 'css', 'scss', 'less', 'js', 'mjs', 'cjs', 'ts', 'tsx',
  'jsx', 'vue', 'svelte', 'py', 'ipynb', 'java', 'kt', 'kts', 'scala', 'go', 'rs', 'rb', 'php', 'c',
  'h', 'cc', 'cpp', 'hpp', 'cs', 'swift', 'dart', 'lua', 'r', 'm', 'sh', 'bash', 'zsh', 'ps1', 'psm1',
  'bat', 'cmd', 'sql', 'graphql', 'gql', 'proto', 'gradle', 'tf', 'hcl', 'dockerfile', 'makefile',
  'env', 'gitignore', 'editorconfig', 'diff', 'patch', 'tex', 'rst', 'adoc',
])
const IMAGE_EXTENSIONS = new Set(['png', 'jpg', 'jpeg', 'gif', 'webp', 'bmp', 'ico', 'avif', 'heic', 'heif'])
const AUDIO_EXTENSIONS = new Set(['mp3', 'wav', 'm4a', 'aac', 'flac', 'ogg', 'opus', 'aiff', 'weba'])
const VIDEO_EXTENSIONS = new Set(['mp4', 'mov', 'webm', 'mpeg', 'mpg', 'avi', 'wmv', 'flv', '3gp', 'mkv'])
const OFFICE_EXTENSIONS = new Set(['doc', 'docx', 'xls', 'xlsx', 'ppt', 'pptx', 'odt', 'ods', 'odp', 'rtf', 'pages', 'numbers', 'key'])

/** `accept` list for the file picker: everything the agy CLI can read. */
export const ATTACHMENT_ACCEPT = [
  'image/*',
  'application/pdf',
  'audio/*',
  'video/*',
  'text/*',
  ...[...TEXT_EXTENSIONS, ...AUDIO_EXTENSIONS, ...VIDEO_EXTENSIONS].map((e) => `.${e}`),
].join(',')

export const ATTACHMENT_KIND_LABEL: Record<AttachmentKind, string> = {
  image: '圖片',
  pdf: 'PDF',
  audio: '音訊',
  video: '影片',
  text: '文字',
}

function extOf(name: string): string {
  const base = name.toLowerCase()
  const dot = base.lastIndexOf('.')
  // Extension-less names such as "Dockerfile" / "Makefile" count as their own type.
  return dot >= 0 ? base.slice(dot + 1) : base
}

export function detectAttachmentKind(file: File): AttachmentKind | 'office' | null {
  const type = (file.type || '').toLowerCase()
  const ext = extOf(file.name || '')
  if (type.startsWith('image/') || IMAGE_EXTENSIONS.has(ext)) return 'image'
  if (type === 'application/pdf' || ext === 'pdf') return 'pdf'
  if (type.startsWith('audio/') || AUDIO_EXTENSIONS.has(ext)) return 'audio'
  if (type.startsWith('video/') || VIDEO_EXTENSIONS.has(ext)) return 'video'
  if (OFFICE_EXTENSIONS.has(ext)) return 'office'
  if (
    type.startsWith('text/') ||
    type === 'application/json' ||
    type === 'application/xml' ||
    TEXT_EXTENSIONS.has(ext)
  ) {
    return 'text'
  }
  return null
}

export function formatBytes(n?: number): string {
  if (!n && n !== 0) return ''
  if (n < 1024) return `${n} B`
  if (n < 1024 * 1024) return `${(n / 1024).toFixed(n < 10 * 1024 ? 1 : 0)} KB`
  return `${(n / 1024 / 1024).toFixed(1)} MB`
}

/** Pasted / dropped / picked attachments waiting to be sent, plus the full-size image preview. */
export function useImageAttachments(opts: {
  showToast: (msg: string) => void
  focusInput: () => void
}) {
  const { showToast, focusInput } = opts
  const pendingImages = ref<ImageAttachment[]>([])
  const isDraggingFile = ref(false)
  const fileInputRef = ref<HTMLInputElement | null>(null)
  const previewImageSrc = ref<string | null>(null)

  function openImagePreview(src: string) {
    previewImageSrc.value = src
  }

  function closeImagePreview() {
    previewImageSrc.value = null
    focusInput()
  }

  // The native file picker steals focus; tell the host first so hide-on-blur is already
  // suspended before the dialog opens.
  async function openFilePicker() {
    const input = fileInputRef.value
    if (!input) return
    let finished = false
    const done = () => {
      if (finished) return
      finished = true
      window.removeEventListener('focus', done)
      input.removeEventListener('cancel', done)
      input.removeEventListener('change', done)
      void callApi('set_file_dialog_open', false)
      focusInput()
    }
    await callApi('set_file_dialog_open', true)
    input.addEventListener('cancel', done)
    input.addEventListener('change', done)
    window.addEventListener('focus', done)
    input.click()
  }

  let reading = 0
  let attachGen = 0

  function clearPendingImages() {
    attachGen++
    pendingImages.value = []
  }

  function addFile(file: File) {
    const kind = detectAttachmentKind(file)
    if (kind === 'office') {
      showToast('Word / Excel / PowerPoint 無法直接讀取，請另存為 PDF 再附加')
      return
    }
    if (!kind) {
      showToast(`不支援「${file.name}」的格式（可附加圖片、PDF、音訊、影片與文字 / 程式碼檔）`)
      return
    }
    // Count files still being read too: dropping many at once would otherwise all
    // pass this check before the first one lands in pendingImages.
    if (pendingImages.value.length + reading >= MAX_ATTACHMENTS) {
      showToast(`單次最多附加 ${MAX_ATTACHMENTS} 個檔案`)
      return
    }
    if (file.size > MAX_ATTACHMENT_BYTES) {
      showToast(`「${file.name}」超過 ${formatBytes(MAX_ATTACHMENT_BYTES)} 上限`)
      return
    }
    const gen = attachGen
    const reader = new FileReader()
    reading++
    reader.onloadend = () => {
      reading--
    }
    reader.onerror = () => {
      if (gen === attachGen) showToast(`無法讀取「${file.name}」`)
    }
    reader.onload = () => {
      if (gen !== attachGen) return // cleared or sent while file was still reading
      let dataUrl = String(reader.result || '')
      if (!dataUrl) return
      // Unknown text types (e.g. .vue / .ps1) come through as an empty or octet mime.
      if (kind === 'text' && /^data:(application\/octet-stream)?;/.test(dataUrl)) {
        dataUrl = dataUrl.replace(/^data:[^;]*;/, 'data:text/plain;')
      }
      pendingImages.value.push({
        id: `att-${Date.now()}-${Math.random().toString(36).slice(2, 5)}`,
        dataUrl,
        name: file.name || (kind === 'image' ? 'screenshot.png' : 'file'),
        kind,
        size: file.size,
      })
      focusInput()
    }
    reader.readAsDataURL(file)
  }

  /** A picture the host sends (a boxed part of the screen). False when it was not added. */
  /** A picture from the host (a boxed part of the screen) as an attachment. */
  function pictureAttachment(dataUrl: string, name: string): ImageAttachment | null {
    const found = /^data:image\/(png|jpeg);base64,/.exec(dataUrl)
    if (!found) return null
    return {
      id: `att-${Date.now()}-${Math.random().toString(36).slice(2, 5)}`,
      dataUrl,
      name: `${name}.${found[1] === 'png' ? 'png' : 'jpg'}`,
      kind: 'image',
      size: Math.floor(((dataUrl.length - found[0].length) * 3) / 4),
    }
  }

  function addPicture(dataUrl: string, name: string): boolean {
    const picture = pictureAttachment(dataUrl, name)
    if (!picture) return false
    if (pendingImages.value.length + reading >= MAX_ATTACHMENTS) {
      showToast(`單次最多附加 ${MAX_ATTACHMENTS} 個檔案`)
      return false
    }
    pendingImages.value.push(picture)
    return true
  }

  function handlePaste(e: ClipboardEvent) {
    const files = Array.from(e.clipboardData?.files || [])
    if (!files.length) return
    // Pasting copied files (Explorer Ctrl+C) or a screenshot attaches them;
    // plain text paste is left alone.
    e.preventDefault()
    for (const file of files) addFile(file)
  }

  function handleFileInputChange(e: Event) {
    const input = e.target as HTMLInputElement
    if (!input.files) return
    for (const file of input.files) {
      addFile(file)
    }
    input.value = ''
  }

  // Only external file drags show the drop overlay; in-app drags (e.g.
  // reordering selection-action chips in Settings) must not trigger it.
  function handleDragOver(e: DragEvent) {
    isDraggingFile.value = Array.from(e.dataTransfer?.types || []).includes('Files')
  }

  function handleDrop(e: DragEvent) {
    isDraggingFile.value = false
    const files = e.dataTransfer?.files
    if (!files) return
    for (const file of files) addFile(file)
  }

  function removePendingImage(id: string) {
    pendingImages.value = pendingImages.value.filter((img) => img.id !== id)
  }

  return {
    pendingImages,
    isDraggingFile,
    fileInputRef,
    previewImageSrc,
    openImagePreview,
    closeImagePreview,
    openFilePicker,
    handlePaste,
    handleFileInputChange,
    handleDragOver,
    handleDrop,
    addPicture,
    pictureAttachment,
    removePendingImage,
    clearPendingImages,
  }
}
