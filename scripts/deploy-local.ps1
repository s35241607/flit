<#
.SYNOPSIS
  Sync this repo's app\ into the installed Flit, restart it and confirm it booted.

.DESCRIPTION
  1. robocopy app\ into %LOCALAPPDATA%\Programs\Flit\app (/MIR; keeps .venv; skips ui_src and tests)
  2. uv pip install -r requirements-lock.txt (exact versions, SHA-256 checked) into the installed
     venv (a no-op when nothing changed)
  3. remove stale __pycache__ folders in the installed app (outside .venv)
  4. stop Flit (launcher first, then the app and the interpreters uv's trampoline started),
     wait until its WebView2 processes have left the profile (Flit\webview), stopping any
     straggler, and start the launcher again, hidden
  5. wait up to -TimeoutSeconds for the new boot in %LOCALAPPDATA%\Flit\flit.log:
     "webview started", the toggle and translate hotkeys registered, and "page ready" (the
     page loaded and called Python; the switch hotkey is optional: its status is only
     reported). If WebView2 fails to initialise, Flit is stopped and started once more.
     Prints the new log lines and exits 1 if the boot is not confirmed.

  Build the UI first (pnpm build in app\ui_src): this copies ui\index.html as it is on disk.
  Run install.ps1 once before the first deploy.

  Run it from a real terminal: a sandboxed or packaged agent host may redirect writes
  under %LOCALAPPDATA% to its own private copy, which the installed Flit never sees.

.EXAMPLE
  .\scripts\deploy-local.ps1
.EXAMPLE
  .\scripts\deploy-local.ps1 -NoRestart
#>
[CmdletBinding()]
param(
    [switch]$NoRestart,
    [int]$TimeoutSeconds = 30,
    [string]$InstallDir = (Join-Path $env:LOCALAPPDATA 'Programs\Flit')
)

$ErrorActionPreference = 'Stop'
$InstallDir = $ExecutionContext.SessionState.Path.GetUnresolvedProviderPathFromPSPath($InstallDir).TrimEnd('\')
$repo = Split-Path -Parent $PSScriptRoot
$source = Join-Path $repo 'app'
$dest = Join-Path $InstallDir 'app'
$python = Join-Path $dest '.venv\Scripts\python.exe'
$pythonw = Join-Path $dest '.venv\Scripts\pythonw.exe'
$launcher = Join-Path $dest 'launcher.py'
$log = Join-Path $env:LOCALAPPDATA 'Flit\flit.log'

if (-not (Test-Path (Join-Path $source 'launcher.py'))) { throw "Not the repo root: $repo" }
if (-not (Test-Path $python)) { throw "Flit is not installed at $InstallDir (run install.ps1 first)" }

Write-Host "Syncing $source -> $dest"
& robocopy $source $dest /MIR /NFL /NDL /NJH /NJS /NP `
    /XD .venv ui_src tests __pycache__ node_modules .pytest_cache `
    /XF *.log *.tmp *.pyc | Out-Null
$rc = $LASTEXITCODE
if ($rc -ge 8) { throw "robocopy failed with exit code $rc" }
Write-Host "  robocopy exit code $rc (0-7 = success)"
Copy-Item (Join-Path $repo 'uninstall.ps1') $InstallDir -Force

uv pip install --python $python --quiet --require-hashes -r (Join-Path $dest 'requirements-lock.txt') `
    --build-constraints (Join-Path $dest 'requirements-build.txt')
if ($LASTEXITCODE -ne 0) { throw 'uv pip install failed' }

Get-ChildItem $dest -Directory -Recurse -Filter __pycache__ -ErrorAction SilentlyContinue |
    Where-Object { $_.FullName -notlike "*\.venv\*" } |
    ForEach-Object { Remove-Item -Recurse -Force $_.FullName }

if ($NoRestart) {
    Write-Host 'Synced. Restart skipped (-NoRestart).'
    exit 0
}

# Flit's WebView2 processes run on its kept profile, Flit\webview.
$profileDir = Join-Path $env:LOCALAPPDATA 'Flit\webview'
# How long a WebView2 process may take to leave after Stop-Process. A GPU process caught in a
# driver call outlives it: one took 20-35 s, longer than the 5 s this used to allow.
$StragglerWaitSeconds = 60

function Get-FlitWebView {
    @(Get-CimInstance Win32_Process -Filter "Name='msedgewebview2.exe'" | Where-Object {
        $_.CommandLine -and $_.CommandLine.IndexOf($profileDir, [StringComparison]::OrdinalIgnoreCase) -ge 0
    })
}

function Wait-FlitWebViewGone([double]$Seconds) {
    # The WebView2 processes still on Flit's profile after waiting up to $Seconds for them.
    $deadline = (Get-Date).AddSeconds($Seconds)
    while ($true) {
        $left = @(Get-FlitWebView)
        if ($left.Count -eq 0 -or (Get-Date) -ge $deadline) { return $left }
        Start-Sleep -Milliseconds 200
    }
}

function Stop-Flit {
    # Flit only: the python(w) processes whose executable or command line is in the install
    # dir, plus their children (uv's venv trampoline starts a second interpreter). Other
    # pythonw apps may be running. Launchers go first, so none restarts the app in between.
    $root = "$InstallDir\" # (never a sibling such as "Flit2")
    $all = @(Get-CimInstance Win32_Process -Filter "Name='pythonw.exe' OR Name='python.exe'")
    $hit = @($all | Where-Object {
        ($_.ExecutablePath -and $_.ExecutablePath.StartsWith($root, [StringComparison]::OrdinalIgnoreCase)) -or
        ($_.CommandLine -and $_.CommandLine.IndexOf($root, [StringComparison]::OrdinalIgnoreCase) -ge 0)
    })
    $ids = @($hit | ForEach-Object { $_.ProcessId })
    $hit += @($all | Where-Object { ($ids -contains $_.ParentProcessId) -and ($ids -notcontains $_.ProcessId) })
    foreach ($p in @($hit | Sort-Object { if ($_.CommandLine -like '*launcher.py*') { 0 } else { 1 } })) {
        Write-Host "  stopping $($p.Name) PID $($p.ProcessId)"
        Stop-Process -Id $p.ProcessId -Force -ErrorAction SilentlyContinue
    }
    Start-Sleep -Milliseconds 500
    # Flit's WebView2 processes leave soon after the host. A WebView2 started while they
    # still hold the profile fails to initialise (0x800700AA, "resource in use") and the
    # page never loads, so the next start waits for them, and stops any straggler.
    $left = @(Wait-FlitWebViewGone 5)
    if ($left.Count -eq 0) { return }
    foreach ($p in $left) {
        Write-Host "  stopping $($p.Name) PID $($p.ProcessId) (still on Flit's WebView2 profile)"
        Stop-Process -Id $p.ProcessId -Force -ErrorAction SilentlyContinue
    }
    # Stop-Process returns before the process is gone: start nothing until they all are.
    Write-Host "  waiting up to $StragglerWaitSeconds s for them to exit"
    $t0 = Get-Date
    $left = @(Wait-FlitWebViewGone $StragglerWaitSeconds)
    if ($left.Count -gt 0) {
        throw "WebView2 processes still hold $profileDir (PID $(($left | ForEach-Object { $_.ProcessId }) -join ', ')): Flit not started"
    }
    Write-Host ('  gone after {0:N1} s' -f ((Get-Date) - $t0).TotalSeconds)
}

function Read-NewLog([long]$From) {
    # What the log gained since byte $From; the whole log if it rotated meanwhile.
    if (-not (Test-Path $log)) { return '' }
    $len = (Get-Item $log).Length
    $start = if ($len -lt $From) { 0 } else { $From }
    $fs = [IO.File]::Open($log, 'Open', 'Read', 'ReadWrite')
    try {
        [void]$fs.Seek($start, 'Begin')
        return (New-Object IO.StreamReader($fs, [Text.Encoding]::UTF8)).ReadToEnd()
    } finally {
        $fs.Dispose()
    }
}

function Get-BootState([string]$Text) {
    # 'failed': WebView2 did not initialise. 'ok': the host started, the toggle and translate
    # hotkeys registered, and the page loaded and called Python ("page ready"; "webview
    # started" is written before WebView2 has initialised). Anything else: 'pending'.
    if ($Text -match 'WebView2 initialization failed') { return 'failed' }
    if ($Text -match 'webview started' -and
        $Text -match "hotkey statuses: \{'toggle': \(True, None\), 'translate': \(True, None\)" -and
        $Text -match '\] page ready') { return 'ok' }
    return 'pending'
}

function Get-BootMissing([string]$Text) {
    # What a boot that is not confirmed still lacks, for the timeout message.
    $missing = @()
    if ($Text -notmatch 'webview started') { $missing += "'webview started'" }
    if ($Text -notmatch "hotkey statuses: \{'toggle': \(True, None\), 'translate': \(True, None\)") {
        $missing += 'toggle and translate hotkeys registered'
    }
    if ($Text -notmatch '\] page ready') { $missing += "'page ready' (the page never called Python)" }
    $missing -join ', '
}

function Get-WebViewError([string]$Text) {
    # The failure line and the exception under it, e.g. "(0x800700AA): ...".
    $lines = @($Text -split "`r?`n")
    for ($i = 0; $i -lt $lines.Count; $i++) {
        if ($lines[$i] -match 'WebView2 initialization failed') {
            $next = if ($i + 1 -lt $lines.Count) { $lines[$i + 1].Trim() } else { '' }
            return ($lines[$i].Trim() -replace '^\S+ \S+ \[\w+\] ', '') + " $next"
        }
    }
    ''
}

function Start-Flit {
    # Starts the launcher, hidden, and waits up to -TimeoutSeconds for the boot to be
    # confirmed or to fail. Returns the state and what the new process wrote to the log.
    $from = if (Test-Path $log) { (Get-Item $log).Length } else { 0 }
    Start-Process -FilePath $pythonw -ArgumentList "`"$launcher`"" -WorkingDirectory $dest
    $deadline = (Get-Date).AddSeconds($TimeoutSeconds)
    $fresh = ''
    while ((Get-Date) -lt $deadline) {
        Start-Sleep -Milliseconds 500
        $fresh = Read-NewLog $from
        $state = Get-BootState $fresh
        if ($state -ne 'pending') { return @{ State = $state; Log = $fresh } }
    }
    @{ State = 'timeout'; Log = $fresh }
}

Stop-Flit
$boot = Start-Flit
if ($boot.State -eq 'failed') {
    # Seen when the previous WebView2 had not let go of the profile yet: start once more.
    Write-Warning "WebView2 did not start: $(Get-WebViewError $boot.Log)"
    Write-Host 'Stopping Flit and starting it once more'
    Stop-Flit
    $boot = Start-Flit
}

$fresh = $boot.Log
if ($boot.State -eq 'ok') {
    $started = ($fresh -split "`n" | Select-String 'webview started' | Select-Object -First 1).Line.Trim()
    Write-Host "Restarted OK: $started"
    Write-Host '  page loaded; hotkeys: toggle and translate registered'
    # The switch hotkey may be turned off ("") or taken by another program.
    if ($fresh -match "'switch': \(True, None\)") {
        Write-Host '  switch hotkey registered'
    } elseif ($fresh -match "'switch': \((False, [^)]*)\)") {
        Write-Host "  switch hotkey not registered: ($($Matches[1]))"
    }
    exit 0
}

if ($boot.State -eq 'failed') {
    Write-Warning "WebView2 did not start again: $(Get-WebViewError $fresh)"
} else {
    Write-Warning "Boot not confirmed within $TimeoutSeconds s. Missing: $(Get-BootMissing $fresh)"
}
Write-Host 'New log lines:'
if ($fresh) { $fresh -split "`r?`n" | Where-Object { $_ } | Select-Object -Last 30 | ForEach-Object { Write-Host "  $_" } }
else { Write-Host '  (nothing written yet)' }
exit 1
