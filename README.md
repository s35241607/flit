<p align="center">
  <img src="assets/logo.svg" width="96" height="96" alt="Flit logo" />
</p>

<h1 align="center">Flit</h1>

<p align="center">
  <strong>隨叫隨到，用完即走：Windows 上的 AI 懸浮小窗</strong><br/>
  一個熱鍵喚出 ・ 反白即翻譯 ・ 打字切換視窗 ・ 上網查、動手做 ・ 接上你已有的 Antigravity、Claude、Codex
</p>

<p align="center">
  <img src="https://img.shields.io/badge/Platform-Windows%2010%2F11-0078D6?style=flat-square&logo=windows" alt="Windows" />
  <img src="https://img.shields.io/badge/Frontend-Vue%203%20%2B%20TypeScript-42B883?style=flat-square&logo=vuedotjs" alt="Vue 3" />
  <img src="https://img.shields.io/badge/Runtime-Python%203.12%20%2B%20WebView2-3776AB?style=flat-square&logo=python" alt="Python" />
  <img src="https://img.shields.io/badge/License-MIT-f472b6?style=flat-square" alt="MIT License" />
</p>

---

## 操作示範 Demo

https://github.com/user-attachments/assets/de7f8c15-8b6b-405f-ab5e-96a54279fd03

<p align="center"><sub>1 分鐘介紹影片，有中文旁白與配樂，請開聲音觀看。不方便開聲音可以看<a href="docs/demo.webp">無聲動畫版</a>。</sub></p>

<p align="center"><sub>影片原始碼：<a href="docs/video/intro.html">docs/video/intro.html</a>（HTML 動態排版；<code>build_audio.py</code> 產生旁白與配樂，<code>render.py</code> 輸出 1080p / 60fps 的 MP4 與無聲動畫）</sub></p>

> 按 **`Alt + Space`** 喚出小窗直接提問；在任何軟體反白文字按 **`Alt + E`**，一鍵翻譯或潤飾：**輸入框裡原地替換，網頁和訊息則直接顯示結果**。選不到字的圖片、影片或遠端桌面，按 **`Alt + Q`** 框起來就能翻譯、朗讀或提問。按 **`Alt + W`** 打幾個字就切到要找的視窗。輸入 **`/`** 開啟指令面板，快捷網址與 15 種離線工具不耗任何額度。用 Claude 時，還能**上網搜尋並附上來源**，或在你同意後**動手處理電腦裡的檔案**。用完按 **`Esc`**，視窗立刻收起。

