# Security Policy & Architecture Notes

## Security Model

**Flit** (formerly Antigravity Quick Chat) is a local-first Windows desktop utility. It talks to AI engines only through their official, documented interfaces and stores your data on this machine only:

1. **Zero Listening Network Ports**
   - The UI is bundled into a single static HTML file (`app/ui/index.html`) and loaded directly inside Windows Edge WebView2 via `pywebview`.
   - No local HTTP server or TCP port is opened on `localhost` or any network interface.

2. **Official Engine Interfaces Only**
   - Antigravity: the `agy` CLI's headless streaming mode (`agy --input-format stream-json --output-format stream-json`) and `agy usage --json`.
   - Claude Code: `claude -p` with stream-json; Codex: `codex exec --json --ephemeral`.
   - Claude API and Gemini API: the official HTTPS APIs with your own key.
   - Flit does not inspect another program's memory, extract cookies or tokens, or call undocumented endpoints of an AI engine. Every engine process is started without a console window and never through a shell.
   - Speech is the exception: 朗讀 (also the one on the selection toolbar, which reads the selected text itself) sends the text to the online voices of Microsoft Edge through the open-source
     `edge-tts` package. It needs no account, but it is not an interface Microsoft documents for other programs, so
     it can stop working. When it fails in the main window, Windows' or WebView2's own voice reads instead.

3. **Markdown XSS Hardening**
   - Rendered replies also pass a tag / attribute allowlist before they reach the page.
   - Raw HTML blocks and inline HTML returned inside LLM responses are escaped (`html` and `image` renderers hardened in `src/utils/markdown.ts`), preventing untrusted translated text from executing JavaScript inside the WebView2 bridge.
   - Only `http:` and `https:` links are permitted, and link labels are rendered through the same escaping renderer.
   - Clicking a link never navigates the WebView: it goes through the host's `open_url`, which accepts only `http(s)` and opens the system browser.
   - A Content-Security-Policy in the page blocks external scripts, frames, forms and plugins, and with
     `connect-src 'none'` the page cannot open any network connection (fetch, WebSocket, beacon) even if a
     script were injected. Calls to the host go through WebView2's message channel, which a CSP does not
     govern. Only the `pnpm dev` server relaxes this, for hot reload.

4. **API Key Handling (Optional)**
   - No API key is required when you use a signed-in CLI (Antigravity, Claude Code or Codex).
   - Gemini and Anthropic API keys are stored in `%LOCALAPPDATA%\Flit\settings.json`, encrypted with Windows
     DPAPI (current user scope, `dpapi:` prefix). Only your Windows account on this machine can decrypt them;
     a plaintext key from an older version is encrypted on the next save.
   - Keys are never sent to the WebView UI (Settings only learns whether a key is set) and never written to a log.
   - The Gemini key is sent in the `x-goog-api-key` header, never in a URL.
   - Never commit `settings.json` or any personal logs to version control.

5. **Selected Text Is Untrusted Input**
   - Text you select on a web page can contain instructions aimed at the model. The agy CLI runs in
     `--mode plan`, which denies shell commands; Claude Code is limited to the Read tool unless you turn on
     one of the options in 5b, and Codex to a read-only sandbox.
   - Read-only is not "sees nothing": Claude Code from 2.1.259 on keeps reads inside its scratch folder,
     but an older version can read any file your account can. For text from an
     untrusted page, prefer another engine, and do not open unfamiliar links in a reply.

5a. **Clipboard**
   - Alt+E sends Ctrl+C to the other program, so the selection is copied the same way as your own Ctrl+C,
     and Flit then puts your previous clipboard text back.
   - Flit's own transport writes (pasting a reply back, putting your previous text back, a paste the
     target window refused) carry `ExcludeClipboardContentFromMonitorProcessing`,
     `CanIncludeInClipboardHistory = 0` and `CanUploadToCloudClipboard = 0`: they stay out of clipboard
     history (Win+V), the cloud clipboard and clipboard managers. The 複製 buttons are an ordinary copy.

