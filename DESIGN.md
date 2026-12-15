# DESIGN.md — Flit Design System & UX Guidelines

This document defines the visual language, interaction standards, and layout invariants for **Flit** (both the WebView2 Vue UI and native WinForms overlays). Every new view, modal, card, or native overlay MUST follow these rules so the product feels cohesive across all 18 themes and all zoom levels.

---

## 1. Product Philosophy

Flit is a **keyboard-first Windows floating productivity launcher** (`Alt+Space` / `Alt+E` / `Alt+W`) modeled after calm, high-density desktop tools:

- **Zero-friction invocation**: Instant popup, immediate composer focus, full keyboard operability (`↑/↓`, `Tab`, `Enter`, `1–9`, `Esc`).
- **Calm, glanceable hierarchy**: Dark/light surface elevation + subtle specular highlights (`--specular`) + restrained accent color (`--skin-accent`). Avoid loud gradients, bloated headers, or nested scrolling sidebars.
- **Local-first honesty**: Zero-quota local utilities (URL shortcuts, calculators, JWT/JSON/Timestamp/Base64/Hash converters) respond in milliseconds, never send data over the network, and are clearly distinguished with a subtle local badge (`本地零額度` / `--success`).

---

## 2. Color & Theme Architecture (18 Skins)

All themes live in `app/ui_src/src/styles/main.css` (9 Dark + 9 Light) and MUST stay synchronized across three places whenever a skin is added or updated:

1. `app/ui_src/src/styles/main.css` (`[data-theme='<id>']`)
2. `app/ui_src/src/types.ts` (`ThemeSkin` & `THEME_SKINS`)
3. `app/storage.py` (`DARK_SKINS` / `LIGHT_SKINS`) & `app/selection_tooltip.py` (`SKIN_PALETTES`)

### Semantic Tokens Only
**Never hardcode hex colors inside Vue components** (except user-selectable preset badge palettes). Always consume semantic tokens:

| Layer / Role | Token | Usage |
|---|---|---|
| Window canvas | `--bg-root` | App shell, settings left nav rail |
| Primary card / bar | `--bg-surface` | Topbar, action bar, assistant card, modal surface |
| Interactive control | `--bg-elevated` | Inputs, chips, toggle rows, nested result rows |
| Floating popover | `--bg-popover` | Model picker, theme menu, `/` command palette, toast |
| Hover / Active | `--bg-hover`, `--bg-active` | Row hover and active selection states |
| Borders | `--border-subtle`, `--border-strong` | Default hairlines vs focused/hovered emphasis |
| Typography | `--text-primary`, `--text-secondary`, `--text-muted` | Primary copy, labels/descriptions, metadata/hints |
| Accent | `--skin-accent`, `--skin-accent-soft`, `--skin-accent-fg` | Active tabs, keycaps, primary CTA, focus ring |
| Status | `--success`, `--warning`, `--danger`, `--danger-soft` | Quota health, JWT validity, destructive actions |
| Specular edge | `--specular` | Top inner highlight on elevated surfaces |
| Resting lift | `--shadow-lift` | Three-layer contact, near and far shadow under cards, bubbles, the composer and the preset header |
| Lit edge | `--edge-light`, `--lit` | Light falling off from the top over a card's own border colour |
| Grain | `--grain` | Faint noise tile laid as `background-image` over the surface colour |

