<#
.SYNOPSIS
  安裝或更新 Flit：隨叫隨到的 Windows 桌面 AI 小窗。

.DESCRIPTION
  1. 把 app\ 複製到 %LOCALAPPDATA%\Programs\Flit\app（更新時保留 Python 環境）
  2. 用 uv 建立 Python 3.12 環境並安裝 requirements-lock.txt 的套件，核對 SHA-256（不需要 Node.js / pnpm）
  3. 從舊版「Antigravity Quick Chat」外掛搬移設定、歷史紀錄與擴充外掛到 %LOCALAPPDATA%\Flit
  4. 移除舊外掛（%USERPROFILE%\.gemini\config\plugins\quick-chat）與它的開機啟動項目
  5. 建立開始選單捷徑、開啟開機自動啟動，然後啟動 Flit

  不需要系統管理員權限：程式與資料都裝在目前使用者底下。

.PARAMETER NoAutoStart
  不要開機自動啟動（之後可在 設定 → 視窗 開啟）。

.PARAMETER NoLaunch
  安裝完不要立即啟動 Flit。

.PARAMETER KeepOldPlugin
  保留舊的 Antigravity 外掛。兩個版本會同時搶 Alt+Space 等熱鍵，除非你已在 Antigravity 停用它。

.PARAMETER InstallDir
  安裝位置，預設 %LOCALAPPDATA%\Programs\Flit。

.EXAMPLE
  powershell -ExecutionPolicy Bypass -File .\install.ps1
#>
[CmdletBinding()]
param(
    [switch]$NoAutoStart,
    [switch]$NoLaunch,
    [switch]$KeepOldPlugin,
    [string]$InstallDir = (Join-Path $env:LOCALAPPDATA 'Programs\Flit')
)

