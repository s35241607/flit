import { describe, expect, it } from 'vitest'
import { renderMarkdownBlocks } from '../markdown'
import {
  FOLD_MIN_LINES,
  LINE_NUMBERS_MIN,
  codeExtension,
  codeExtensions,
  codeFileText,
  lineCount,
  lineNumbers,
} from '../codeBlock'

const fence = (lang: string, lines: number) =>
  `\`\`\`${lang}\n${Array.from({ length: lines }, (_, i) => `x = ${i}`).join('\n')}\n\`\`\`\n`

describe('code files', () => {
  it('saves a language under its extension, anything else as text', () => {
    expect(codeExtension('Python')).toBe('py')
    expect(codeExtension('powershell')).toBe('ps1')
    expect(codeExtension('batch')).toBe('bat')
    expect(codeExtension('vbscript')).toBe('txt')
    expect(codeExtension('')).toBe('txt')
  })

  it('maps every extension it uses to itself (the button carries the extension)', () => {
    for (const ext of codeExtensions()) expect(codeExtension(ext)).toBe(ext)
  })

  it('writes CRLF for batch files and a BOM for PowerShell', () => {
    expect(codeFileText('echo a\necho b', 'bat')).toBe('echo a\r\necho b\r\n')
    expect(codeFileText('Write-Host 中', 'ps1')).toBe('\ufeffWrite-Host 中\n')
    expect(codeFileText('print(1)\n', 'py')).toBe('print(1)\n')
  })

  it('numbers lines', () => {
    expect(lineCount('a\nb\nc')).toBe(3)
    expect(lineNumbers(3)).toBe('1\n2\n3')
  })
})

describe('rendered code blocks', () => {
  it('numbers lines from a few lines on', () => {
    expect(renderMarkdownBlocks(fence('py', LINE_NUMBERS_MIN - 1))[0]).not.toContain('data-ln')
    expect(renderMarkdownBlocks(fence('py', LINE_NUMBERS_MIN))[0]).toContain(`data-ln="1\n2\n3\n4\n5"`)
  })

  it('folds a long block and saves under its extension once its fence is closed', () => {
    const [long] = renderMarkdownBlocks(fence('python', FOLD_MIN_LINES + 1))
    expect(long).toContain('code-block long')
    expect(long).toContain(`展開全部 ${FOLD_MIN_LINES + 1} 行`)
    expect(long).toContain('data-ext="py"')
    expect(renderMarkdownBlocks(fence('python', FOLD_MIN_LINES))[0]).not.toContain('code-fold-btn')
  })

  it('offers no save or fold while the block is still being written', () => {
    const open = '```python\n' + Array.from({ length: FOLD_MIN_LINES + 3 }, (_, i) => `x = ${i}`).join('\n')
    const [html] = renderMarkdownBlocks(open, true)
    expect(html).not.toContain('code-save-btn')
    expect(html).not.toContain('code-fold-btn')
  })
})
