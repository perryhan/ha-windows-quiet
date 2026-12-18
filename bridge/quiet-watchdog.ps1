# Windows Quiet self-healing watchdog. ASCII-only for Windows PowerShell 5.1.
$ErrorActionPreference = 'Stop'
$here = Split-Path -Parent $MyInvocation.MyCommand.Path
$log = Join-Path $here 'quiet-watchdog.log'
$stateFile = Join-Path $here 'quiet-watchdog-state.json'
$bridgeVbs = Join-Path $here 'ha-bridge.vbs'
$proxyScript = Join-Path $here 'lan-proxy.py'
$pythonPathFile = Join-Path $here 'quiet-python.path'
$proxyPort = 8765
$portFile = Join-Path $here 'quiet-proxy.port'
if (Test-Path -LiteralPath $portFile) {
  try {
    $n = 0
    if ([int]::TryParse((Get-Content -LiteralPath $portFile -Raw -ErrorAction Stop).Trim(), [ref]$n) -and $n -ge 1 -and $n -le 65535) { $proxyPort = $n }
  } catch {}
}
$guardVbs = Join-Path $here 'quiet-activity-guard.vbs'
$guardHeartbeat = Join-Path $here 'quiet-activity-guard.json'

function Resolve-Python {
  # The installer writes quiet-python.path so the scheduled task does not depend on PATH.
  if (Test-Path -LiteralPath $pythonPathFile) {
    try {
      $saved = (Get-Content -LiteralPath $pythonPathFile -Raw -ErrorAction Stop).Trim()
      if ($saved -and (Test-Path -LiteralPath $saved)) { return $saved }
    } catch {}
  }
  foreach ($name in @('pythonw.exe', 'python.exe')) {
    $cmd = Get-Command $name -ErrorAction SilentlyContinue | Select-Object -First 1
    if ($cmd -and $cmd.Source) { return $cmd.Source }
  }
  return ''
}
$python = Resolve-Python

function Write-WLog([string]$m) {
  try { Add-Content -LiteralPath $log -Value ((Get-Date -Format 'yyyy-MM-dd HH:mm:ss') + ' ' + $m) -Encoding ASCII } catch {}
}
function Test-Bridge {
  try {
    $r = Invoke-WebRequest -Uri 'http://127.0.0.1:8766/quiet/status' -UseBasicParsing -TimeoutSec 4 -ErrorAction Stop
    return ($r.StatusCode -eq 200 -and $r.Content -match '^(ON|OFF)')
  } catch { return $false }
}
function Test-Proxy {
  try {
    $null = Invoke-WebRequest -Uri ('http://127.0.0.1:' + $proxyPort + '/quiet/status') -UseBasicParsing -TimeoutSec 4 -ErrorAction Stop
    return $true
  } catch {
    try {
      if ($_.Exception.Response) {
        $code = [int]$_.Exception.Response.StatusCode
        if ($code -eq 200 -or $code -eq 502) { return $true }
      }
    } catch {}
    return $false
  }
}
function Test-Guard {
  try {
    if (-not (Test-Path -LiteralPath $guardHeartbeat)) { return $false }
    $hb = Get-Content -LiteralPath $guardHeartbeat -Raw -ErrorAction Stop | ConvertFrom-Json
    return (((Get-Date) - [datetime]$hb.last_seen).TotalSeconds -le 15)
  } catch { return $false }
}
function Start-Guard {
  if (-not (Test-Path -LiteralPath $guardVbs)) { Write-WLog 'guard-launcher-missing'; return $false }
  try {
    $wscript = Join-Path $env:SystemRoot 'System32\wscript.exe'
    Start-Process -FilePath $wscript -ArgumentList ('//nologo "' + $guardVbs + '"') -WindowStyle Hidden | Out-Null
  } catch { Write-WLog ('guard-spawn-error ' + $_.Exception.Message); return $false }
  for ($i = 0; $i -lt 16; $i++) { Start-Sleep -Milliseconds 500; if (Test-Guard) { return $true } }
  return $false
}
function Stop-BadGuard {
  try {
    if (-not (Test-Path -LiteralPath $guardHeartbeat)) { return }
    $hb = Get-Content -LiteralPath $guardHeartbeat -Raw -ErrorAction Stop | ConvertFrom-Json
    if ($null -eq $hb.pid) { return }
    $gpid = [int]$hb.pid
    $ci = Get-CimInstance Win32_Process -Filter ('ProcessId=' + $gpid) -ErrorAction SilentlyContinue
    if ($ci -and $ci.CommandLine -and $ci.CommandLine.ToLower().Contains('quiet-activity-guard.ps1')) {
      Stop-Process -Id $gpid -Force -ErrorAction Stop
      Write-WLog ('stopped-stale-guard pid=' + $gpid)
      Start-Sleep -Milliseconds 600
    }
  } catch {}
}
function Get-ListenerPid([int]$port) {
  try {
    $c = Get-NetTCPConnection -LocalPort $port -State Listen -ErrorAction Stop | Select-Object -First 1
    if ($c) { return [int]$c.OwningProcess }
  } catch {}
  return 0
}
function Stop-BadListener([int]$port, [string]$needle) {
  $listener = Get-ListenerPid $port
  if ($listener -le 0) { return $true }
  $ci = Get-CimInstance Win32_Process -Filter ('ProcessId=' + $listener) -ErrorAction SilentlyContinue
  if ($ci -and $ci.CommandLine -and $ci.CommandLine.ToLower().Contains($needle.ToLower())) {
    Stop-Process -Id $listener -Force -ErrorAction Stop
    Write-WLog ('stopped-unhealthy port=' + $port + ' pid=' + $listener)
    Start-Sleep -Milliseconds 800
    return $true
  }
  Write-WLog ('refuse-stop port=' + $port + ' pid=' + $listener + ' reason=unexpected-command')
  return $false
}
function Start-Bridge {
  if (-not (Test-Path -LiteralPath $bridgeVbs)) { Write-WLog 'bridge-launcher-missing'; return $false }
  try {
    $wscript = Join-Path $env:SystemRoot 'System32\wscript.exe'
    Start-Process -FilePath $wscript -ArgumentList ('//nologo "' + $bridgeVbs + '"') -WindowStyle Hidden | Out-Null
  } catch { Write-WLog ('bridge-spawn-error ' + $_.Exception.Message); return $false }
  for ($i = 0; $i -lt 16; $i++) { Start-Sleep -Milliseconds 500; if (Test-Bridge) { return $true } }
  return $false
}
function Start-Proxy {
  if (-not (Test-Path -LiteralPath $proxyScript)) { Write-WLog 'proxy-script-missing'; return $false }
  if (-not $python -or -not (Test-Path -LiteralPath $python)) { Write-WLog 'python-missing'; return $false }
  try {
    Start-Process -FilePath $python -ArgumentList ('"' + $proxyScript + '"') -WorkingDirectory $here -WindowStyle Hidden | Out-Null
  } catch { Write-WLog ('proxy-spawn-error ' + $_.Exception.Message); return $false }
  for ($i = 0; $i -lt 12; $i++) { Start-Sleep -Milliseconds 500; if (Test-Proxy) { return $true } }
  return $false
}