Flit 原名 **Antigravity Quick Chat**，以前是 Antigravity 的外掛；現在是獨立的桌面程式，不需要開著 Antigravity，也能改用 Claude Code、Codex 或 API 金鑰。從舊版升級時，安裝程式會自動搬移設定與紀錄（見[從 Antigravity Quick Chat 升級](#從-antigravity-quick-chat-升級)）。

---

## 核心特色 Highlights

- **全域熱鍵**：`Alt + Space` 喚出 / 隱藏、`Alt + E` 反白動作、`Alt + Q` 框選畫面、`Alt + W` 切換視窗，四個都能在設定裡重新錄製；切換視窗也可以在輸入框打 `/w`。多螢幕時小窗會出現在**滑鼠所在的螢幕**。
- **反白浮動動作列（`Alt + E`）**：
  - 在游標或文字框旁彈出迷你工具列，按 **`Enter`**（或再按一次 `Alt + E`）執行第一個動作，按 **`1` ~ `9`** 或點擊執行其他動作；內建**翻譯**（中文翻英文、其他語言翻成繁體中文）、中文潤飾、商務英文潤飾、整理重點、解釋 / 除錯，也可以「自訂…」臨時下指令。
  - **看得到選了多少字**：動作列下方那行顯示反白了幾個字元（含空格和標點，不含換行）。
  - **直接朗讀**：動作列的 **`朗讀`**（或按 `S`）直接唸出反白的文字，不經過 AI、不耗額度；長文分段播放，中英日混用會各用合適的語音，再按一次停止。
  - **單字變成字典卡**：在網頁、文件等唯讀文字反白單字或短片語按翻譯，卡片先顯示譯詞，接著補上音標、詞性、意思、例句、同義、反義、詞形與用法（由 AI 產生）；點卡片上的詞可以接著查，再按 `返回` 回到上一個。中文詞會先列出 2～3 個英文說法與差別。複製與貼回只帶譯詞。
  - **自動判斷選取位置**：在可編輯的輸入框內**原地替換**原文；選取的是網頁、文件或聊天訊息等唯讀文字時，結果邊產生邊顯示在**浮動結果卡片**，可以**朗讀結果與原文**、複製、貼回、重新生成、換動作、對照原文，或在主視窗繼續問，不會誤貼到別處。工具列擋到內容時可以拖開。
  - 在輸入框裡沒有框選文字時，自動擷取游標到輸入框開頭的內容；其他地方沒選到文字，會提示你改用剪貼簿的文字，或打開主視窗。動作可在設定中新增、**拖曳排序**（對應數字鍵）與刪除，並各自指定「原地替換」或「在主視窗顯示」。
  - **改寫對照**：在輸入框裡潤飾文字時，先看到改了哪些字再取代。刪掉的加上刪除線，新的字標成綠色；不想改的地方點一下就變回原文，按 `Enter` 取代。中文潤飾和商務英文潤飾預設開啟，每個動作都能在設定裡用「先看修改再取代」開關。
  - **時間戳記、算式、色碼直接給答案**：反白 `1798550878`、`1,280 × 1.05 + 300` 或 `#F472B6` 按 `Alt + E`，答案馬上出現，在本機計算，不經過 AI、不耗額度。可以換成 UTC、HSL 等其他寫法，再複製或貼回；想用原本的動作按 `Tab`。不需要時可以在設定關閉。
  - 三種觸發模式：**浮動工具列**（預設）、**視窗內動作列**，或**直接自動翻譯**。
- **框選畫面（`Alt + Q`）**：圖片、影片字幕、遠端桌面這類選不到字的內容，拖曳框起來就能處理，也可以點一下直接選整個視窗：
  - **看得到框了哪些字**：認到的字會直接在畫面上標出來，面板同時列出文字與字元數，字多時可展開並用滾輪看完全部，也可以**拖曳面板的邊緣或角落調整大小**（會記住，在邊緣點兩下還原），也能只選取需要的部分複製或朗讀；邊角可以再拖曳調整，面板擋到畫面時也能拖到旁邊。
  - **編輯圖片**：方框、箭頭、畫筆、螢光筆、步驟編號（可加說明）、文字、馬賽克、聚光燈（框出重點，其餘變暗，可以放好幾個）。線條帶細邊，畫在什麼顏色上都看得清楚。方框、螢光筆、馬賽克、聚光燈會**自動貼齊文字**：點一下就是一個詞，拖曳就沿著文字走，按住 `Alt` 則自由畫。選了工具，面板會收成一條，不擋畫面；畫好的標註可拖圓點（四角與四邊）調整形狀，文字點兩下可以重打，每一步都能復原與重做。改好後複製圖片、存成 PNG / JPEG，或帶著標記去翻譯、提問。馬賽克蓋住的字不會被朗讀或複製。
  - **樣式面板**：框的旁邊會顯示目前標註或工具的樣式，改了立刻看到，下次也會記得。**顏色**有 11 色可選，也能自己調色、輸入色碼或從畫面**吸取顏色**；方框可分開設定**邊框與填滿**、濃淡、虛線與圓角，箭頭可單向、雙向或只有線，文字可設定底色與邊框。粗細、字級等**大小**有幾個常用值可以直接點，也能自己輸入數字，或用滾輪與 `[` `]` 調整。
  - **遮住個資**：在本機找出畫面裡像電話、Email、卡號、身分證字號、金鑰的文字並標成黃色，按 `H` 一次蓋上馬賽克。文字辨識可能漏掉（字越小越容易漏），分享前請再看一次。
  - **翻譯**：AI 直接看圖，譯文就顯示在同一個面板裡，和原文上下對照，可以朗讀、複製或貼回。
  - **朗讀**、**複製文字**：朗讀時面板留在原地，再按一次就停止；複製後面板會自動關閉。兩者都用 Windows 內建的文字辨識在本機讀出文字，截圖不會送給 AI。支援**繁體中文、簡體中文、英文、日文**，同一張圖混用也能讀；需要 Windows 已安裝該語言的文字辨識（設定會列出缺少的語言）。很小的字或書法字體仍可能認錯。
  - **加強文字辨識（選填）**：在「設定 → 反白與框選 → 框選畫面」下載 PP-OCRv6 模型後，藝術字、小字和混合語言會準很多，同樣在本機辨識、不送出圖片。框選後先顯示 Windows 的結果，再換成更準的（一般約 1 秒內，整個 4K 畫面的文字約 3～4 秒；電腦較慢、讀不完時沿用 Windows 的結果）。同一頁可以隨時切換用哪個模型辨識；另有**高精度**選項（再下載 77 MB），沒把握的行會用更大的模型重讀，模糊、歪斜或極小的字更準，一般文字不會變慢。下載 60 MB，安裝後約 105 MB，隨時可以移除。
  - **提問**：**解釋畫面**與**抓重點**也在同一個面板回答，**整理成表格**在主視窗回答（可排序、匯出），或附上圖片自己輸入問題。這幾項會把框選的圖片交給 AI。
- **打字切換視窗（`Alt + W`）**：列出所有開著的視窗，用標題、程式名稱、字首縮寫或中文搜尋。`Enter` 切換、`Ctrl + Enter` 切過去並**貼上最新回覆**、`Shift + Enter` 把視窗**拉到目前的螢幕**、`Alt + 1` ~ `9` 直選。視窗標題只留在記憶體裡，不寫入磁碟；使用統計只記程式名稱。
- **接上你已有的 AI（5 種引擎）**：在模型選單（`Ctrl + M`）切換分頁即可換引擎，`Ctrl + Shift + E` 調整思考強度；換引擎或模型後，對話會接著原本的內容繼續。模型清單直接向各引擎查詢，新模型推出不必等 Flit 更新。

  | 引擎 | 需要什麼 |
  | :--- | :--- |
  | **Antigravity** | `agy` CLI 並登入過一次；模型選單顯示 5 小時與每週額度 |
  | **Claude**（Claude Code） | `claude` CLI 並登入；模型選單同樣顯示額度。預設只開放 Read 工具，**網路搜尋**與**操作電腦**要逐分頁開啟 |
  | **Codex** | `codex` CLI 或 Codex App 並登入（唯讀沙箱） |
  | **Claude API** / **Gemini API** | 在「設定 → 模型與金鑰」填入 Anthropic / Gemini API Key（以 Windows DPAPI 加密保存） |

- **網路搜尋（Claude Code 專用，`Ctrl + Shift + S`）**：在分頁上開啟後，Claude 會自己上網查，回覆中列出搜尋過程和可點開的來源。搜尋字詞由模型撰寫並送到搜尋服務，所以預設關閉。需要 Claude Code 2.1.259 以上。
- **操作電腦（Claude Code 專用，`Ctrl + Shift + D`）**：選一個工作資料夾，Claude 就能讀寫檔案、執行 PowerShell 指令。
  - 修改檔案、執行指令或讀取資料夾外的檔案前，會先顯示**審核卡**，列出實際的指令或修改內容；按 `Ctrl + Shift + Y` 允許、`Ctrl + Shift + N` 拒絕，5 分鐘沒回應就自動拒絕。可以勾選「這次對話不再詢問」。讀取工作資料夾裡的檔案，以及少數無害的指令，不會詢問。
  - 存取密碼與金鑰等高風險動作會直接擋下，按停止或結束 Flit 會關閉它啟動的所有程式。
  - **這不是沙箱**：你允許的指令擁有與你相同的權限，請看清楚再按。需要 Claude Code 2.1.337 以上的原生版（`claude.exe`，npm 版不支援）。
- **`/` 指令面板：快捷網址＋離線工具**：
  - **快捷網址**：`/g 關鍵字`、`/gh`、`/jira 123` 直接開啟搜尋或內部系統，支援 `{q}` / `{raw}` 網址樣板與正規表示式自動偵測（例如貼上單號就建議開啟）。
  - **15 種零額度離線工具**：`/calc`、`/ts`、`/jwt`、`/json`（美化並轉 TypeScript）、`/b64`、`/b64d`、`/url`、`/urld`、`/case`、`/color`、`/uuid`、`/hash`、`/uni`、`/pass`、`/count`，全部在本機運算、不發出網路請求；貼上 JWT / JSON 會自動辨識。
  - **擴充外掛**：在設定中以 GUI 建立 Prompt / 文字片段指令，或把 `.py` / `.json` 外掛放進外掛資料夾。Python 外掛要你按下「信任」才會執行，檔案一改就要重新信任。
- **翻譯卡片＋自然語音朗讀**：查外文單字是一張**字典卡**（音標、詞性、例句、同義、反義、詞形、用法，點詞就能接著查），譯詞一出現就能複製或貼回，不必等整張卡寫完；查中文詞則列出幾個譯詞與差別；都可 **🔊 朗讀**、**`0.75x` 慢速**與單獨複製；整段翻譯把譯文和補充說明分開，`Ctrl + Shift + V` 直接貼回剛才的視窗；你輸入的原文也能朗讀。
- **好用的回覆**：
  - **引用追問**：選取回覆裡的一段文字，按 `Ctrl + Shift + Q` 針對它繼續問。
  - **表格**：點表頭排序、拖曳調整欄位順序與寬度，6 列以上可以篩選；有數字欄位時能直接畫成**長條圖或折線圖**，並可複製到 Excel、複製成 Markdown 或存成 CSV。
  - **程式碼**：語法高亮、行號、長內容摺疊，一鍵複製或存檔。
- **完成通知**：Flit 不在前景時，回覆好了、失敗或等待你允許，會在螢幕右下角提示，點一下就打開；沒看過的回覆會在左側分頁圖示標上小點。可以在設定中關閉。
- **對話紀錄（`Ctrl + H`）**：側欄依日期列出過去的對話，可以搜尋，點一下就切換過去接著問（空白分頁也會提供「繼續上次對話」），或匯出成 Markdown 檔；只存在本機，保留期間可設定，總量上限 100 MB，也可以完全關閉。
- **備份設定**：「設定 → 紀錄與備份」可以匯出、匯入設定檔（不含 API 金鑰、外掛信任與操作電腦的授權）。
- **角色分頁（Presets）**：左側列內建**翻譯**、**閒聊**、**程式快問**，`Ctrl + 1` ~ `9` 秒切；每個分頁可設定自己的 System Prompt、圖示、模型，以及是否開啟網路搜尋與操作電腦。
- **18 套暗色與亮色風格**：午夜藍調、夜櫻微醺、賽博龐克、抹茶靜謐、焦糖拿鐵、深海極光、純黑極簡、復古終端、酒紅絲絨、春櫻粉白、北歐純白、奶霜燕麥、晴空薄荷、薰衣草霧、日落暖橘、紙本墨韻、高對比、莫蘭迪。點擊即時預覽，並同步 Windows 11 圓角與邊框顏色。
- **毛玻璃背景與動畫等級**：Windows 11 22H2 以上可開啟毛玻璃背景；動畫可選「完整」「精簡」「關閉」，並遵循 Windows 的「動畫效果」設定；電腦跟不上時會自動改用較省資源的動畫。
- **介面縮放 70%–150%**：`Ctrl + +` / `-` / `0` 或 `Ctrl + 滾輪`，視窗大小可選擇等比跟著縮放；多螢幕縮放比例不同時也維持清晰。
- **貼上截圖提問**：`Ctrl + V` 貼上報錯截圖，或把圖片拖進視窗直接問。
- **輕巧、安靜**：不開任何本機 Port，前端打包成單一 HTML 嵌入 Windows 內建的 WebView2；待機 CPU 近乎 0%，隱藏時自動降低 WebView2 記憶體用量；閒置的引擎程序會自動回收，再次喚出時預先啟動。意外結束時會自動重新啟動。
- **企業網路友善**：語音朗讀自動套用 `HTTPS_PROXY` / `HTTP_PROXY`，並信任 Windows 根憑證。

---

## 介面截圖 Gallery

| `Alt + E` 反白浮動動作列 | 唯讀文字直接顯示結果卡片 |
| :---: | :---: |
| <img src="docs/screenshot-selection-toolbar.png" alt="Selection Action Toolbar" width="420" /> | <img src="docs/screenshot-selection-result.png" alt="Selection Result Card" width="420" /> |

| 單字翻譯卡片與對話紀錄側欄（夜櫻微醺） | 整段翻譯＋朗讀與貼回原視窗（春櫻粉白） |
| :---: | :---: |
| <img src="docs/screenshot-translate-word.png" alt="Word Translation Card" width="420" /> | <img src="docs/screenshot-translate-sentence.png" alt="Sentence Translation Card" width="420" /> |

| 網路搜尋：列出過程與來源（午夜藍調） | 操作電腦：執行前的審核卡（酒紅絲絨） |
| :---: | :---: |
| <img src="docs/screenshot-web-search.png" alt="Web Search with Sources" width="420" /> | <img src="docs/screenshot-approval.png" alt="Computer Access Approval Card" width="420" /> |

| `/` 指令面板：快捷網址＋離線工具（抹茶靜謐） | `/json` 本機零額度轉換卡片（焦糖拿鐵） |
| :---: | :---: |
| <img src="docs/screenshot-slash-palette.png" alt="Slash Command Palette" width="420" /> | <img src="docs/screenshot-local-tool.png" alt="Local JSON Tool Card" width="420" /> |

| 程式快問＋語法高亮（賽博龐克） | 模型選單與剩餘額度（深海極光） |
| :---: | :---: |
| <img src="docs/screenshot-cyberpunk-code.png" alt="Cyberpunk Code Q&A" width="420" /> | <img src="docs/screenshot-quota.png" alt="Model Quota Popover" width="420" /> |

| 反白動作設定：拖曳排序與結果顯示方式（薰衣草霧） | 18 款風格主題即時預覽（午夜藍調） |
| :---: | :---: |
| <img src="docs/screenshot-selection-actions.png" alt="Selection Action Settings" width="420" /> | <img src="docs/screenshot-themes.png" alt="Appearance and Themes" width="420" /> |

| 表格直接畫成圖表（北歐純白） | 分組的設定與搜尋（奶霜燕麥） |
| :---: | :---: |
| <img src="docs/screenshot-table-chart.png" alt="Reply Table as a Chart" width="420" /> | <img src="docs/screenshot-settings.png" alt="Hotkey Recorder and Settings" width="420" /> |

<sub>截圖中的對話、額度與檔案皆為示範內容。</sub>

---

## 安裝 Install (Windows 10 / 11)

### 需要什麼

1. **[`uv`](https://docs.astral.sh/uv/)**：安裝程式用它建立 Python 3.12 環境。
2. **至少一種 AI 引擎**（見上方表格）：`agy`、`claude`、`codex` 其中之一並登入過，或之後在設定填入 API Key。
3. Microsoft Edge WebView2 Runtime（Windows 11 已內建）。

前端已預先編譯成 `app/ui/index.html`，一般使用者**不需要 Node.js 或 pnpm**；也不需要系統管理員權限。

### 一鍵安裝

```powershell
git clone https://github.com/s35241607/flit.git
cd flit
powershell -ExecutionPolicy Bypass -File .\install.ps1
```

安裝程式會：

1. 把 `app\` 複製到 `%LOCALAPPDATA%\Programs\Flit\app`，用 `uv` 建立 Python 環境並安裝相依套件（固定版本，並核對 SHA-256）。
2. 從舊版 Antigravity Quick Chat 搬移設定、對話紀錄與擴充外掛（有的話）。
3. 建立開始選單捷徑「Flit」、開啟開機自動啟動，然後啟動 Flit。
4. 列出偵測到的 AI 引擎；一個都沒有時會提醒你。

裝好後 Flit 會常駐在系統匣，按 `Alt + Space` 就能用。

| 參數 | 作用 |
| :--- | :--- |
| `-NoAutoStart` | 不要開機自動啟動（之後可在「設定 → 視窗」開啟） |
| `-NoLaunch` | 裝完不要立即啟動 |
| `-KeepOldPlugin` | 保留舊的 Antigravity 外掛（兩個版本會搶同一組熱鍵） |
| `-InstallDir <路徑>` | 改變安裝位置，預設 `%LOCALAPPDATA%\Programs\Flit` |

**更新**：`git pull` 之後再執行一次 `install.ps1`，Python 環境與設定都會保留，開機自動啟動也維持你原本的選擇。

**移除**：

```powershell
powershell -ExecutionPolicy Bypass -File "$env:LOCALAPPDATA\Programs\Flit\uninstall.ps1"
```

安裝時改過位置，就執行那個資料夾裡的 `uninstall.ps1`。預設保留設定與對話紀錄；加上 `-RemoveData` 會一併刪除（無法復原）。

### 檔案位置

| 內容 | 位置 |
| :--- | :--- |
| 程式 | `%LOCALAPPDATA%\Programs\Flit\app` |
| 設定、對話紀錄、擴充外掛、記錄檔（`flit.log`） | `%LOCALAPPDATA%\Flit` |

### 從 Antigravity Quick Chat 升級

直接執行上面的安裝步驟即可。安裝程式會把舊版的設定、對話紀錄與擴充外掛複製到 `%LOCALAPPDATA%\Flit`（Flit 已有設定時不覆蓋），並移除 `%USERPROFILE%\.gemini\config\plugins\quick-chat` 的舊外掛，避免兩個版本搶熱鍵。舊的資料資料夾（`%USERPROFILE%\.gemini\antigravity\sidecar_data\quick-chat`）原封不動保留，確認沒問題後可以自行刪除。

---

## 快捷鍵一覽 Keyboard Shortcuts

在 Flit 裡按 `F1` 或 `Ctrl + /` 可以隨時看到這份清單。

**全域（任何程式中）**

| 快捷鍵 | 功能 |
| :--- | :--- |
| `Alt + Space` | 喚出 / 隱藏 Flit |
| `Alt + E` | 對反白文字（或游標前的內容）喚出動作列；動作列裡按 `Enter` 或再按一次 `Alt + E` 執行第一個動作、`1` ~ `9` 執行指定動作、`S` 朗讀反白的文字、`Esc` 關閉或取消；字典卡上按 `S` 朗讀單字、`Backspace` 返回上一個查的詞；改寫對照按 `Enter` 取代原文、`↑` `↓` 捲動；時間戳記、算式、色碼的答案按 `Enter` 複製、`Tab` 改用動作列 |
| `Alt + Q` | 框選畫面，標出框到的字，可編輯後翻譯、朗讀、複製或提問；`Esc` 或再按一次取消 |
| `Alt + W` | 打字切換視窗 |

**框選畫面**

| 快捷鍵 | 功能 |
| :--- | :--- |
| `Enter`、`1` ~ `4` | 翻譯（`Enter` 或 `1`）、朗讀、複製文字、提問；按提問後是解釋畫面、整理成表格、抓重點、自己輸入 |
| `R` / `A` / `P` / `L` / `N` / `T` / `M` / `S` | 方框、箭頭、畫筆、螢光筆、步驟編號、文字、馬賽克、聚光燈 |
| `V` | 選取：放下工具，點標註來調整 |
| `C`、`[` / `]` 或滾輪、`B` | 標註的下一個顏色、大小、文字樣式（便籤、描邊、純文字） |
| `Ctrl + D`、`Delete` | 再放一個一樣的標註、刪除點選的標註 |
| 畫的時候按住 `Shift`、`Alt` | 正方形或 45° 的箭頭、不貼齊文字自由畫 |
| 選了工具時的 `Enter`、`Esc` | 完成編輯，回到完整面板 |
| `H` | 遮住找到的個資 |
| `Ctrl + Z` / `Ctrl + Y` | 復原、重做 |
| `Ctrl + C` / `Ctrl + S` | 複製圖片、儲存圖片 |
| 方向鍵、`Shift + 方向鍵` | 微調框的位置、大小；有點選標註時移動標註 |

**切換視窗清單**

| 快捷鍵 | 功能 |
| :--- | :--- |
| `Enter` | 切換到選取的視窗 |
| `Ctrl + Enter` | 切過去並貼上最新回覆 |
| `Shift + Enter` | 把視窗拉到目前的螢幕 |
| `Alt + 1` ~ `9` | 直接選取第 1 ~ 9 個視窗 |
| `Esc` | 回到聊天 |

**回覆**

| 快捷鍵 | 功能 |
| :--- | :--- |
| `Ctrl + Shift + Q` | 引用選取的回覆文字來追問 |
| `Ctrl + Shift + C` | 複製最新回覆（可設定複製後自動隱藏） |
| `Ctrl + Shift + V` | 把最新回覆貼回剛才的視窗 |
| `Ctrl + Shift + R` | 朗讀 / 停止朗讀最新回覆 |
| `Ctrl + L` 或 `/clear` | 清空目前分頁的對話 |
| `Ctrl + Z` | 復原剛清空的對話、草稿與附件（10 秒內，輸入框是空的時候；也可以按提示上的「復原」） |
| `Ctrl + H` | 開關對話紀錄 |
| `Alt + ←` / `→` | 移動表格欄位（表頭聚焦時） |
| `/export` | 把目前分頁的對話存成 Markdown 檔 |

**網路搜尋與操作電腦（Claude Code）**

| 快捷鍵 | 功能 |
| :--- | :--- |
| `Ctrl + Shift + S` | 開關目前分頁的網路搜尋 |
| `Ctrl + Shift + D` | 開關目前分頁的操作電腦 |
| `Ctrl + Shift + Y` / `N` | 允許 / 拒絕審核卡上的動作 |

**分頁與模型**

| 快捷鍵 | 功能 |
| :--- | :--- |
| `Ctrl + 1` ~ `9` | 切換角色分頁 |
| `Ctrl + M` | 開啟模型選單 |
| `Ctrl + Shift + E` | 調整思考強度 |

**輸入**

| 快捷鍵 | 功能 |
| :--- | :--- |
| `Enter` / `Shift + Enter` | 送出 / 換行 |
| `↑` / `↓` | 輸入框空白時叫回之前的提問 |
| `/` | 開啟指令面板，`Tab` 補完 |
| `=` | 本機計算機（例：`= 1280 * 1.05`；全形字與 `×`、`÷` 也可以） |
| `Ctrl + V` | 貼上截圖提問（也可以拖曳圖片進視窗） |
| `1` ~ `9` | 視窗內動作列模式下，執行對應的反白動作 |

**視窗**

| 快捷鍵 | 功能 |
| :--- | :--- |
| `Ctrl + +` / `-` / `0`、`Ctrl + 滾輪` | 放大 / 縮小 / 重設介面縮放（70%–150%） |
| `F11` | 全螢幕 |
| `Esc` | 收起視窗（或關閉彈出選單） |
| `F1` 或 `Ctrl + /` | 快捷鍵說明 |

---

## 開發 Development

修改前端需要 Node.js 20+ 與 `pnpm`：

```powershell
cd app\ui_src
pnpm install
pnpm dev         # 在瀏覽器預覽介面（沒有 Python 主程式，送出會得到示範回覆）
pnpm typecheck   # vue-tsc 型別檢查
pnpm test        # vitest
pnpm build       # 打包成單檔 ..\ui\index.html（這個檔案要一起提交）
```

後端測試（不需要 pywebview）：

```powershell
uv run --no-project --with pytest python -m pytest app/tests -q
```

改完想在自己的電腦上試：先 `pnpm build`，再執行 `.\scripts\deploy-local.ps1`，它會同步到已安裝的 Flit、重新啟動並確認熱鍵註冊成功。

專案結構：

```text
flit/
├── install.ps1 / uninstall.ps1   # 安裝、更新與移除（不需要系統管理員權限）
├── assets/                       # logo.svg 與品牌圖檔（assets/brand）
├── scripts/                      # deploy-local.ps1、build-icons.py（產生 app.ico / tray.png）
├── docs/                         # README 動畫、截圖與介紹影片原始碼（docs/video）
└── app/
    ├── launcher.py               # 進入點：單一執行個體、意外結束時自動重新啟動
    ├── app.py                    # pywebview 視窗、系統匣、熱鍵與 JS Bridge
    ├── brand.py                  # 產品名稱、版本與資料夾位置
    ├── install_support.py        # 安裝程式的輔助：資料搬移、開機自啟、偵測引擎
    ├── agy_bridge.py             # 引擎程序管理：串流、預熱、閒置回收、額度與審核
    ├── engines.py                # Claude Code / Claude API / Codex / Gemini API
    ├── model_store.py            # 各引擎最近一次回報的模型清單
    ├── tool_policy.py            # 操作電腦：擋下的動作、風險標示與審核卡內容
    ├── job_guard.py              # 操作電腦：用 Windows Job Object 管住它啟動的程式
    ├── hotkey.py                 # Win32 全域熱鍵、反白取字、多螢幕定位、開機自啟
    ├── screen_capture.py         # Alt+Q 框選畫面、標出文字與操作面板
    ├── capture_look.py           # 框選面板的字體、配色與卡片外觀（與工具列共用）
    ├── capture_answer.py         # 框選面板裡的 AI 回答：狀態、選取與繪製
    ├── capture_motion.py         # 框選畫面的動畫時間
    ├── capture_marks.py          # 框選圖片上的標記、馬賽克與聚光燈
    ├── capture_style.py          # 標記的顏色、粗細等樣式，記住上次用的
    ├── capture_inspector.py      # 框選旁邊的樣式面板：排版與繪製
    ├── capture_snap.py           # 方框、螢光筆、馬賽克與聚光燈貼齊文字
    ├── private_text.py           # 找出圖中文字裡的電話、Email、卡號與金鑰（遮住個資）
    ├── screen_text.py            # 以 Windows 內建功能在本機辨識圖中文字
    ├── fine_text.py              # 加強文字辨識：下載、核對與呼叫 PP-OCRv6（選填）
    ├── fine_text_worker.py       # 在子程序中以 PP-OCRv6 讀出圖中文字
    ├── speech_player.py          # 動作列的語音播放
    ├── selection_tooltip.py      # 原生 WinForms 反白浮動動作列
    ├── inline_text.py            # 動作列結果的文字整理
    ├── text_diff.py              # 改寫對照：比對原文與新文字、改回與排版
    ├── quick_answer.py           # 反白時間戳記、算式、色碼時在本機算出答案
    ├── cut_short.py              # 哪些 API 停止原因代表回覆不完整
    ├── word_card.py              # 單字字典卡：給模型的格式與解析
    ├── notices.py                # 完成通知的判斷
    ├── window_switcher.py        # Alt+W 視窗清單、圖示快取與切換
    ├── history.py                # 本機對話紀錄與搜尋
    ├── plugin_loader.py          # .py / .json 擴充外掛（信任後在子程序執行）
    ├── plugin_runner.py          # 在子程序中執行單一外掛
    ├── tts_engine.py             # Microsoft Edge 神經網路語音與 Proxy 支援
    ├── storage.py                # 設定保存與舊版資料搬移
    ├── ui/index.html             # 預先編譯的單檔前端
    └── ui_src/                   # Vue 3 + Vite + TypeScript 原始碼
```

貢獻前請先讀 [AGENTS.md](AGENTS.md)（建置流程與 Windows 平台注意事項）與 [DESIGN.md](DESIGN.md)（視覺設計規範）。

---

## 安全性與隱私 Security & Privacy

完整說明見 [SECURITY.md](SECURITY.md)。重點：

- **不開本機 Port**：介面直接嵌入 WebView2，沒有任何 HTTP 伺服器。
- **引擎預設以唯讀方式執行**：Antigravity 使用 `--mode plan`，Claude Code 只開放 Read 工具，Codex 使用唯讀沙箱；反白的網頁文字就算夾帶指令，也無法讓 AI 修改你的檔案。
- **網路搜尋與操作電腦預設關閉**，要你逐分頁開啟，而且不會用在 `Alt + E` 的動作列。操作電腦在修改檔案、執行指令前會先問你，但 Windows 上沒有沙箱：你允許的指令擁有與你相同的權限，審核卡是主要的防線。
- **API Key 以 Windows DPAPI 加密**保存在本機，不會傳進網頁介面，也不會寫入記錄檔。
- **資料留在本機**：對話紀錄只存在 `%LOCALAPPDATA%\Flit`；切換視窗看到的標題不寫入磁碟。提問的內容會送到你選的 AI 引擎，朗讀的文字（包括動作列直接朗讀的反白文字）會送到 Microsoft 的線上語音服務。
- **外部 Python 外掛**要你明確信任才會執行，並在獨立的子程序中執行。信任後它擁有與你相同的權限，請只信任你看過的程式碼。
- **模型回覆一律視為不可信內容**：Markdown 渲染過濾 HTML、頁面有 Content Security Policy，連結只會用預設瀏覽器開啟 `http` / `https` 網址。

---

## License

Released under the [MIT License](LICENSE).
