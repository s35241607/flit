import type { IncompleteKind } from '../types'

/** Why a reply is not whole, and what helps. Same kinds as cut_short.py CUT_KINDS. */
const NOTES: Record<IncompleteKind, string> = {
  length: '已達單次回覆的長度上限。輸入「繼續」可以接著寫。',
  context: '這段對話太長，模型放不下了。請清空對話再問。',
  safety: '後面的內容被模型的安全機制擋下。',
  recitation: '後面的內容和現有的文章太像，模型停止了輸出。',
  ended: '連線中途結束。可以重新生成一次。',
  other: '模型提早停止了輸出。可以重新生成一次。',
}

export function incompleteNote(kind: IncompleteKind): string {
  return `回覆不完整：${NOTES[kind] ?? NOTES.other}`
}
