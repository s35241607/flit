<#
.SYNOPSIS
  移除 Flit。

.DESCRIPTION
  停止 Flit，刪除程式資料夾（%LOCALAPPDATA%\Programs\Flit）、開始選單捷徑與開機自動啟動項目。
  設定、歷史紀錄與擴充外掛（%LOCALAPPDATA%\Flit）預設保留，加上 -RemoveData 才會一併刪除。

.PARAMETER RemoveData
  連同設定、歷史紀錄、擴充外掛與記錄檔一起刪除（無法復原）。

.EXAMPLE
  powershell -ExecutionPolicy Bypass -File "$env:LOCALAPPDATA\Programs\Flit\uninstall.ps1"
#>
[CmdletBinding()]
param(
    [switch]$RemoveData,
    [string]$InstallDir = (Join-Path $env:LOCALAPPDATA 'Programs\Flit')
)

$ErrorActionPreference = 'Stop'
$DataDir = Join-Path $env:LOCALAPPDATA 'Flit'
$Shortcut = Join-Path ([Environment]::GetFolderPath('Programs')) 'Flit.lnk'
$StartupEntry = Join-Path ([Environment]::GetFolderPath('Startup')) 'Flit.vbs'

Write-Host '=== 移除 Flit ===' -ForegroundColor Cyan

# Same rule as install.ps1: Flit's Python processes and the interpreters they started.
$all = @(Get-CimInstance Win32_Process -Filter "Name='pythonw.exe' OR Name='python.exe'")
$hit = @($all | Where-Object {
    ($_.ExecutablePath -and $_.ExecutablePath.StartsWith($InstallDir, [StringComparison]::OrdinalIgnoreCase)) -or
    ($_.CommandLine -and $_.CommandLine.IndexOf($InstallDir, [StringComparison]::OrdinalIgnoreCase) -ge 0)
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
    Remove-Item $InstallDir -Recurse -Force
    Write-Host "  已刪除 $InstallDir"
}

if ($RemoveData) {
    if (Test-Path $DataDir) { Remove-Item $DataDir -Recurse -Force; Write-Host "  已刪除 $DataDir" }
} elseif (Test-Path $DataDir) {
    Write-Host "  保留設定與歷史紀錄：$DataDir（要一併刪除請加上 -RemoveData）"
}

Write-Host "`nFlit 已移除。" -ForegroundColor Green
