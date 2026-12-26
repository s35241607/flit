/**
 * Replies that Flit shows as components rather than text (DESIGN.md "Reply
 * Components"), as Settings explains them and as a preset's System Prompt asks for them
 * (settings/PromptComponents.vue: a chip adds or removes the component's prompt line).
 */

export type OutputComponentId = 'table' | 'code' | 'card' | 'link'

export interface OutputComponent {
  id: OutputComponentId
  name: string
  /** What the reply has to contain, shown as plain text. */
  syntax: string
  /** What Flit shows for it. */
  result: string
  /** The line a chip adds to the System Prompt. */
  snippet: string
  /** A prompt that already asks for this its own way (the translate preset's [MAIN]). */
  covered: RegExp
}

export const OUTPUT_COMPONENTS: OutputComponent[] = [
  {
    id: 'table',
    name: '表格',
    syntax: '| 日期 | 最高溫（°C） |\n| --- | --- |\n| 12/18 | 12 |',
    result:
      '點表頭排序，拖曳表頭移動欄位、拖曳邊緣調整欄寬，6 列以上可篩選；有數字欄時可畫成長條或折線圖；上方可複製（貼到 Excel 會分成儲存格）、複製成 Markdown、存成 CSV。',
    snippet:
      '比較、列舉或整理多筆資料時，用 Markdown 表格呈現：第一列寫欄位名稱，每格只放一個值，單位寫在欄位名稱裡，方便排序。',
    covered: /markdown\s*表格|\|\s*-{3,}\s*\|/i,
  },
  {
    id: 'code',
    name: '程式碼區塊',
    syntax: '```python\nprint("hi")\n```',
    result: '依語言上色、標出語言；5 行以上有行號，超過 20 行可摺疊；一鍵複製，或依語言存成檔案（.py、.ps1…）。',
    snippet: '程式碼、指令與設定檔一律放進標註語言的 ``` 區塊（例如 ```python），說明寫在區塊外。',
    covered: /```/,
  },
  {
    id: 'card',
    name: '譯文卡',
    syntax:
      '[MAIN lang=en-US]主要內容[/MAIN]\n[ALT lang=en-US]另一種說法[/ALT] — 語氣說明\n[ITEM lang=en-US]單字[/ITEM] — 詞性與說明\n[WORD lang=en-US]單字[/WORD] — 音標（字典卡，下接 [MEAN]、[EX]、[SYN]、[ANT]、[FORM]、[USE] 各一行）',
    result:
      '主要內容以大字卡片顯示，可朗讀、慢速朗讀、貼回原視窗、複製；標記外的文字變成補充。任何主題都適用，例如回信、改寫文案。',
    snippet:
      '可以直接拿去用的內容（譯文、回信、改寫後的句子）放在 [MAIN lang=語言代碼]…[/MAIN] 裡，另一種說法用 [ALT lang=語言代碼]…[/ALT] — 語氣說明；語言代碼如 zh-TW、en-US、ja-JP。標記外只寫簡短補充。',
    covered: /\[(MAIN|ITEM|WORD)\b/i,
  },
  {
    id: 'link',
    name: '連結',
    syntax: '[名稱](https://example.com)',
    result: '點了用瀏覽器開啟；只開 http、https 網址。',
    snippet: '提到網站、文件或來源時，附上完整的 https 連結，寫成 [名稱](https://…)。',
    covered: /\]\(https?:/i,
  },
]

export type SnippetState = 'on' | 'covered' | 'off'

/** Whether the prompt has the component's line (on), asks for it its own way
 *  (covered), or neither. */
export function snippetState(prompt: string, component: OutputComponent): SnippetState {
  if (prompt.includes(component.snippet)) return 'on'
  return component.covered.test(prompt) ? 'covered' : 'off'
}

/** The prompt with the line added on a line of its own at the end, or taken out (with
 *  the line break it came with). */
export function toggleSnippet(prompt: string, snippet: string): string {
  const norm = prompt.replace(/\r\n/g, '\n')
  if (norm.includes(snippet)) {
    return norm
      .split('\n')
      .filter((line) => line !== snippet)
      .join('\n')
      .replace(snippet, '')
      .replace(/\n{3,}/g, '\n\n')
      .trim()
  }
  const kept = norm.replace(/\s+$/, '')
  return kept ? `${kept}\n${snippet}` : snippet
}
