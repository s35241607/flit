import { inject, provide, type ComputedRef, type InjectionKey, type Ref } from 'vue'
import type {
  AppSettings,
  ExternalPluginMeta,
  ModelOption,
  MotionLevel,
  QuotaGroup,
  ThemeSkin,
} from '../../types'
import type { SelectOption } from '../CustomSelect.vue'

/**
 * State shared by the settings modal shell and its tab panes. The shell owns the
 * editable `draft` (saved or discarded as a whole); every pane edits it in place.
 */
export interface SettingsContext {
  draft: Ref<AppSettings>
  models: ComputedRef<ModelOption[]>
  quotaGroups: ComputedRef<QuotaGroup[]>
  engineIcons: ComputedRef<Record<string, string>>
  refreshingQuota: ComputedRef<boolean>
  externalPlugins: ComputedRef<ExternalPluginMeta[]>
  pluginsDir: ComputedRef<string>
  hotkeyError: ComputedRef<string | null>
  translateHotkeyError: ComputedRef<string | null>
  switchHotkeyError: ComputedRef<string | null>
  captureHotkeyError: ComputedRef<string | null>
  /** Windows offers the acrylic backdrop (glassBackdrop can show). */
  glassSupported: ComputedRef<boolean>
  /** Presets offered as the target of slash plugins and selection actions. */
  actionPresetOptions: ComputedRef<SelectOption[]>
  /** Bumps on every click inside the modal so panes can close their pop-up menus. */
  menuCloseTick: Ref<number>
  previewTheme: (skin: ThemeSkin) => void
  previewMotion: (level: MotionLevel) => void
  previewAmbience: (on: boolean) => void
  previewGlass: (on: boolean) => void
  previewZoom: (zoom: number, scaleWindow: boolean) => void
  reloadPlugins: () => void
  refreshModels: (reason?: 'opened') => void
  /** Presets the host has saved: only those can get a work folder (the host keeps it). */
  savedPresetIds: ComputedRef<Set<string>>
  /** The host saved a preset's work folder at once (outside the draft's save / cancel). */
  workFolderPicked: (presetId: string, folder: string) => void
  /** All saved history was cleared from Settings → General. */
  historyCleared: () => void
}

const SETTINGS_CONTEXT: InjectionKey<SettingsContext> = Symbol('settings-context')

export function provideSettingsContext(ctx: SettingsContext): void {
  provide(SETTINGS_CONTEXT, ctx)
}

export function useSettingsContext(): SettingsContext {
  const ctx = inject(SETTINGS_CONTEXT)
  if (!ctx) throw new Error('Settings panes must be rendered inside SettingsModal')
  return ctx
}