$mutex = New-Object System.Threading.Mutex($false, 'Local\WindowsQuietWatchdog')
$acquired = $false
try { $acquired = $mutex.WaitOne(0) } catch {}
if (-not $acquired) { exit 0 }
try {
  $bridgeOk = Test-Bridge
  $proxyOk = Test-Proxy
  $guardOk = Test-Guard
  $restarted = @()
  if (-not $proxyOk) {
    Write-WLog 'proxy-unhealthy'
    if (Stop-BadListener 8765 'lan-proxy.py') {
      if (Start-Proxy) { $proxyOk = $true; $restarted += 'proxy' } else { Write-WLog 'proxy-restart-failed' }
    }
  }
  if (-not $bridgeOk) {
    Write-WLog 'bridge-unhealthy'
    if (Stop-BadListener 8766 'ha-bridge.ps1') {
      if (Start-Bridge) { $bridgeOk = $true; $restarted += 'bridge' } else { Write-WLog 'bridge-restart-failed' }
    }
  }
  if (-not $guardOk) {
    Write-WLog 'guard-unhealthy'
    Stop-BadGuard
    if (Start-Guard) { $guardOk = $true; $restarted += 'guard' } else { Write-WLog 'guard-restart-failed' }
  }
  $prevRuns = 0; $prevRestarts = 0; $lastRestart = $null
  if (Test-Path -LiteralPath $stateFile) {
    try {
      $prev = Get-Content -LiteralPath $stateFile -Raw | ConvertFrom-Json
      $prevRuns = [int]$prev.runs; $prevRestarts = [int]$prev.restarts; $lastRestart = $prev.lastRestart
    } catch {}
  }
  $now = Get-Date -Format o
  if ($restarted.Count -gt 0) {
    $prevRestarts += 1; $lastRestart = $now
    Write-WLog ('restarted=' + ($restarted -join ','))
  }
  $state = [ordered]@{ lastCheck = $now; runs = ($prevRuns + 1); bridgeHealthy = $bridgeOk; proxyHealthy = $proxyOk; guardHealthy = $guardOk; restarts = $prevRestarts; lastRestart = $lastRestart }
  $state | ConvertTo-Json | Set-Content -LiteralPath $stateFile -Encoding UTF8
} catch {
  Write-WLog ('watchdog-error ' + $_.Exception.Message)
} finally {
  try { $mutex.ReleaseMutex() } catch {}
  $mutex.Dispose()
}
