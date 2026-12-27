import { computed, nextTick, ref, watch, type ComputedRef, type Ref } from 'vue'
import {
  LOCAL_SLASH_COMMANDS,
  detectInstantSuggestions,
  expandPluginTemplate,
  runLocalSlashCommand,
} from '../utils/localTools'
import { resolveShortcutUrl } from '../utils/webShortcuts'
import { callApi, hasBridge } from '../utils/bridge'
import type {
  AppSettings,
  CustomSlashPlugin,
  ExternalPluginMeta,
  InstantSuggestion,
  LocalToolResult,
  Preset,
  WebShortcut,
} from '../types'

export interface SlashPaletteItem {
  id: string
  kind: 'web' | 'tool' | 'plugin' | 'builtin'
  cmd: string
  title: string
  subtitle: string
  shortcut?: WebShortcut
  customPlugin?: CustomSlashPlugin
  externalPlugin?: ExternalPluginMeta
  needsArg?: boolean
}

const SWITCHER_CMDS = ['w', 'win']
const SWITCHER_ITEM_ID = 'builtin-w'

export interface SlashCommandDeps {
  settings: Ref<AppSettings>
  externalPlugins: Ref<ExternalPluginMeta[]>
  inputText: Ref<string>
  activePreset: ComputedRef<Preset>
  handleClear: () => Promise<void>
  handleExport: () => Promise<void>
  handleSend: (
    prefill?: string,
    options?: { displayContent?: string; actionLabel?: string; presetId?: string }
  ) => Promise<void>
  handleCopy: (text: string) => Promise<void>
  openExternalUrl: (url: string, label?: string) => Promise<void>
  appendLocalToolCard: (userLabel: string, result: LocalToolResult, presetId?: string) => void
  selectPreset: (id: string) => void
  showToast: (msg: string) => void
  resizeTextarea: () => void
  focusInput: () => void
}

/** What a bare "/" parses to: every command, unfiltered. */
const BARE_SLASH = { cmd: '', arg: '', hasSpace: false }

/**
 * The "/" command system: palette items (web shortcuts, custom / external plugins,
 * built-in local tools, /clear), keyboard selection, instant suggestions, and running
 * a command.
 */
