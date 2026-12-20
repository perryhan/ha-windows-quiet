<#
.SYNOPSIS
  One-shot setup for the Windows quiet-mode bridge, activity guard and watchdog.
.DESCRIPTION
  - detects pythonw.exe / python.exe
  - optionally writes the LAN allow-list and listening port into lan-proxy.py
  - saves the Python path and port for the watchdog
  - registers one per-minute watchdog task (WindowsQuietWatchdog) that keeps
    the bridge, LAN proxy and activity guard alive
  - runs the watchdog immediately and checks /quiet/status
.PARAMETER Allow
  IPs allowed to reach the LAN port, usually the Home Assistant host.
.PARAMETER Port
  LAN port for lan-proxy.py. Default 8765. The internal bridge port stays 8766.
.PARAMETER Uninstall
  Remove the quiet scheduled tasks instead of installing (processes keep running).
.EXAMPLE
  powershell -ExecutionPolicy Bypass -File install.ps1 -Allow 192.168.1.10
#>
[CmdletBinding()]
param(
  [string[]]$Allow = @(),
  [ValidateRange(1,65535)][int]$Port = 8765,
  [switch]$Uninstall
)
$ErrorActionPreference = 'Stop'
$here = Split-Path -Parent $MyInvocation.MyCommand.Path
$proxy = Join-Path $here 'lan-proxy.py'
$watchdogVbs = Join-Path $here 'quiet-watchdog.vbs'
$pythonPathFile = Join-Path $here 'quiet-python.path'
$portFile = Join-Path $here 'quiet-proxy.port'
$taskWatchdog = 'WindowsQuietWatchdog'
$legacyTasks = @('WindowsQuietBridge', 'WindowsQuietLanProxy', 'WindowsQuietGuard')

if ($Uninstall) {
  foreach ($t in @($taskWatchdog) + $legacyTasks) {
    if (Get-ScheduledTask -TaskName $t -ErrorAction SilentlyContinue) {
      & schtasks.exe /Delete /TN $t /F *> $null
      if ($LASTEXITCODE -eq 0) { Write-Host "removed task: $t" }
    }
  }
  return
}

$required = @('lan-proxy.py', 'ha-bridge.vbs', 'ha-bridge.ps1', 'audio-control.ps1', 'metrics.ps1', 'quiet-activity-guard.vbs', 'quiet-activity-guard.ps1', 'quiet-return-popup.ps1', 'quiet-busy-popup.ps1', 'quiet-popup-guard.ps1', 'quiet-watchdog.vbs', 'quiet-watchdog.ps1')
foreach ($name in $required) {
  $path = Join-Path $here $name
  if (-not (Test-Path -LiteralPath $path)) { throw "missing file: $path" }
}

# Prefer a real interpreter from an official python.org installation.
$py = $null
foreach ($base in @((Join-Path $env:LOCALAPPDATA 'Programs\Python'), $env:ProgramFiles)) {
  if (-not $py -and $base -and (Test-Path -LiteralPath $base)) {
    $dirs = @(Get-ChildItem -LiteralPath $base -Directory -Filter 'Python*' -ErrorAction SilentlyContinue | Sort-Object Name -Descending)
    foreach ($dir in $dirs) {
      foreach ($exe in @('pythonw.exe', 'python.exe')) {
        $candidate = Join-Path $dir.FullName $exe
        if (-not $py -and (Test-Path -LiteralPath $candidate)) { $py = $candidate }
      }
    }
  }
}
if (-not $py) {
  foreach ($name in @('pythonw.exe', 'python.exe')) {
    $cmd = Get-Command $name -ErrorAction SilentlyContinue | Select-Object -First 1
    if (-not $py -and $cmd -and $cmd.Source -and (Test-Path -LiteralPath $cmd.Source)) { $py = $cmd.Source }
  }
}
if (-not $py) { throw 'Python 3 not found; install it from python.org and enable Add python.exe to PATH' }
Write-Host "python : $py"

if ($Allow.Count -gt 0) {
  $list = @($Allow | ForEach-Object { $_.Trim() } | Where-Object { $_ } | Sort-Object -Unique)
  if ($list.Count -gt 0) {
    $literal = ($list | ForEach-Object { "'$_'" }) -join ', '
    $text = Get-Content -Raw -LiteralPath $proxy
    $text = [regex]::Replace($text, 'ALLOW = \([^)]*\)', "ALLOW = ($literal)")
    $text = [regex]::Replace($text, 'LISTEN_PORT = \d+', "LISTEN_PORT = $Port")
    [System.IO.File]::WriteAllText($proxy, $text, (New-Object System.Text.UTF8Encoding($false)))
    Write-Host "allow  : $($list -join ', ')   port: $Port"
  }
}

$utf8NoBom = New-Object System.Text.UTF8Encoding($false)
[System.IO.File]::WriteAllText($pythonPathFile, $py, $utf8NoBom)
[System.IO.File]::WriteAllText($portFile, [string]$Port, $utf8NoBom)

# Replace the old ONLOGON tasks with a single self-healing per-minute task.
# Query through the ScheduledTasks module: absent legacy tasks must not be an error.
foreach ($t in $legacyTasks) {
  if (Get-ScheduledTask -TaskName $t -ErrorAction SilentlyContinue) {
    & schtasks.exe /Delete /TN $t /F *> $null
  }
}
& schtasks.exe /Create /TN $taskWatchdog /SC MINUTE /MO 1 /RL LIMITED /F /TR ('wscript.exe //nologo "' + $watchdogVbs + '"') | Out-Null
if ($LASTEXITCODE -ne 0) { throw "could not register scheduled task $taskWatchdog (exit $LASTEXITCODE)" }
Write-Host "task   : $taskWatchdog (every minute)"

# Start the watchdog now; it starts the bridge, proxy and guard if needed.
# Do not wait for wscript: its watchdog keeps running in the background.
Start-Process -FilePath 'wscript.exe' -ArgumentList ('//nologo "' + $watchdogVbs + '"') -WindowStyle Hidden
$status = $null
for ($i = 0; $i -lt 15 -and -not $status; $i++) {
  try {
    $r = Invoke-WebRequest -Uri "http://127.0.0.1:$Port/quiet/status" -UseBasicParsing -TimeoutSec 5 -ErrorAction Stop
    $status = $r.Content.Trim()
  } catch { Start-Sleep -Seconds 1 }
}
if ($status) { Write-Host "status : $status" }
else { Write-Warning "bridge did not answer yet; see quiet-watchdog.log in $here" }
$stateFile = Join-Path $here 'quiet-watchdog-state.json'
if (Test-Path -LiteralPath $stateFile) {
  $st = Get-Content -Raw -LiteralPath $stateFile | ConvertFrom-Json
  Write-Host ("health : bridge={0} proxy={1} guard={2}" -f $st.bridgeHealthy, $st.proxyHealthy, $st.guardHealthy)
}
