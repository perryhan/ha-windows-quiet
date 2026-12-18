# Windows Quiet activity guard. ASCII-only for Windows PowerShell 5.1.
# Reads keyboard/mouse idle time for the return-to-desk reminder.
# Observation only: it never changes power limits, mute, or volume.
param([int]$Port = 8766)
$ErrorActionPreference = 'Stop'
$here = Split-Path -Parent $MyInvocation.MyCommand.Path
$guardConfigFile = Join-Path $here 'quiet-guard.json'
$heartFile = Join-Path $here 'quiet-activity-guard.json'
$logFile = Join-Path $here 'quiet-activity-guard.log'

Add-Type -TypeDefinition @'
using System;
using System.Runtime.InteropServices;
public static class WQIdleNative {
  [StructLayout(LayoutKind.Sequential)]
  struct LASTINPUTINFO { public uint cbSize; public uint dwTime; }
  [DllImport("user32.dll")] static extern bool GetLastInputInfo(ref LASTINPUTINFO plii);
  [DllImport("kernel32.dll")] static extern uint GetTickCount();
  public static double IdleSeconds() {
    LASTINPUTINFO info = new LASTINPUTINFO();
    info.cbSize = (uint)Marshal.SizeOf(typeof(LASTINPUTINFO));
    if (!GetLastInputInfo(ref info)) return -1;
    uint now = GetTickCount();
    uint idleMs = unchecked(now - info.dwTime);
    return Math.Round(idleMs / 1000.0, 1);
  }
}
'@

function Write-GuardLog([string]$m) {
  try { Add-Content -LiteralPath $logFile -Value ((Get-Date -Format 'yyyy-MM-dd HH:mm:ss') + ' ' + $m) -Encoding ASCII } catch {}
}
function Read-GuardJson([string]$path) {
  if (-not (Test-Path -LiteralPath $path)) { return $null }
  try {
    $raw = Get-Content -LiteralPath $path -Raw -ErrorAction Stop
    if ([string]::IsNullOrWhiteSpace($raw)) { return $null }
    return ($raw | ConvertFrom-Json)
  } catch { return $null }
}
function Write-GuardJsonAtomic([string]$path, $obj) {
  $tmp = $path + '.' + $PID + '.tmp'
  ([System.IO.File]::WriteAllText($tmp, ($obj | ConvertTo-Json -Depth 6 -Compress), (New-Object System.Text.UTF8Encoding($false))))
  Move-Item -LiteralPath $tmp -Destination $path -Force
}
function Get-GuardSettings {
  $raw = Read-GuardJson $guardConfigFile
  $enabled = $true; $idle = 120
  if ($null -ne $raw) {
    if ($null -ne $raw.enabled) { $enabled = [bool]$raw.enabled }
    if ($null -ne $raw.idle_resume_seconds) {
      $v = [int]$raw.idle_resume_seconds
      if ($v -ge 15 -and $v -le 3600) { $idle = $v }
    }
  }
  return [pscustomobject]@{ enabled = $enabled; idle_resume_seconds = $idle }
}
function Invoke-ReturnPopup([double]$Idle, [int]$Threshold) {
  # Deliberately use a normal WinForms window, not a Windows system notification.
  # powershell.exe hosts the WinForms UI; no console (-WindowStyle Hidden), and the window stays visible.
  $popupScript = Join-Path $here 'quiet-return-popup.ps1'
  if (-not (Test-Path -LiteralPath $popupScript)) { Write-GuardLog 'return-popup-missing'; return }
  try {
    $psi = New-Object System.Diagnostics.ProcessStartInfo
    $psi.FileName = 'powershell.exe'
    $psi.Arguments = '-NoProfile -STA -ExecutionPolicy Bypass -WindowStyle Hidden -File "' + $popupScript + '"'
    $psi.UseShellExecute = $false
    $psi.CreateNoWindow = $true
    [void][System.Diagnostics.Process]::Start($psi)
    Write-GuardLog ('return-popup-launched idle=' + $Idle + 's threshold=' + $Threshold + 's')
  } catch { Write-GuardLog ('return-popup-error ' + $_.Exception.Message) }
}

$mutex = New-Object System.Threading.Mutex($false, ('Local\WindowsQuietActivityGuard-' + $Port))
$acquired = $false
try { $acquired = $mutex.WaitOne(0) } catch {}
if (-not $acquired) { exit 0 }
Write-GuardLog ('guard-started pid=' + $PID + ' mode=observation-only')
$lastFailureLog = [datetime]::MinValue
$wasActive = $null
try {
  while ($true) {
    try {
      $now = Get-Date
      $idle = [double][WQIdleNative]::IdleSeconds()
      $settings = Get-GuardSettings
      $active = ($idle -ge 0 -and $idle -lt $settings.idle_resume_seconds)
      if ($wasActive -eq $false -and $active -and $settings.enabled) {
        $quietState = Read-GuardJson (Join-Path $here 'quiet-mode.json')
        if ($null -ne $quietState -and [bool]$quietState.wanted -and [bool]$quietState.applied -and (-not [bool]$quietState.suspended)) {
          Invoke-ReturnPopup -Idle $idle -Threshold $settings.idle_resume_seconds
        }
      }
      $wasActive = $active
      Write-GuardJsonAtomic $heartFile ([ordered]@{
        last_seen = $now.ToString('o'); idle_seconds = $idle; active = $active
        idle_resume_seconds = $settings.idle_resume_seconds; enabled = $settings.enabled; pid = $PID
      })
    } catch {
      if (((Get-Date) - $lastFailureLog).TotalSeconds -ge 30) {
        Write-GuardLog ('guard-error ' + $_.Exception.Message)
        $lastFailureLog = Get-Date
      }
    }
    Start-Sleep -Milliseconds 1000
  }
} finally {
  try { $mutex.ReleaseMutex() } catch {}
  $mutex.Dispose()
}