$ErrorActionPreference = 'Stop'
$InstallDir = $ExecutionContext.SessionState.Path.GetUnresolvedProviderPathFromPSPath($InstallDir).TrimEnd('\')
$Source = Join-Path $PSScriptRoot 'app'
$AppDir = Join-Path $InstallDir 'app'
$Python = Join-Path $AppDir '.venv\Scripts\python.exe'
$PythonW = Join-Path $AppDir '.venv\Scripts\pythonw.exe'
$Launcher = Join-Path $AppDir 'launcher.py'
$OldPlugin = Join-Path $env:USERPROFILE '.gemini\config\plugins\quick-chat'
$LegacySettings = Join-Path $env:USERPROFILE '.gemini\antigravity\sidecar_data\quick-chat\quick-chat\data\settings.json'
$DataDir = Join-Path $env:LOCALAPPDATA 'Flit'
$Shortcut = Join-Path ([Environment]::GetFolderPath('Programs')) 'Flit.lnk'

function Write-Step([string]$text) { Write-Host "`n> $text" -ForegroundColor Cyan }

function Stop-FlitProcesses([string]$root) {
    # Python processes started from $root: their executable is in its venv, or their
    # command line names a script in it. uv's venv pythonw.exe is a small trampoline
    # that starts the real interpreter as a child, so children are stopped too.
    # Launchers go first, so none of them restarts the app in between.
    $root = $root.TrimEnd('\') + '\' # (never a sibling such as "Flit2")
    $all = @(Get-CimInstance Win32_Process -Filter "Name='pythonw.exe' OR Name='python.exe'")
    $hit = @($all | Where-Object {
        ($_.ExecutablePath -and $_.ExecutablePath.StartsWith($root, [StringComparison]::OrdinalIgnoreCase)) -or
        ($_.CommandLine -and $_.CommandLine.IndexOf($root, [StringComparison]::OrdinalIgnoreCase) -ge 0)
    })
    $ids = @($hit | ForEach-Object { $_.ProcessId })
    $hit += @($all | Where-Object { ($ids -contains $_.ParentProcessId) -and ($ids -notcontains $_.ProcessId) })
    $ordered = @($hit | Sort-Object { if ($_.CommandLine -like '*launcher.py*') { 0 } else { 1 } })
    foreach ($p in $ordered) { Stop-Process -Id $p.ProcessId -Force -ErrorAction SilentlyContinue }
    return $ordered.Count
}

function Wait-FlitWebViewGone([double]$Seconds) {
    # The WebView2 processes still on Flit's profile ($DataDir\webview) after waiting up to
    # $Seconds for them.
    $profileDir = Join-Path $DataDir 'webview'
    $deadline = (Get-Date).AddSeconds($Seconds)
    while ($true) {
        $left = @(Get-CimInstance Win32_Process -Filter "Name='msedgewebview2.exe'" | Where-Object {
            $_.CommandLine -and $_.CommandLine.IndexOf($profileDir, [StringComparison]::OrdinalIgnoreCase) -ge 0
        })
        if ($left.Count -eq 0 -or (Get-Date) -ge $deadline) { return $left }
        Start-Sleep -Milliseconds 200
    }
}

function Wait-FlitWebView {
    # Flit's WebView2 processes leave on their own soon after Flit stops. Wait for them so the
    # next start finds the profile free (a WebView2 started while they still hold it fails
    # with 0x800700AA and the page never loads); stop stragglers.
    $left = @(Wait-FlitWebViewGone 5)
    if ($left.Count -eq 0) { return }
    foreach ($p in $left) { Stop-Process -Id $p.ProcessId -Force -ErrorAction SilentlyContinue }
    # Stop-Process returns before the process is gone, and a GPU process caught in a driver
    # call outlives it by far longer (one took 20-35 s).
    Write-Host '  等待 Flit 的 WebView2 程序結束（最多 60 秒）'
    $left = @(Wait-FlitWebViewGone 60)
    if ($left.Count -gt 0) {
        $pids = ($left | ForEach-Object { $_.ProcessId }) -join ', '
        Write-Warning "Flit 的 WebView2 程序（PID $pids）還沒結束：Flit 啟動後頁面可能載入失敗，若是如此請重新執行安裝。"
    }
}

function Invoke-AppPython([string[]]$arguments) {
    Push-Location $AppDir
    try {
        $out = & $Python @arguments
        if ($LASTEXITCODE -ne 0) { throw "python $($arguments -join ' ') 失敗（exit code $LASTEXITCODE）" }
        return $out
    } finally {
        Pop-Location
    }
}

Write-Host '=== Flit 安裝程式 ===' -ForegroundColor Cyan
if (-not (Test-Path (Join-Path $Source 'launcher.py'))) {
    throw "找不到 $Source\launcher.py：請在 Flit 專案的根目錄執行 install.ps1。"
}

# robocopy /MIR below empties $AppDir of anything else: never a folder that is not Flit's.
if ($InstallDir -eq $PSScriptRoot) { throw '安裝位置不能是專案資料夾本身，請用 -InstallDir 指定別的位置。' }
if ((Test-Path "$AppDir\*") -and -not (Test-Path $Launcher)) {
    throw "$AppDir 已有其他檔案，不是 Flit 的程式資料夾：請用 -InstallDir 指定別的位置。"
}

# An update keeps the login start as the user set it. (The shortcut is made near the end:
# without it the first install did not finish.)
$Update = (Test-Path $Launcher) -and (Test-Path $Shortcut)

Write-Step '檢查 uv'
if (-not (Get-Command uv -ErrorAction SilentlyContinue)) {
    throw '找不到 uv。請先安裝：powershell -ExecutionPolicy ByPass -c "irm https://astral.sh/uv/install.ps1 | iex"，再重新開啟終端機。'
}

Write-Step '停止執行中的 Flit'
$stopped = Stop-FlitProcesses $InstallDir
Wait-FlitWebView
Write-Host "  已停止 $stopped 個程序"
Start-Sleep -Milliseconds 300

Write-Step "複製程式到 $AppDir"
New-Item -ItemType Directory -Force -Path $AppDir | Out-Null
# /MIR removes files the new version no longer has; excluded folders (.venv) are kept.
& robocopy $Source $AppDir /MIR /NFL /NDL /NJH /NJS /NP `
    /XD .venv ui_src tests __pycache__ node_modules .pytest_cache `
    /XF *.log *.tmp *.pyc | Out-Null
if ($LASTEXITCODE -ge 8) { throw "複製檔案失敗（robocopy exit code $LASTEXITCODE）" }
Copy-Item (Join-Path $PSScriptRoot 'uninstall.ps1'), (Join-Path $PSScriptRoot 'LICENSE') $InstallDir -Force

Write-Step '建立 Python 3.12 環境並安裝套件'
Push-Location $AppDir
try {
    if (-not (Test-Path $Python)) {
        uv venv .venv --python 3.12 --quiet
        if ($LASTEXITCODE -ne 0) { throw 'uv venv 失敗' }
    }
    # The exact versions of the lock, each file checked against its SHA-256.
    uv pip install --python $Python --quiet --require-hashes -r requirements-lock.txt --build-constraints requirements-build.txt
    if ($LASTEXITCODE -ne 0) { throw '安裝 Python 套件失敗' }
} finally {
    Pop-Location
}

Write-Step '搬移舊版 Antigravity Quick Chat 的設定與歷史紀錄'
$moved = (Invoke-AppPython @('install_support.py', 'migrate')) -join ' '
switch -Wildcard ($moved) {
    'copied' { Write-Host "  已複製到 $DataDir（舊資料夾原地保留）" -ForegroundColor Green }
    'none' { Write-Host '  沒有舊版資料，略過' }
    'present' { Write-Host "  $DataDir 已有設定，不覆蓋" }
    default { Write-Warning "  $moved" }
}
$migrated = (-not (Test-Path $LegacySettings)) -or (Test-Path (Join-Path $DataDir 'settings.json'))

if (Test-Path $OldPlugin) {
    if ($KeepOldPlugin) {
        Write-Warning "保留舊外掛 $OldPlugin：請到 Antigravity 停用它，否則兩個版本會搶熱鍵。"
    } elseif (-not $migrated) {
        Write-Warning "設定還沒搬到 $DataDir，先保留舊外掛。確認後可重新執行安裝。"
    } else {
        Write-Step '移除舊的 Antigravity 外掛'
        # Antigravity restarts a stopped sidecar within milliseconds. Take away what it
        # starts first: a running executable can be renamed, and without its manifests
        # and interpreters the plugin cannot come back. Then stop it and delete the folder.
        $side = Join-Path $OldPlugin 'sidecars\quick-chat'
        foreach ($f in "$side\.venv\Scripts\pythonw.exe", "$side\.venv\Scripts\python.exe", "$side\sidecar.json", "$OldPlugin\plugin.json") {
            if (Test-Path $f) { Rename-Item $f -NewName ((Split-Path $f -Leaf) + '.disabled') -ErrorAction SilentlyContinue }
        }
        for ($i = 0; $i -lt 6 -and (Test-Path $OldPlugin); $i++) {
            [void](Stop-FlitProcesses $OldPlugin)
            Start-Sleep -Milliseconds 500
            # Antigravity may hold a folder open (renaming it fails), while deleting the
            # files inside, and then the emptied folders, still works.
            Get-ChildItem $OldPlugin -Force -ErrorAction SilentlyContinue |
                ForEach-Object { Remove-Item $_.FullName -Recurse -Force -ErrorAction SilentlyContinue }
            Remove-Item $OldPlugin -Recurse -Force -ErrorAction SilentlyContinue
        }
        if (Test-Path $OldPlugin) {
            $left = @(Get-ChildItem $OldPlugin -Recurse -Force -File -ErrorAction SilentlyContinue).Count
            if ($left -eq 0) { Write-Host "  已停用並清空；剩下的空資料夾在 Antigravity 重新啟動後可刪除：$OldPlugin" }
            else { Write-Warning "無法完全移除 $OldPlugin（$left 個檔案仍在使用中）：請關閉 Antigravity 後重新執行安裝。" }
        } else {
            Write-Host '  已移除' -ForegroundColor Green
        }
    }
}

Write-Step '建立開始選單捷徑'
$shell = New-Object -ComObject WScript.Shell
$lnk = $shell.CreateShortcut($Shortcut)
$lnk.TargetPath = $PythonW
$lnk.Arguments = "`"$Launcher`" --show"
$lnk.WorkingDirectory = $AppDir
$lnk.IconLocation = (Join-Path $AppDir 'assets\app.ico') + ',0'
$lnk.Description = 'Flit：隨叫隨到的桌面 AI 小窗'
$lnk.Save()
Write-Host "  $Shortcut"

Write-Step '開機自動啟動'
$state = (Invoke-AppPython @('install_support.py', 'autostart', $(if ($NoAutoStart) { 'off' } elseif ($Update) { 'keep' } else { 'on' }))) -join ''
Write-Host $(if ($state -eq 'on') { '  已開啟（可在 設定 → 視窗 關閉）' } else { '  未開啟' })

Write-Step '偵測 AI 引擎'
$engines = @(Invoke-AppPython @('install_support.py', 'engines'))
foreach ($line in $engines) {
    if ($line -like '+ *') { Write-Host "  [v] $($line.Substring(2))" -ForegroundColor Green }
    elseif ($line -like '- *') { Write-Host "  [ ] $($line.Substring(2))（未安裝）" -ForegroundColor DarkGray }
}
if ($engines -contains 'none') {
    Write-Warning '還沒有可用的 AI 引擎：安裝 Antigravity CLI（agy）、Claude Code 或 Codex 其中之一，或在 Flit 設定填入 Gemini / Claude API Key。'
}

if (-not $NoLaunch) {
    Start-Process -FilePath $PythonW -ArgumentList "`"$Launcher`" --show" -WorkingDirectory $AppDir
}

Write-Host "`nFlit 安裝完成！" -ForegroundColor Green
Write-Host '  Alt+Space  喚出 / 隱藏'
Write-Host '  Alt+E      反白文字後叫出動作列（翻譯、潤飾…）'
Write-Host '  Alt+Q      框選畫面（翻譯、朗讀、提問、編輯圖片）'
Write-Host '  Alt+W      切換視窗'
Write-Host "  程式：$InstallDir"
Write-Host "  資料：$DataDir"
Write-Host "  移除：powershell -ExecutionPolicy Bypass -File `"$InstallDir\uninstall.ps1`""