### Material
- Elevated surfaces are built from layers, not one flat fill: the surface colour, `--grain` over it, `--specular` along the top edge, and a shadow under it (`--shadow-lift` at rest; popovers and modals keep `--shadow-popover` / `--shadow-modal` and add `--specular`).
- **Lit edge** (the assistant card, the composer, the preset header): the border brightens toward the top and is back to the theme's border colour by 40% of the height. The border is transparent and the fill and border colour are background layers: `linear-gradient(fill, fill) padding-box, var(--lit) border-box, linear-gradient(border, border) border-box`. A state that colours the border (the composer's focus) sets `border-color`, which paints over the layers. Opaque fills only: where a fill turns see-through (the preset header under glass, the assistant card under ambience) that rule sets a plain fill and `border-color` back.
- `--grain` is an inline SVG noise tile (`data:` URL, allowed by the CSP): white at `0.08` alpha on dark themes, black at `0.05` on light ones. Light themes also get a softer `--shadow-lift` and no lit edge (a light top edge blurs a light card's outline). The `contrast` theme has no grain, no lift shadow and no lit edge.
- Give a new card, popover or modal the same layers instead of a bespoke shadow.

Native Win32 surfaces (`app.py`, `selection_tooltip.py`) must call `apply_window_chrome(hwnd, dark=...)` so Windows 11 rounded corners (`DWMWCP_ROUND`) and border color match the active theme. With glass on (section 6), the same dark flag picks the acrylic tint.

---

## 3. Typography, Spacing & Scale

### Fonts
- **Display**: `--font-display` (`Segoe UI Variable Display`, `Noto Sans TC`, `Segoe UI`, sans-serif)
- **Body**: `--font-sans` (`Segoe UI Variable Text`, `Noto Sans TC`, `Segoe UI`, sans-serif) — base `14px`, line-height `1.68`
- **Monospace**: `--font-mono` (`JetBrainsMono NF`, `Cascadia Code`, `Consolas`, monospace) — keycaps, URLs, timestamps, JSON, code, percentages
- **Native WinForms (`selection_tooltip.py`)**: Always construct fonts with `GraphicsUnit.Pixel` scaled by `(dpi / 96.0) * (uiZoom / 100.0)`, resolving installed families in this order: `Noto Sans TC Medium` → `Noto Sans TC` → `Microsoft JhengHei UI` → `Segoe UI Variable Text` → `Segoe UI`; `JetBrainsMono NF` → `Cascadia Code` → `Consolas` for the number badges. Labels are drawn with GDI (`DrawTextW`, the same gamma-corrected ClearType as `TextRenderer`, as crisp and full-bodied as the WebView's text); only the busy text's shimmer is a GDI+ gradient. Never use `Point` units alongside pixel-scaled layout math.

### Border Radius Scale
- **Modals / Lightbox**: `13px–14px`
- **Cards / Composer / Popovers**: `9px–12px`
- **Buttons / Chips / Inputs**: `7px–8px`
- **Keycaps / Badges / Mini icons**: `4px–6px`
- **Status pills / Switches / Toasts**: `999px`
- **No `corner-shape`**: measured in WebView2, squircle corners made every repaint of a surface about three times as costly (the composer while its beam runs, a card while it streams, a popover while its highlight glides), and their blurred shadows lose the fast path plain rounded rectangles get. Keep plain `border-radius`.

### Control Heights & Alignment
- Topbar: `46px` · Bottom Action Bar: `34px`
- Standard interactive button / tab / chip: `27px–29px`
- Compact inline action (`複製` / `開啟` / `展開`): `22px–26px`
- **Horizontal Alignment Invariant**: `.chat-canvas` horizontal padding (`14px`) MUST match `.composer-area` (`14px`), and `.messages-list` / `.empty-state` MUST span `width: 100%; max-width: 100%` so cards align cleanly with the composer at any window width.

---

## 4. Layout & Zoom Safety Invariants (`70%` – `150%`)

UI zoom is applied via `document.documentElement.style.zoom`, optionally paired with Win32 centered window scaling (`scaleWindowWithZoom`). Every UI component MUST uphold these invariants:

1. **No Vertical CJK Stacking on Badges / Pills / Buttons**:
   - Every tag, badge, pill, chip, tab, and button label MUST specify `white-space: nowrap; flex-shrink: 0;` (e.g., `.rec-tag`, `.preset-tab`, `.entity-chip`, `.token-pill`, `.nav-item`).
   - Icons inside flex headers/buttons MUST specify `flex-shrink: 0;`.
2. **No `vh` Max-Heights Inside Zoomed Modals**:
   - Modals MUST live inside `position: fixed; inset: 0; padding: 14px;` and cap height with `max-height: 100%` (never `92vh`, which overflows at `125%–150%` zoom).
3. **Progressive Narrow-Width Degradation**:
   - Single-line bars (such as `.action-bar`) MUST enforce `white-space: nowrap; overflow: hidden;` and use `@container` + `@media` breakpoints to hide secondary hints before wrapping occurs.
   - Multi-column option grids (such as `.mode-grid`) MUST use `minmax(0, 1fr)` so equal cards never blow out horizontally.
4. **Keyboard-Navigable Lists**:
   - Popover lists (e.g., `/` Command Palette) MUST auto-scroll the active row into view using container `offsetTop` / `scrollTop` math (zoom-safe), and MUST guard mouse hover with pointer coordinate delta checks so stationary cursors never hijack keyboard navigation.

---

## 5. UX Patterns & Consistency Standards

### Settings Panel Pattern
- **Two-column layout**: Fixed left navigation rail (`152px`) + full-width right pane with a clear section title and 1-line plain-language subtitle.
- **No double-nested sidebars**: Manage collections (presets, web shortcuts, selection actions) via a horizontal selectable chip strip at the top of the right pane so forms always get full width.
- **Progressive disclosure**: Show only essential fields by default (e.g., Name, `/keyword`, URL template); tuck optional/technical fields (home URL, regex auto-pattern) into collapsible `進階選項` with 1-click preset chips.
- **Live preview & safe cancellation**: Theme, zoom, motion level, ambience, glass and URL templates preview live; cancelling Settings MUST revert every previewed value back to the saved one. Show an `尚有未儲存變更` dot in the footer whenever draft differs from saved settings.
- **Say why an option is inert**: an option that cannot take effect right now (ambience below full motion, glass on Windows 10, either in the contrast theme) stays clickable, turns `.muted`, and its description states the reason instead of the usual text.
- **Show, don't describe**: an option whose effect is visual gets a thumbnail, like the theme cards: the motion levels (`settings/MotionPreview.vue`), ambience (the real `ThemeAmbience` in `preview` mode) and glass (`settings/GlassPreview.vue`). Thumbnails are still frames and play only while hovered or keyboard-focused (a `移到卡片上預覽` hint says so); descriptions stay one short line of what the user will see.

### Composer Capabilities (Web Search, 操作電腦)
- The globe next to the paperclip is the active preset's web search, and it exists only where it can work: hidden for engines that never search (anything but Claude Code), `.muted` with the reason in its title (and a toast on click) when the installed Claude Code is too old, accent-tinted (`--skin-accent` on `--skin-accent-soft`, like a pinned button) when on. It cannot change while the preset's reply runs.
- A search step is progress, not content: it replaces `思考中` (`搜尋中「query」`, then `整理 N 筆結果` / `沒有找到結果` / `無法搜尋…`), or takes its own line under text already shown, and goes away as soon as text continues. A long query is cut with an ellipsis, never wrapped. A finished reply shows a globe and the search count in its header; in a narrow window the header drops that detail first (then tokens, then time) so the preset name stays whole.
- The laptop after the globe is the active preset's 操作電腦, shown on the same terms as the globe (hidden, `.muted`, accent-tinted when on, fixed while a reply runs). When on, a chip with the work folder's name sits beside it (the title has the whole path; a click picks another folder in the native dialog); the chip goes first in a narrow window. Turning it on the first time opens a one-time explanation (`ComputerAccessIntro.vue`) that ends with what the approvals cannot stop; with no folder yet, the folder dialog comes before the switch turns on. In Settings the same switch has a work folder row under it (a new preset must be saved before it gets a folder).

### Tool Rows & Approval Cards (操作電腦)
- What a reply did is shown above its text as compact rows (`ToolActivity.vue`): what kind of action, the command or path in mono cut with an ellipsis, and a status word coloured by outcome (`--success` done, `--danger` failed or blocked, `--warning` waiting, muted for declined, expired, cancelled). The row's title has the full text and, for a blocked one, why. More than four rows fold to the newest four behind `還有 N 個動作`.
- An action waiting for the user is a card under the reply (`ApprovalCard.vue`) with a `--warning` border: a one-line question (`要執行這個指令嗎？`), risk labels as pills (`連線到網路`, `資料夾外`, `刪除`, `安裝軟體`, `設定 / 自動執行檔`), then the call's own content in mono as plain text (the command, the new file's first lines, the text before and after an edit). The model's description comes second and is introduced as `Claude 的說明：`. The footer has the optional `這次對話不再詢問…` box, when the card declines by itself, and `拒絕` / `允許` (the accent one). Several cards stack oldest first.
- Nothing in the content may hide: an invisible or direction character shows as a small `--warning` marker with its code (`<U+202E>`), and three or more blank lines or a run of 80+ spaces as one marker (`⋯ 11 行空白 ⋯`, `⋯ 100 個空白 ⋯`), so the real end of a command is never pushed out of the box. A command longer than ten lines as shown says `共 N 行，請捲動看完整個指令。`; a cut Write or Edit says so under its preview.
- The card is the decision: nothing on it animates, and nothing but a click or `Ctrl+Shift+Y` / `Ctrl+Shift+N` (the oldest card in the conversation) answers it. `Enter` never allows. `允許` is disabled for its first 700 ms, so a card that appears under the pointer or a key is never allowed unseen; the keys also wait 700 ms after the card they answer changes, ignore a held key and any press while an answer is on its way, and a card out of view is scrolled into view instead of answered. While a card waits the reply shows `等待你允許` instead of a stall warning, the jump button says `回到最新 · 等待你允許`, and a preset tab whose reply waits shows a still `--warning` dot instead of the pulsing busy dot.

### Chat Scrolling
- **Read from the first line**: sending a message (or switching preset) goes to the bottom. While a reply streams, a canvas near the bottom follows it only until the reply's start reaches the top of the canvas (`REPLY_TOP_GAP`, clear of the edge fade); after that the reply grows below the fold and the jump button appears, so a long answer can be read from its start without the text running away. A user who scrolls to the bottom past that point keeps following the newest text, and a user who scrolled up is never moved.

### Title Bar
- Behaves like a native caption. A press anywhere on it (its tabs and buttons too: in a narrow window they fill it) drags the window once it has moved `4px`, so a click stays a click and a dragged tab is not selected. The drag is Windows' own move loop (`app.py` `start_move`), which keeps the window under the cursor across monitors of different scale. A double-click on empty space maximizes or restores; maximized and full screen do not drag.

### Hints (`utils/tooltip.ts`)
- **Write a plain `title`; the page draws it.** One delegated listener turns every `title` into a dark bubble with an arrow (`.qc-tip`: `--bg-popover`, `--border-strong`, `--shadow-popover`, `12px` medium text, at most `260px` wide). The native tooltip never shows: the attribute is lifted off while the bubble is up and put back after, and a title that changes meanwhile (`複製` → `已複製`) updates the open bubble. Never add a second tooltip mechanism, and never put markup in a title: it is set as text.
- **Shortcuts become keycaps.** A trailing `(Ctrl + Shift + V)` or `（Esc）` on a line is drawn as `.kbd` keys on the right; `或` / `·` between alternatives stays as a word (`(F1 或 Ctrl + /)`). Parentheses that are not keys (`（目前：…）`, `(/clear)`) stay text. Each line of a title is a row, so a button with two shortcuts says both: `切換模型 (Ctrl + M)` and `切換思考程度 (Ctrl + Shift + E)` on two lines (`&#10;` in a static attribute, `\n` in a bound one).
- **Timing like Discord's**: `300ms` after the pointer settles on the element, `120ms` after keyboard focus (`:focus-visible` only, never after a click), and at once when moving between neighbours within `400ms` of the last one closing. Any press, key, wheel, scroll of the element's scroller, blur or resize closes it; `Esc` closes a focus hint without stealing the key from the Esc hierarchy.
- **Width**: the bubble is `width: max-content` (up to `260px`) and is measured at the left edge: measured where the last hint stood, near the window's right edge, it shrank to the room left there and wrapped every few characters.
- **Placement**: centred above the element, `8px` off; below it when there is no room above (the title bar), and the roomier side when neither fits. It stays `6px` inside the window and its arrow keeps pointing at the element's middle, clear of the rounded corners. Coordinates are divided by the measured zoom, so it sits right from `70%` to `150%`.
- **Wording: what it does, then its keys.** A hint names the function in a few words and ends with its shortcut, nothing else: `複製回覆 (Ctrl + Shift + C)`, `縮小 (Ctrl + -)`, `管理主題`. No how-to (`點一下…`, `也可拖放…`), no explanation of how the feature works, no restating text the button already shows. A switch names its state (`網路搜尋：開 (Ctrl + Shift + S)`); a disabled one says in one short line why (`只有 Claude Code 模型能搜尋網路`). Longer explanations belong in Settings descriptions or the shortcut overlay.
- **Accessibility**: the bubble is `aria-hidden`; an icon-only button whose only name was its title gets that text as its `aria-label` while the title is lifted, so screen readers keep the name.

### Speaking a Translation
- A translation reply (`[MAIN]` / `[ITEM]`, `parseTranslation().structured`) can be heard in both directions: the reply's own speakers read the translation, and the user's message above it gets a speaker and `0.75x` beside the bubble (`朗讀原文`, always visible, not only on hover). The voice follows the text's own script, so the source is read in its language. A message whose reply failed, is still streaming or is not a translation has no speaker.

### Keyboard & Layered Escape Hierarchy
- `Esc` dismisses strictly one layer at a time:
  1. Image Lightbox → 2. Overlay or Popover (the 操作電腦 explanation, shortcut help, theme menu, history) → 3. Settings Modal → 4. Window Switcher (back to the chat, draft restored) → 5. In-Window Selection Bar → 6. Hide Window (full screen exits first).
- Core shortcuts must remain consistent across views:
  - `Alt+Space`: Toggle window
  - `Alt+E`: Trigger selection action (floating tooltip / in-window bar / direct translate)
  - `Alt+W` (or `/w` in the composer): Type to switch windows; pressing it again moves the selection down, like `Alt+Tab`. In the list: `Enter` switch · `Ctrl+Enter` switch and paste the latest reply · `Shift+Enter` bring the window to this monitor · `Alt+1..9` pick directly
  - `1–9`: Execute selection action immediately (both in floating tooltip and in-window bar when composer is empty)
  - `Ctrl + 1..9`: Switch preset tabs
  - `Ctrl + + / - / 0` & `Ctrl + Wheel`: Zoom in/out/reset
  - `Ctrl + Shift + C`: Copy latest reply · `Ctrl + Shift + V`: Paste back to previous window · `Ctrl + Shift + R`: Speak latest reply · `Ctrl + L`: Clear session
  - `Ctrl + Shift + S` / `Ctrl + Shift + D`: Turn the active preset's 網路搜尋 / 操作電腦 on or off (the composer's globe and laptop buttons; a model that cannot use it gets a toast saying why)
  - `Ctrl + Shift + Y` / `Ctrl + Shift + N`: Allow / decline the oldest approval card of the conversation (操作電腦)