export function useSlashCommands(deps: SlashCommandDeps) {
  const {
    settings,
    externalPlugins,
    inputText,
    activePreset,
    handleClear,
    handleExport,
    handleSend,
    handleCopy,
    openExternalUrl,
    appendLocalToolCard,
    selectPreset,
    showToast,
    resizeTextarea,
    focusInput,
  } = deps
  const slashActiveIdx = ref(0)
  const slashPaletteRef = ref<HTMLElement | null>(null)
  /** Lists every command, as for a bare "/", while App.vue lays the palette out unseen. */
  const slashWarm = ref(false)
  let lastSlashPointer = { x: -1, y: -1 }

  const parsedSlash = computed(() => {
    const raw = inputText.value.trimStart()
    if (!raw.startsWith('/')) return null
    const spaceIdx = raw.search(/\s/)
    const cmd = (spaceIdx === -1 ? raw.slice(1) : raw.slice(1, spaceIdx)).toLowerCase()
    const arg = spaceIdx === -1 ? '' : raw.slice(spaceIdx + 1)
    return { cmd, arg, hasSpace: spaceIdx !== -1 }
  })

  const disabledToolSet = computed(
    () => new Set((settings.value.disabledLocalTools || []).map((d) => d.toLowerCase()))
  )

  const enabledLocalTools = computed(() =>
    LOCAL_SLASH_COMMANDS.filter((t) => !disabledToolSet.value.has(t.cmd))
  )

  const enabledCustomPlugins = computed(() =>
    (settings.value.customPlugins || []).filter((p) => p.enabled && p.cmd.trim())
  )

  const enabledExternalPlugins = computed(() =>
    externalPlugins.value.filter(
      (p) => !p.error && p.cmd.trim() && !disabledToolSet.value.has(p.id.toLowerCase())
    )
  )

  // Built-in window switcher, "/w" or "/win". A user's own shortcut or plugin with the
  // same keyword keeps working: the switcher then answers to the other name, or to none.
  const switcherCmds = computed<string[]>(() => {
    const taken = new Set<string>([
      ...(settings.value.webShortcuts || []).map((s) => s.keyword.toLowerCase()),
      ...enabledCustomPlugins.value.map((p) => p.cmd.toLowerCase()),
      ...enabledExternalPlugins.value.map((p) => p.cmd.toLowerCase()),
      ...enabledLocalTools.value.map((t) => t.cmd),
    ])
    return SWITCHER_CMDS.filter((c) => !taken.has(c))
  })

  /** The name the window switcher answers to; null when both are taken. */
  const windowSwitcherCommand = computed<string | null>(() => switcherCmds.value[0] ?? null)

  /** The search text after "/w " while the composer holds the switcher command; else null. */
  const windowSwitcherQuery = computed<string | null>(() => {
    const parsed = parsedSlash.value
    if (!parsed || !parsed.hasSpace || !switcherCmds.value.includes(parsed.cmd)) return null
    return parsed.arg
  })

  const slashPaletteItems = computed<SlashPaletteItem[]>(() => {
    const parsed = slashWarm.value ? BARE_SLASH : parsedSlash.value
    if (!parsed) return []
    const { cmd, arg, hasSpace } = parsed
    const shortcuts = settings.value.webShortcuts || []
    const items: SlashPaletteItem[] = []

    const stripCmdUsage = (usage: string) => usage.replace(/^\/\S+\s*/, '').trim()

    // If user already typed "/cmd arg", narrow to exact command match
    if (hasSpace && cmd) {
      const exactWeb = shortcuts.find((s) => s.keyword.toLowerCase() === cmd)
      if (exactWeb) {
        return [
          {
            id: `web-${exactWeb.id}`,
            kind: 'web',
            cmd: exactWeb.keyword,
            title: exactWeb.name,
            subtitle: resolveShortcutUrl(exactWeb, arg),
            shortcut: exactWeb,
          },
        ]
      }
      const exactCustom = enabledCustomPlugins.value.find((p) => p.cmd.toLowerCase() === cmd)
      if (exactCustom) {
        return [
          {
            id: `plug-${exactCustom.id}`,
            kind: 'plugin',
            cmd: exactCustom.cmd,
            title: exactCustom.name,
            subtitle: exactCustom.description || (exactCustom.kind === 'prompt' ? '自訂 AI 指令' : '本地文字片段'),
            customPlugin: exactCustom,
          },
        ]
      }
      const exactExt = enabledExternalPlugins.value.find((p) => p.cmd.toLowerCase() === cmd)
      if (exactExt) {
        return [
          {
            id: `ext-${exactExt.id}`,
            kind: 'plugin',
            cmd: exactExt.cmd,
            title: exactExt.name,
            subtitle: exactExt.description || `${exactExt.fileName}`,
            externalPlugin: exactExt,
          },
        ]
      }
      const exactTool = enabledLocalTools.value.find((t) => t.cmd === cmd)
      if (exactTool) {
        return [
          {
            id: `tool-${exactTool.cmd}`,
            kind: 'tool',
            cmd: exactTool.cmd,
            title: stripCmdUsage(exactTool.usage),
            subtitle: exactTool.description,
          },
        ]
      }
      return []
    }

    // 1. Web shortcuts
    for (const sc of shortcuts) {
      const kw = sc.keyword.toLowerCase()
      if (!cmd || kw.includes(cmd) || sc.name.toLowerCase().includes(cmd)) {
        items.push({
          id: `web-${sc.id}`,
          kind: 'web',
          cmd: sc.keyword,
          title: sc.name,
          subtitle: resolveShortcutUrl(sc, arg),
          shortcut: sc,
        })
      }
    }

    // 2. Custom & External Plugins
    for (const p of enabledCustomPlugins.value) {
      const kw = p.cmd.toLowerCase()
      if (
        !cmd ||
        kw.includes(cmd) ||
        p.name.toLowerCase().includes(cmd) ||
        p.description.toLowerCase().includes(cmd)
      ) {
        items.push({
          id: `plug-${p.id}`,
          kind: 'plugin',
          cmd: p.cmd,
          title: p.name,
          subtitle: p.description || (p.kind === 'prompt' ? '自訂 AI 指令' : '本地文字片段'),
          customPlugin: p,
          needsArg: p.kind === 'prompt' && /\{\{input\}\}|\{input\}/i.test(p.template),
        })
      }
    }
    for (const ext of enabledExternalPlugins.value) {
      const kw = ext.cmd.toLowerCase()
      if (
        !cmd ||
        kw.includes(cmd) ||
        ext.name.toLowerCase().includes(cmd) ||
        ext.description.toLowerCase().includes(cmd)
      ) {
        items.push({
          id: `ext-${ext.id}`,
          kind: 'plugin',
          cmd: ext.cmd,
          title: ext.name,
          subtitle: ext.description || ext.fileName,
          externalPlugin: ext,
        })
      }
    }

    // 3. Enabled built-in local tools
    const noArgCmds = new Set(['ts', 'uuid', 'pass'])
    for (const t of enabledLocalTools.value) {
      if (!cmd || t.cmd.includes(cmd) || t.description.toLowerCase().includes(cmd)) {
        items.push({
          id: `tool-${t.cmd}`,
          kind: 'tool',
          cmd: t.cmd,
          title: stripCmdUsage(t.usage),
          subtitle: t.description,
          needsArg: !noArgCmds.has(t.cmd),
        })
      }
    }

    // 4. Built-in /clear
    if (!cmd || 'clear'.includes(cmd)) {
      items.push({
        id: 'builtin-clear',
        kind: 'builtin',
        cmd: 'clear',
        title: '清空目前對話',
        subtitle: `清空「${activePreset.value.name}」並重設上下文`,
      })
    }

    if (cmd && 'export'.startsWith(cmd)) {
      items.push({
        id: 'builtin-export',
        kind: 'builtin',
        cmd: 'export',
        title: '匯出目前對話',
        subtitle: `把「${activePreset.value.name}」的對話存成 Markdown 檔`,
      })
    }

    // 5. Built-in window switcher: first when its name is typed in full, so Enter opens it
    const swCmd = windowSwitcherCommand.value
    if (swCmd && (!cmd || ['w', 'win', 'window'].some((a) => a.startsWith(cmd)) || '切換視窗'.includes(cmd))) {
      const item: SlashPaletteItem = {
        id: SWITCHER_ITEM_ID,
        kind: 'builtin',
        cmd: swCmd,
        title: '切換視窗',
        subtitle: '輸入幾個字找到開著的視窗，Enter 切過去',
      }
      if (switcherCmds.value.includes(cmd)) items.unshift(item)
      else items.push(item)
    }

    return items
  })

  watch(slashPaletteItems, () => {
    slashActiveIdx.value = 0
    nextTick(() => {
      if (slashPaletteRef.value) slashPaletteRef.value.scrollTop = 0
    })
  })

  watch(slashActiveIdx, () => {
    nextTick(() => {
      const container = slashPaletteRef.value
      if (!container) return
      const activeEl = container.querySelector<HTMLElement>('.slash-row.active')
      if (!activeEl) return
      const cTop = container.scrollTop
      const cBottom = cTop + container.clientHeight
      const elTop = activeEl.offsetTop
      const elBottom = elTop + activeEl.offsetHeight
      if (elTop < cTop + 4) {
        container.scrollTop = Math.max(0, elTop - 5)
      } else if (elBottom > cBottom - 4) {
        container.scrollTop = elBottom - container.clientHeight + 5
      }
    })
  })

  function handleSlashMouseMove(idx: number, e: MouseEvent) {
    if (e.clientX === lastSlashPointer.x && e.clientY === lastSlashPointer.y) return
    lastSlashPointer = { x: e.clientX, y: e.clientY }
    if (slashActiveIdx.value !== idx) {
      slashActiveIdx.value = idx
    }
  }

  const instantSuggestions = computed<InstantSuggestion[]>(() => {
    if (slashPaletteItems.value.length > 0) return []
    return detectInstantSuggestions(
      inputText.value,
      settings.value.webShortcuts || [],
      settings.value.disabledLocalTools || []
    )
  })

  async function runCustomSlashPlugin(
    plugin: { name: string; cmd: string; kind: 'prompt' | 'snippet'; presetId?: string; template: string; autoCopy?: boolean },
    arg: string
  ) {
    const expanded = expandPluginTemplate(plugin.template || '', arg)
    inputText.value = ''
    resizeTextarea()

    if (plugin.kind === 'snippet') {
      const res: LocalToolResult = {
        title: plugin.name,
        subtitle: `/${plugin.cmd}`,
        kind: 'plugin',
        items: [
          {
            label: '文字片段',
            value: expanded,
            mono: true,
            codeLang: expanded.includes('\n') ? 'text' : undefined,
          },
        ],
        primaryCopy: expanded,
      }
      appendLocalToolCard(`/${plugin.cmd}${arg.trim() ? ' ' + arg.trim() : ''}`, res)
      if (plugin.autoCopy !== false && expanded) {
        await handleCopy(expanded)
        showToast(`已複製「${plugin.name}」`)
      }
      focusInput()
      return
    }

    // Prompt plugin -> run on target preset via AI
    const targetPreset = settings.value.presets.find((p) => p.id === plugin.presetId)
    const targetPid = targetPreset ? targetPreset.id : activePreset.value.id
    if (targetPreset) {
      selectPreset(targetPreset.id)
    }
    nextTick(() => {
      void handleSend(expanded, {
        displayContent: arg.trim() || `/${plugin.cmd}`,
        actionLabel: plugin.name,
        presetId: targetPid,
      })
    })
  }

  async function runExternalSlashPlugin(ext: ExternalPluginMeta, arg: string) {
    if (ext.runtime === 'json') {
      await runCustomSlashPlugin(
        {
          name: ext.name,
          cmd: ext.cmd,
          kind: ext.kind || 'snippet',
          presetId: ext.presetId,
          template: ext.template || '',
          autoCopy: ext.autoCopy,
        },
        arg
      )
      return
    }

    const label = `/${ext.cmd}${arg.trim() ? ' ' + arg.trim() : ''}`
    const prevInput = inputText.value
    const targetPid = activePreset.value.id
    if (!hasBridge()) {
      showToast('Python 外掛只能在 Flit 桌面程式中執行')
      return
    }
    inputText.value = ''
    resizeTextarea()
    const resp = await callApi('run_external_plugin', ext.id, arg)
    if (!resp) {
      if (!inputText.value) {
        inputText.value = prevInput
        resizeTextarea()
      }
      return
    }
    if (resp.result) {
      appendLocalToolCard(label, resp.result, targetPid)
      if (resp.ok && resp.result.primaryCopy) {
        await handleCopy(resp.result.primaryCopy)
        showToast(`已執行「${ext.name}」並複製主要結果`)
      }
    } else if (!resp.ok) {
      if (!inputText.value) {
        inputText.value = prevInput
        resizeTextarea()
      }
      showToast(resp.error || '外掛執行失敗')
    }
    focusInput()
  }

  async function executeSlashPaletteItem(item: SlashPaletteItem) {
    const arg = parsedSlash.value?.arg || ''
    if (item.kind === 'builtin' && item.cmd === 'clear') {
      inputText.value = '' // the command is no draft for 復原 to bring back
      await handleClear()
      return
    }
    if (item.kind === 'builtin' && item.cmd === 'export') {
      inputText.value = ''
      resizeTextarea()
      await handleExport()
      return
    }
    if (item.id === SWITCHER_ITEM_ID) {
      inputText.value = `/${item.cmd} ` // "/w " + query is the switcher's search box
      resizeTextarea()
      focusInput()
      return
    }
    if (item.kind === 'web' && item.shortcut) {
      const url = resolveShortcutUrl(item.shortcut, arg)
      inputText.value = ''
      resizeTextarea()
      await openExternalUrl(url, item.shortcut.name)
      focusInput()
      return
    }
    if (item.kind === 'plugin') {
      if (item.needsArg && !arg.trim()) {
        inputText.value = `/${item.cmd} `
        resizeTextarea()
        focusInput()
        return
      }
      if (item.customPlugin) {
        await runCustomSlashPlugin(item.customPlugin, arg)
        return
      }
      if (item.externalPlugin) {
        await runExternalSlashPlugin(item.externalPlugin, arg)
        return
      }
    }
    if (item.kind === 'tool') {
      if (item.needsArg && !arg.trim()) {
        inputText.value = `/${item.cmd} `
        resizeTextarea()
        focusInput()
        return
      }
      const res = await runLocalSlashCommand(item.cmd, arg)
      if (res) {
        const label = inputText.value.trim() || `/${item.cmd}`
        appendLocalToolCard(label, res)
        if (res.primaryCopy && (item.cmd === 'uuid' || item.cmd === 'calc' || item.cmd === 'pass')) {
          await handleCopy(res.primaryCopy)
          showToast(`已複製：${res.primaryCopy.slice(0, 32)}`)
        }
        inputText.value = ''
        resizeTextarea()
        focusInput()
      }
    }
  }

  async function tryRunSlashInput(rawInput: string): Promise<boolean> {
    if (!rawInput.startsWith('/')) return false
    const spaceIdx = rawInput.search(/\s/)
    const cmd = (spaceIdx === -1 ? rawInput.slice(1) : rawInput.slice(1, spaceIdx)).toLowerCase()
    const arg = spaceIdx === -1 ? '' : rawInput.slice(spaceIdx + 1)

    // When the user hasn't typed an argument yet and the palette is showing, honour the
    // highlighted palette item (e.g. arrowed down from /url to /urld, or needsArg completion).
    if (spaceIdx === -1 && slashPaletteItems.value.length > 0) {
      const highlighted = slashPaletteItems.value[slashActiveIdx.value]
      if (highlighted && (slashActiveIdx.value > 0 || highlighted.cmd.toLowerCase() === cmd)) {
        await executeSlashPaletteItem(highlighted)
        return true
      }
    }

    if (cmd === 'clear') {
      inputText.value = ''
      await handleClear()
      return true
    }
    if (cmd === 'export') {
      inputText.value = ''
      resizeTextarea()
      await handleExport()
      return true
    }

    const exactWeb = (settings.value.webShortcuts || []).find(
      (s) => s.keyword.toLowerCase() === cmd
    )
    if (exactWeb) {
      const url = resolveShortcutUrl(exactWeb, arg)
      inputText.value = ''
      resizeTextarea()
      await openExternalUrl(url, exactWeb.name)
      focusInput()
      return true
    }

    const exactCustom = enabledCustomPlugins.value.find((p) => p.cmd.toLowerCase() === cmd)
    if (exactCustom) {
      await runCustomSlashPlugin(exactCustom, arg)
      return true
    }

    const exactExt = enabledExternalPlugins.value.find((p) => p.cmd.toLowerCase() === cmd)
    if (exactExt) {
      await runExternalSlashPlugin(exactExt, arg)
      return true
    }

    const exactTool = enabledLocalTools.value.find((t) => t.cmd === cmd)
    if (exactTool) {
      const res = await runLocalSlashCommand(cmd, arg)
      if (res) {
        appendLocalToolCard(rawInput, res)
        if (res.primaryCopy && (cmd === 'uuid' || cmd === 'calc' || cmd === 'pass')) {
          await handleCopy(res.primaryCopy)
          showToast(`已複製：${res.primaryCopy.slice(0, 32)}`)
        }
        inputText.value = ''
        resizeTextarea()
        focusInput()
        return true
      }
    }

    if (slashPaletteItems.value.length > 0) {
      const chosen = slashPaletteItems.value[slashActiveIdx.value] || slashPaletteItems.value[0]
      if (chosen) {
        await executeSlashPaletteItem(chosen)
        return true
      }
    }

    return false
  }

  return {
    slashActiveIdx,
    slashPaletteRef,
    slashPaletteItems,
    slashWarm,
    windowSwitcherCommand,
    windowSwitcherQuery,
    instantSuggestions,
    handleSlashMouseMove,
    executeSlashPaletteItem,
    tryRunSlashInput,
  }
}