5b. **Web Search and Computer Access (Claude Code only, off by default)**
   - Both are turned on per preset, by you, and never apply to the Alt+E toolbar.
   - Web search: the model writes the queries and they go to the search service. It is told to keep your own
     text and personal details out of them, but that is an instruction, not a guarantee. Results are
     untrusted input. The log keeps the number of searches, never a query.
   - Computer access lets Claude read, write and run PowerShell commands, starting in a work folder that you
     pick in the native folder dialog. Reads inside that folder and a few harmless commands run without
     asking; file changes, other commands and reads outside the folder show an approval card with the call's
     own text. Only a click or Ctrl+Shift+Y allows it, and a card without an answer is declined after 5 minutes.
     "Don't ask again" covers the current conversation only and is kept in memory.
   - Some categories (credential stores, Flit's own files, network shares and others) are always blocked.
     These rules are tripwires, not a boundary: **there is no sandbox**. A command you allow runs with your
     full user rights, can change anything you can, and can reach the network. Your approval is the main defence.
   - Every process of such a session runs in a Windows Job Object and ends with it (stop, clear, idle
     timeout or quitting Flit).

6. **External Plugins**
   - Python plugins in the `plugins` folder run in a separate `python -I` process with a timeout, and only
     after you trust the file in Settings → 斜線指令 → 外掛. Trust is tied to the file's SHA-256: editing the
     file requires trusting it again. An untrusted file is never imported, not even to read its name.
     A trusted plugin still runs with your full user rights; it is not sandboxed.

7. **Conversation History**
   - When 保存對話紀錄 is on (default), each finished question/answer is appended to
     `%LOCALAPPDATA%\Flit\history\YYYY-MM.jsonl` on this machine only. Attachments are recorded by file
     name, never by content. Turns older than the retention period (default 30 days) are deleted at
     startup and every few hours, and the folder is capped at 100 MB (oldest turns go first, also with
     永久保留). Settings can turn recording off or delete everything.
   - The app log (`flit.log`) rotates at 1 MB with 2 backups; `launcher.log` at 200 KB with 1 backup;
     `crash.log` (native crash dumps) is cleared at startup once it passes 1 MB.
   - The log records each chat turn's model, timings, reply length and, on failure, the error message.
     It never records prompts, replies or selected text. When another window takes focus it records
     that window's program and class, never its title.

8. **Window Switcher (Alt+W)**
   - Window titles are read only when the switcher opens, shown in the Flit window, and never logged or
     written to disk. Usage statistics (`switcher_stats.json`) keep executable names only.
   - Switching, pasting into or moving a window acts only on a window from the last list that still exists;
     Flit never retries with elevated rights when Windows blocks it (for example, an administrator window).

9. **Boxed Part of the Screen (Alt+Q)**
   - The screen is copied only when you press the hotkey, and kept in memory until the picker closes (the boxed
     part until what you chose for it is done). It is never logged; the log records the size of the box and the length of
     the text found. It is written to disk when you save it, where you choose, and as a temporary file for an
     engine that reads pictures from files: 翻譯, 解釋畫面 and 抓重點 with Antigravity or Codex, 整理成表格 and
     your own question with those or Claude Code. That
     file is in Flit's scratch folder and is deleted as described in section 10.
   - While you drag, the box and a narrow margin around it are read on this machine to mark the words.
   - What mosaic covers is gone from the picture that is copied, saved or sent, and is not read aloud or copied.
     Mosaic averages tiles about as tall as a line of text; for a password, box less instead.
   - 遮住個資 looks for phone, email, card and Taiwan ID numbers, keys and tokens in the text that was read, with
     plain rules on this machine. It is a help, not a guarantee: the text recognition misreads characters (in a
     test with Chinese text 13 pixels high it lost half of what there was to find), and names and addresses are
     not looked for. Nothing is covered until you press it, so look again before you
     share a picture. The log records how many were covered, never what.
   - 加強文字辨識 is off until you download it in Settings, and can be switched back to Windows' own there. Flit then fetches five files over HTTPS: the
     `onnxruntime` and `numpy` packages from PyPI and the PP-OCRv6 models from PaddlePaddle's Hugging Face
     repositories. 高精度 is one more model file from the same
     repositories, also only when you download it. Each is pinned in Flit's source by its SHA-256, and anything else is deleted. Only these two
     sites see the request (your IP address, no other data about you). The files are kept in Flit's data folder and
     run in a separate process with your rights, which reads pictures from Flit only and ends after 30 seconds
     without one. `onnxruntime` can report usage to Microsoft; Flit turns that off in both ways it offers before
     reading anything. Windows may still record that the library was loaded, through its own event tracing and
     under its own privacy settings.
   - 朗讀 and 複製文字 read the text on this machine, with Windows' own text recognition or 加強文字辨識; the
     picture is not sent anywhere. 朗讀 sends the text to Microsoft's speech service, like every other 朗讀 button.
   - 翻譯 sends the boxed picture to the engine of your 翻譯 preset. Under 提問, 解釋畫面, 整理成表格 and 抓重點
     send it at once to the engine of your chat preset (閒聊); 自己輸入 attaches it to a new question, which is
     sent when you press Enter. 在主視窗繼續 after 解釋畫面 or 抓重點 attaches it to your next question too, where
     you can remove it. Check that the box holds nothing you do not want to share.
   - Text in the picture is untrusted: what is answered in the panel runs in the same read-only session as selected
     text. 整理成表格 and your own question run in the chat preset, with web search or 操作電腦 if you turned them
     on there.

10. **Temporary Data Hygiene**
   - Attachments and boxed pictures an engine reads from files are saved to a local scratch folder. For Codex
     they are deleted when its answer is complete; otherwise with the engine's process: after an answer about a
     boxed picture in the panel, on `/clear`, a model change, an idle timeout or shutdown. What a crash leaves behind is deleted
     once it is over a day old.
   - A conversation cleared with `Ctrl + L` or `/clear` can be undone for 10 seconds. What that needs stays in memory for
     less than a minute and is never written to disk; permissions given in 操作電腦 do not come back with it.
   - Temporary `agy` CLI sessions are automatically cleaned with `agy conversations clean --yes <id>` when cleared or reclaimed after idle timeout.

11. **Installation**
    - `install.ps1` needs no administrator rights. It writes only under your user profile: the program
      (`%LOCALAPPDATA%\Programs\Flit`), your data (`%LOCALAPPDATA%\Flit`), a Start Menu shortcut and, unless
      `-NoAutoStart` is given, a script in your Startup folder. `uninstall.ps1` removes all of these and keeps
      your data unless you pass `-RemoveData`.

## Reporting a Vulnerability

If you discover a security issue, please open a private security advisory on GitHub or contact the repository maintainer before public disclosure.