### Copywriting & Punctuation Rules (`zh-TW`)
- **禁止使用全形斜線 `／` (U+FF0F)**：所有介面文字、按鈕標籤、設定說明、指令描述與文件一律使用**半形斜線 `/`**（前後視語境加半形空白 ` / `，例如 `解釋 / 除錯`、`暗色 / 亮色`、`喚出 / 隱藏`）。
- Use concise, natural **Taiwanese Traditional Chinese (繁體中文)** with clear action verbs (`測試開啟`、`貼回原視窗`、`儲存套用`).
- Keep card titles short enough to stay on **one single line** (3–6 Chinese characters for mode cards and floating tooltip buttons).
- Avoid exposing raw developer jargon in primary labels; explain placeholders inline via clickable helper pills (e.g., `+ {q} 搜尋詞`, `+ {raw} 原文`).
- **Interactive Range Sliders**: Never resize the native window or mutate root CSS `zoom` on every `@input` drag tick (which shifts the slider under the cursor and causes flicker). Update only the numeric readout during `@input`, and apply zoom/window resize once on `@change` (mouse/keyboard commit).

---

## 6. Motion, Ambience & Glass

Effects must stay calm and cost nothing while Flit is hidden or idle.

### Motion
- **Tokens** (`main.css` `:root`): `--ease-out`, `--dur-fast` (`120ms`), `--dur-base` (`180ms`), `--dur-slow` (`320ms`), and three springs written as `linear()` curves sampled from a damped spring: `--spring` with `--dur-spring` (`410ms`, about 5% overshoot) for things that open or arrive, `--glide` with `--dur-glide` (`350ms`, about 1% overshoot) for things that follow the pointer or the selection, and `--soft` with `--dur-soft` (`470ms`, under 0.5% overshoot) for something carried over a distance that lands (the sent text). Always pair a spring with its duration (the curve is sampled for it). Where `linear()` easing is missing they fall back to a cubic-bezier and a shorter time. Use the tokens instead of ad-hoc timings.
- **Levels**: the `motionLevel` setting is `full` / `reduced` / `off`. `App.vue` writes the effective level to `<html data-motion>`; `resolveMotion()` (`utils/motion.ts`) lowers `full` to `reduced` when Windows animation effects are off (`prefers-reduced-motion`), in the `contrast` theme, when WebView2 draws without the GPU (`utils/gpu.ts`: a throwaway WebGL context with `failIfMajorPerformanceCaveat`, probed once when the page is idle after it loads; a software renderer or no accelerated context counts), and for the rest of the session once frames fall behind while a reply streams at full motion (`utils/framePacing.ts`: sampled only while streaming with the window in front; after a 20-frame warm-up, the median of 90 intervals over `30ms`; intervals over `250ms` are gaps, not frames; a fast PC stops being sampled after 3 rounds). `flit.log` records `webview graphics: ...` with the measured median. Its blurs, masks and conic borders would be painted on the CPU. Either graphics cap also sets `<html data-graphics-cap>`, which drops every `backdrop-filter` (the overlays keep their scrims). Settings says which of these caps the choice.
  - Decorative effects are written only under `html[data-motion='full']`. `reduced` keeps plain fades; `off` drops transitions and one-shot animations.
  - Progress indicators (spinners, stop ring, busy pulse, streaming cursor) run at every level. At full motion the ink of new text (below) stands in for the streaming cursor.
