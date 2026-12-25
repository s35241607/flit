<#
.SYNOPSIS
  移除 Flit。

.DESCRIPTION
  停止 Flit，刪除程式資料夾（%LOCALAPPDATA%\Programs\Flit）、開始選單捷徑與開機自動啟動項目。
  設定、歷史紀錄與擴充外掛（%LOCALAPPDATA%\Flit）預設保留，加上 -RemoveData 才會一併刪除。

.PARAMETER RemoveData
  連同設定、歷史紀錄、擴充外掛與記錄檔一起刪除（無法復原）。

.PARAMETER InstallDir
  要移除的安裝位置。預設是這個腳本所在的安裝資料夾，否則是 %LOCALAPPDATA%\Programs\Flit。

.EXAMPLE
  powershell -ExecutionPolicy Bypass -File "$env:LOCALAPPDATA\Programs\Flit\uninstall.ps1"
#>
[CmdletBinding()]
param(
    [switch]$RemoveData,
    [string]$InstallDir
)

$ErrorActionPreference = 'Stop'

function Test-Checkout([string]$Dir) {
    # The source of Flit (this script is there too), never an installed copy.
    (Test-Path (Join-Path $Dir 'install.ps1')) -or (Test-Path (Join-Path $Dir '.git'))
}

function Resolve-InstallDir([string]$Given, [string]$Here) {
    # install.ps1 -InstallDir puts this script beside the copy it belongs to.
    if ($Given) { $dir = $ExecutionContext.SessionState.Path.GetUnresolvedProviderPathFromPSPath($Given) }
    elseif ((Test-Path (Join-Path $Here 'app\launcher.py')) -and -not (Test-Checkout $Here)) { $dir = $Here }
    else { $dir = Join-Path $env:LOCALAPPDATA 'Programs\Flit' }
    $dir = $dir.TrimEnd('\')
    if (Test-Checkout $dir) { throw "$dir 是 Flit 的原始碼資料夾，不是安裝位置，沒有移除任何東西。" }
    if ((Test-Path "$dir\*") -and -not (Test-Path (Join-Path $dir 'app\launcher.py'))) {
        throw "$dir 不是 Flit 的安裝資料夾，沒有移除任何東西。"
    }
    $dir
}

function Remove-InstalledFiles([string]$Dir) {
    # Only what install.ps1 put there; the folder itself once nothing else is in it.
    # launcher.py goes last: with it, a removal that was interrupted can be run again.
    if (-not (Test-Path $Dir)) { return }
    $app = Join-Path $Dir 'app'
    Get-ChildItem $app -Force | Where-Object { $_.Name -ne 'launcher.py' } | Remove-Item -Recurse -Force
    foreach ($name in 'LICENSE', 'uninstall.ps1') {
        $file = Join-Path $Dir $name
        if (Test-Path $file) { Remove-Item $file -Force }
    }
    Remove-Item $app -Recurse -Force
    if (Get-ChildItem $Dir -Force) { Write-Host "  $Dir 還有其他檔案，保留資料夾" }
    else { Remove-Item $Dir -Force }
}

$InstallDir = Resolve-InstallDir $InstallDir $PSScriptRoot
$DataDir = Join-Path $env:LOCALAPPDATA 'Flit'
$Shortcut = Join-Path ([Environment]::GetFolderPath('Programs')) 'Flit.lnk'
$StartupEntry = Join-Path ([Environment]::GetFolderPath('Startup')) 'Flit.vbs'

Write-Host '=== 移除 Flit ===' -ForegroundColor Cyan

# Same rule as install.ps1: Flit's Python processes and the interpreters they started.
$root = "$InstallDir\" # (never a sibling such as "Flit2")
$all = @(Get-CimInstance Win32_Process -Filter "Name='pythonw.exe' OR Name='python.exe'")
$hit = @($all | Where-Object {
    ($_.ExecutablePath -and $_.ExecutablePath.StartsWith($root, [StringComparison]::OrdinalIgnoreCase)) -or
    ($_.CommandLine -and $_.CommandLine.IndexOf($root, [StringComparison]::OrdinalIgnoreCase) -ge 0)
})
$ids = @($hit | ForEach-Object { $_.ProcessId })
$hit += @($all | Where-Object { ($ids -contains $_.ParentProcessId) -and ($ids -notcontains $_.ProcessId) })
foreach ($p in @($hit | Sort-Object { if ($_.CommandLine -like '*launcher.py*') { 0 } else { 1 } })) {
    Stop-Process -Id $p.ProcessId -Force -ErrorAction SilentlyContinue
}
Start-Sleep -Milliseconds 500
# Flit's WebView2 processes (profile in $DataDir\webview) leave soon after Flit; wait so
# -RemoveData can delete the profile, and stop any straggler.
$profileDir = Join-Path $DataDir 'webview'
function Wait-FlitWebViewGone([double]$Seconds) {
    # The WebView2 processes still on Flit's profile after waiting up to $Seconds for them.
    $deadline = (Get-Date).AddSeconds($Seconds)
    while ($true) {
        $left = @(Get-CimInstance Win32_Process -Filter "Name='msedgewebview2.exe'" | Where-Object {
            $_.CommandLine -and $_.CommandLine.IndexOf($profileDir, [StringComparison]::OrdinalIgnoreCase) -ge 0
        })
        if ($left.Count -eq 0 -or (Get-Date) -ge $deadline) { return $left }
        Start-Sleep -Milliseconds 200
    }
}
$left = @(Wait-FlitWebViewGone 5)
if ($left.Count -gt 0) {
    foreach ($p in $left) { Stop-Process -Id $p.ProcessId -Force -ErrorAction SilentlyContinue }
    # Stop-Process returns before the process is gone, and a GPU process caught in a driver
    # call outlives it by far longer (one took 20-35 s).
    Write-Host '  等待 Flit 的 WebView2 程序結束（最多 60 秒）'
    [void](Wait-FlitWebViewGone 60)
}

foreach ($file in $Shortcut, $StartupEntry) {
    if (Test-Path $file) { Remove-Item $file -Force; Write-Host "  已刪除 $file" }
}

if (Test-Path $InstallDir) {
    # This script may be running from inside the folder it deletes.
    Set-Location $env:TEMP
    Remove-InstalledFiles $InstallDir
    Write-Host "  已刪除 $InstallDir"
}

if ($RemoveData) {
    if (Test-Path $DataDir) { Remove-Item $DataDir -Recurse -Force; Write-Host "  已刪除 $DataDir" }
} elseif (Test-Path $DataDir) {
    Write-Host "  保留設定與歷史紀錄：$DataDir（要一併刪除請加上 -RemoveData）"
}

Write-Host "`nFlit 已移除。" -ForegroundColor Green