- **Cheap properties**: animate `transform` and `opacity`. The deliberate exceptions, each on one small or absolutely positioned element: the composer's conic border (`@property --qc-angle`, and `--qc-fill` for the done state), the theme reveal's `clip-path` (one `460ms` view transition), the left and right edges of the tab indicator, the colour of streamed text settling (ink), the width and height of a gliding highlight, the width of a rolling number's new digit, the selection preview's height (`calc-size()`), and the edge-fade mask lengths (`--qc-fade-top` / `--qc-fade-bottom`, driven by scroll). Never animate `filter: blur()` or `backdrop-filter`; soft edges come from `radial-gradient`. Something that crosses a surface (the composer's sheen) is its own band moved by `transform`, never an animated background of the surface, which would repaint the whole surface every frame.
- **First draw**: the first time WebView2 draws a new kind of paint (a mask, a hard-stop gradient, a blur) it compiles GPU shaders, a visible `100–200ms` freeze in the middle of whatever animates. Flit keeps WebView2's profile, and with it the shader cache, in `<data>\webview`, so this happens once after an install or a WebView2 update instead of after every start. Still prefer the effects already in use to a new kind of paint.
- **First text**: text in a font and size the page has not drawn yet is measured glyph by glyph on first use, which is layout time on the main thread: about `35ms` for the slash palette's 700 or so characters (mostly CJK), once per launch. The palette is laid out once, unseen, while the window is hidden (`App.vue` `warmSlashPalette`: at start-up when Flit starts hidden, otherwise at the first hide). Those caches outlive the copy and the hiding, so its first real open costs about `1ms`. A new panel with a lot of text of its own may need the same.
- **Nothing runs unseen**: infinite animations exist only while needed (generation, ambience). The host's will-hide hook sets `html[data-paused]` (WebView2 keeps the page "visible" after `Form.Hide()`), which pauses every animation, and parks the shell transparent (`data-enter='pre'`) so the next show fades in instead of flashing the last frame. The streaming text reveal runs a frame loop only while text is waiting.
- **Theme change**: a circle spreading from the last press (View Transitions) at full motion; an instant switch otherwise, while hidden, and whenever glass is enabled.
- **One opening for every popup** (`main.css`): dropdowns, popovers and menus use `<Transition name="qc-pop">` (`qc-pop-up` when they open upward): a `120ms` fade, plus at full motion a `--spring` from `6px` off and `0.95` scale; they close in `120ms`. `--pop-origin` on the element moves the origin to the corner nearest the trigger (`ModelSelect` computes it). Panels whose rows vanish with their data (slash palette, window switcher, selection bar) use the mount-only `.qc-pop-in` / `.qc-pop-in-up`; modals use `.qc-fade-in` on the backdrop and `.qc-modal-in` on the card. Rows that should arrive one after another add `.qc-row-in` with their index in `--i` (`18ms` apart, the first eight staggered; the model picker's rows). A new popup reuses these instead of its own keyframes.
- **Hint bubble** (`.qc-tip`): fades in and out over `120ms` (instant with motion off); at full motion it also springs (`--spring`) from `4px` toward the element and `0.94` scale, around the arrow's tip, so it grows out of the element it names.
- **Icon hover motion** (`main.css`, full motion only): when the pointer arrives on a button, its icon acts out what the button does, once and small, like Discord's. A pose that holds while hovered springs there on `--spring` and back when the pointer leaves: the gear turns `90°`, plus turns `90°` (the zoom buttons grow and shrink their sign instead), history winds back `40°`, the pin tilts, send leans up `2px`, copy's front sheet slides off the back one, the bin's lid lifts, the download arrow drops into its tray. A gesture plays once and ends where it started: palette and paperclip wiggle, the eraser rubs, the pencil scribbles, the globe turns once, 重新生成 winds back once, the laptop and paste icons hop, a speaker's two waves go out one after the other, twice. The send button also gives off a few accent sparkles (glyph stars as text shadows of a transparent `✦`, growing out from its middle, `760ms`). Every icon a button carries moves: close turns away, minimize drops, chevrons and arrows point further, the external-link arrow leaves its box, the sun turns its rays and the moon tilts, search and zoom lean in, a key turns, stop presses in, refresh and the compass turn once, check / sparkles / wand / zap pop, puzzle / wrench / feather / sliders / pen wiggle, and icons for things to open or pick (keyboard, folder, message, window, layers, file types, preset icons) hop. Rules key on the lucide class of an icon that is the button's own child (`button > svg.lucide-…-icon`); an icon inside a wrapper (a preset's icon on its tab, a picker row) hops through a zero-specificity fallback, so no rule is ever overridden by it. Mind lucide's class names: they are the kebab case of the icon's own name, so `Trash2` is `lucide-trash2-icon`, `Volume2` is `lucide-volume2-icon`, `X` is `lucide-xicon`, and aliases use the current name (`Code2` is `lucide-code-xml-icon`, `Wand2` `lucide-wand-sparkles-icon`). A new icon button gets a rule here. Nothing moves on a disabled button or on an approval card, and spinners keep their own spin. `transform` and `opacity` only; parts of an icon move on their own box (`transform-box: fill-box`).
- **Gliding highlight** (`composables/useGlide.ts`, `main.css` `.qc-glide`): at full motion a list's hover or keyboard highlight is one absolutely positioned background (with `--specular` along its top) that glides between rows on `--glide`, and the rows drop their own highlight background. It appears in place (`@starting-style`) instead of sliding in from where it last was, fades out when the list loses the pointer or its rows change, and follows the rows when zoom or the window size moves them. Used by the slash palette, window switcher, model picker, history list and the selection bar's chips (there it is drawn over the chips as a translucent accent outline). Below full motion each row paints its own highlight, as before. A new list with a highlight uses the same composable.
- **Preset switch**: at full motion the active tab's background is one box that stretches to the new tab like a rubber band: its left and right edges each spring on `--spring`, and the edge on the side it moves toward leaves `70ms` before the other. Its offsets count from a zero-width track at the strip's start, so the strip's own width (window size, the model name beside it) never moves it. The new preset's content (its header card, or its conversation) slides in from the side of its tab, `18px` on `--spring` with a fade, while the canvas clips sideways. There is no exit animation: the old content goes at once.
- **Send flight** (`utils/sendFlight.ts`): at full motion, text sent from the composer flies into its new bubble. The composer's first line is measured before it clears; a copy of the bubble on `<body>` (the chat canvas, a scroll container, would clip it) starts with its first line over the composer's, at the composer's text size, and lands on the bubble on `--soft`, while its fill, border and shadow (a pseudo-element) fade in around the text, which stays solid. The bubble itself stays hidden until the copy lands; the composer's placeholder waits `320ms` and then fades in. The reply card rises in `300ms` later (from `12px` lower and `0.97` scale on `--spring`). Not for prefilled sends (starters, regenerate), attachments, or a selection the typed text was an instruction for; each message flies once (switching back remounts it still). The copy's box is the bubble's measured width, which can land a fraction of a pixel short, so its text gets `3px` of room on the right (`margin-right: -3px`): otherwise a one-line message wrapped in flight and jumped back on landing.
- **Ink** (`utils/motion.ts` `nextInkRuns` / `inkRendered`): at full motion, streamed text fades in with a faint tint of the accent (28% into `--text-primary`) and settles into its own colour (prose, link or highlighted code token) over `450ms`. The full accent left a saturated trail behind the newest words that was tiring to read along with. The bubble replaces only the top-level blocks from the first one that changed (a long reply lays out its last block per step, not all of it), so the text still settling there is wrapped again in spans whose negative `animation-delay` picks each one up where it was, and kept blocks keep theirs; text that changes shape (a closing `**`) settles again from there, and a boundary never splits an emoji. Once a finished reply has settled its spans are removed (`unwrapInk`): left in place they would all play again when full motion is turned back on. Text present when a bubble mounts is settled; whitespace, code block headers and text directly in the markdown root (an escaped HTML block) are left alone. A code block whose fence is still open is shown unhighlighted until it closes.
- **Edge light** (assistant cards): at full motion, a soft light on the card's border follows the pointer while it is over the card. The ring is a mask drawn once; only a radial spot inside it moves (`transform`, promoted only while hovered), so the card is never repainted for it. It shows when the pointer is near an edge and fades out in `250ms` when it leaves.
- **Edge fade** (`main.css` `.qc-edge-fade`): an inner scroller fades its content over `24px` at an edge, and only once something is scrolled past that edge (a scroll-driven animation of the mask lengths). `--qc-edge-bottom: 0px` keeps the bottom edge crisp: the chat canvas does, for its sticky 回到最新 button. A mask also clips shadows and borders, so put it on the inner scroller, never on a popover's own box. Full motion only.
- **Rolling numbers** (`RollingNumber.vue`): the zoom readout and the 思考中 seconds roll each digit to its new value, up when the number rises and down when it falls, never more than nine cells (`rollDigit()` in `utils/motion.ts`), and a new leading digit widens into place. Full motion only; never on first render or while paused. A visually hidden copy of the plain value is what screen readers get. At rest each digit is plain text on the same line as `%` (`.rn-still`); the strip shows only while it rolls: shifted by `N × 1.25em` it lands on fractional pixels at most zoom levels, and the digits sat at slightly different heights (`110%` looked crooked).
- **Composer beam**: while the active preset generates, a light in one hue (the accent at rising strength, never the second accent: two hues in view while reading tired the eyes) with a bright head (`--beam-head`: the accent lifted 40% towards white on dark themes, the plain accent on light ones) runs round the border every `2.2s` inside a glow that breathes by opacity only. When the reply is done, the head races on until the ring is full (the solid arc eats the tail, so nothing pops), then the ring and the glow fade while a sheen crosses the composer once (`900ms` in all): a soft band (`.composer-sheen`, mounted only for the done state) that the compositor slides across inside the composer's rounded clip, so the composer is not repainted for it. Full motion only; an idle composer draws neither pseudo-element.
- **Selection preview** (`SelectionActionBar.vue`): two lines of the selected text that fade into the box instead of ending in an ellipsis. Whether the text goes past them is measured, so 展開原文 appears exactly when something is hidden; expanding grows the box to at most `140px` (smoothly at full motion, via `calc-size()`), and 收合 scrolls the text back to its first lines.
- **Inverting colours**: when a hover swaps a pair of colours (a number badge's fill and its digit), switch the text colour halfway through instead of blending both; blended, they meet in the middle and the digit vanishes.
- **Native selection toolbar** (`selection_tooltip.py`) follows the same level: `resolve_motion()` mirrors `resolveMotion()` (Windows animation effects via `SPI_GETCLIENTAREAANIMATION`, the `contrast` theme), and its motion uses the page's springs (`--spring`, `--glide`, `--bouncy`, solved exactly for every frame). Full: the window pops out of the selection (from `0.86` scale and `8px` toward it, around a point at the selection, fading in over `120ms`); the chips rise in one after another like `SelectionActionBar.vue` (`60ms` lead, `24ms` apart); one highlight glides between the chips on `--glide`; a clicked chip or pressed number squeezes to `0.93` (its badge to `0.82`) and springs back on `--bouncy`; a change of view (actions → running → result, error, 原文, 換動作) morphs the window like an island: its edges spring to the new size while the old view fades out (`100ms`) and the new one fades in (`180ms`, after `80ms`) from `0.97` scale and `3px` lower. Hiding is always instant, so focus returns to the target app at once; a click-through afterimage of the last frame, with the corners, border and shadow Windows gave the real window, then fades out over `160ms`, shrinking to `0.9` toward the selection. Reduced: fades only (opening, hover colours, the afterimage); a view change fades the old view out at its own size, then the window takes the new size and the new view fades in, so nothing is cut off. Off: instant. Progress runs at every level: the busy text's shimmer (a band of light moving one band width every `1.6s`, so it never jumps), a comet crossing the bottom edge (`1.25s`), the breathing dot and the running seconds. Frames come from a thread waiting on `DwmFlush` (one per compositor frame) that runs only while something moves, and progress alone repaints only the status row and the comet strip. Clocks use `time.perf_counter()` (`time.monotonic()` moves in 15.6 ms steps on Windows), and an opening's clocks start at the first frame that reaches the screen (showing and activating the window can take longer than the fade).

### Ambience (`ambientEffects`, off by default)
- `ThemeAmbience.vue` draws one layer behind the content (`pointer-events: none`, `contain: strict`), at full motion only, never in the `contrast` theme.
- One effect per theme family: aurora drift, falling sakura petals (both sakura themes), terminal scanlines with a slow sweep, cyberpunk scanlines with a rare neon flicker, twinkling stars (midnight, oled), and a slow glow breathe for the rest.
- While an effect is drawn the page carries `html[data-ambience]`, and the conversation lets it through: assistant cards at 40% `--bg-surface`, user bubbles at 55% `--bg-user-bubble`, code blocks at 65% of their own colours (the effect is faint, so anything denser hides it). The composer, popovers and modals stay opaque.
- Keep it faint: solid shapes (blobs, petals) at most `0.25` opacity, small points (stars) at most `0.45`; layers that reuse the theme's own faint `--skin-glow` may go to about `0.55`.
- Paused (`.idle`) whenever Flit is not the foreground window, by `data-paused` when hidden, and while Settings is open (the blurred modal backdrop would repaint every frame); the Appearance card plays the effect in its thumbnail instead, at a faster tempo, only while hovered or focused.

### Glass (`glassBackdrop`, off by default)
- Windows 11 22H2+ acrylic (`DWMSBT_TRANSIENTWINDOW`, the flyout material) behind the page. It shows only while the window is active; Windows draws a flat fallback colour otherwise.
- Only the window background lets it through: `#app` at 80% `--bg-root` (under the shell, so a parked shell still shows the tint) and the action bar at 86% `--bg-surface`. The preset header (`.hero-row`) is a 5% veil of `--text-primary` over that tint, so it reads as a frosted card. Cards, bubbles, the composer, popovers and modals stay opaque for legibility.
- Order: the page sets `html[data-glass]` only after the host reports glass active, and turning it off goes opaque before calling the host. Never a see-through page over an opaque window.
- Off in the `contrast` theme. While glass is on, WebView2 renders text with grayscale smoothing instead of ClearType; the setting's description says text edges get slightly softer (`文字邊緣略柔和`) and its tooltip names the cause.
