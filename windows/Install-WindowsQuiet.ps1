#Requires -Version 5.1
<#
.SYNOPSIS
  One-click per-user installer/updater for the Windows Quiet Mode bridge.
.DESCRIPTION
  Run from an extracted GitHub Release asset. Deploys the bundled bridge files
  to a stable per-user directory, installs Python if necessary, keeps existing
  settings and backups, and registers the self-healing watchdog task.
  Home Assistant pairing is automatic: add the integration once and it sends
  the settings page link to the running bridge.
.EXAMPLE
  powershell -ExecutionPolicy Bypass -File .\Install-WindowsQuiet.ps1 -Allow 192.168.1.20
#>
[CmdletBinding()]
param(
  [string]$InstallDir = '',
  [string[]]$Allow = @(),
  [ValidateRange(1,65535)][int]$Port = 8765
)
$ErrorActionPreference = 'Stop'
$version = '0.8.0'
$sourceBridge = Join-Path $PSScriptRoot 'bridge'
$runtimeFiles = @(
  'audio-control.ps1', 'ha-bridge.ps1', 'ha-bridge.vbs', 'lan-proxy.py',
  'metrics.ps1', 'quiet-activity-guard.ps1', 'quiet-activity-guard.vbs',
  'quiet-return-popup.ps1', 'quiet-busy-popup.ps1', 'quiet-popup-guard.ps1',
  'quiet-watchdog.ps1', 'quiet-watchdog.vbs',
  'install.ps1'
)
$taskWatchdog = 'WindowsQuietWatchdog'

function Write-Step([string]$Text) { Write-Host ("==> " + $Text) -ForegroundColor Cyan }
function Normalize-AllowedHosts([string[]]$Values) {
  $result = New-Object System.Collections.Generic.List[string]
  foreach ($value in @($Values)) {
    foreach ($part in ([string]$value -split '[,\s]+')) {
      $p = $part.Trim()
      if (-not $p) { continue }
      $ip = $null
      if (-not [System.Net.IPAddress]::TryParse($p, [ref]$ip) -or $ip.AddressFamily -ne [System.Net.Sockets.AddressFamily]::InterNetwork) {
        throw "Allow entry is not an IPv4 address: $p"
      }
      if (-not $result.Contains($ip.IPAddressToString)) { $result.Add($ip.IPAddressToString) }
    }
  }
  return @($result.ToArray())
}
function Find-Python {
  param([string]$ExistingDir = '')
  if ($ExistingDir) {
    $saved = Join-Path $ExistingDir 'quiet-python.path'
    if (Test-Path -LiteralPath $saved -PathType Leaf) {
      try {
        $console = [System.IO.File]::ReadAllText($saved).Trim()
        if ($console -and (Test-Path -LiteralPath $console -PathType Leaf)) {
          & $console -c 'import sys; raise SystemExit(0 if sys.version_info[0] == 3 else 1)' *> $null
          if ($LASTEXITCODE -eq 0) { return $console }
        }
      } catch { }
    }
  }
  $bases = @((Join-Path $env:LOCALAPPDATA 'Programs\Python'), (Join-Path $env:ProgramFiles 'Python'))
  foreach ($base in $bases) {
    if ($base -and (Test-Path -LiteralPath $base)) {
      $dirs = @(Get-ChildItem -LiteralPath $base -Directory -Filter 'Python*' -ErrorAction SilentlyContinue | Sort-Object Name -Descending)
      foreach ($dir in $dirs) {
        $console = Join-Path $dir.FullName 'python.exe'
        if (-not (Test-Path -LiteralPath $console)) { continue }
        try {
          & $console -c "import sys; raise SystemExit(0 if sys.version_info[0] == 3 else 1)" *> $null
          if ($LASTEXITCODE -ne 0) { continue }
        } catch { continue }
        $windowed = Join-Path $dir.FullName 'pythonw.exe'
        if (Test-Path -LiteralPath $windowed) { return $windowed }
        return $console
      }
    }
  }
  foreach ($name in @('pythonw.exe', 'python.exe')) {
    $cmd = Get-Command $name -ErrorAction SilentlyContinue | Select-Object -First 1
    if (-not $cmd -or -not $cmd.Source -or -not (Test-Path -LiteralPath $cmd.Source)) { continue }
    $console = $cmd.Source
    if ($name -eq 'pythonw.exe') {
      $peer = Join-Path (Split-Path -Parent $cmd.Source) 'python.exe'
      if (Test-Path -LiteralPath $peer) { $console = $peer }
    }
    try {
      & $console -c "import sys; raise SystemExit(0 if sys.version_info[0] == 3 else 1)" *> $null
      if ($LASTEXITCODE -eq 0) { return $cmd.Source }
    } catch { }
  }
  return $null
}
function Install-Python {
  $winget = Get-Command winget.exe -ErrorAction SilentlyContinue | Select-Object -First 1
  if ($winget -and $winget.Source) {
    Write-Step 'Python 3 was not found. Installing Python 3.12 for this user with winget...'
    try {
      & $winget.Source install --id Python.Python.3.12 --exact --scope user --silent --accept-package-agreements --accept-source-agreements --disable-interactivity
      Write-Host ("winget exit code: " + $LASTEXITCODE)
    } catch { Write-Warning ("winget could not install Python: " + $_.Exception.Message) }
    $found = Find-Python
    if ($found) { return $found }
  }
  Write-Step 'Downloading the official Python 3.12 installer from python.org...'
  $url = 'https://www.python.org/ftp/python/3.12.10/python-3.12.10-amd64.exe'
  $downloaded = Join-Path $env:TEMP 'windows-quiet-python-3.12.10-amd64.exe'
  [Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12
  Invoke-WebRequest -UseBasicParsing -Uri $url -OutFile $downloaded -TimeoutSec 180
  Write-Step 'Installing Python for the current user (no administrator required)...'
  $installArgs = @('/quiet', 'InstallAllUsers=0', 'PrependPath=0', 'Include_launcher=0', 'Include_test=0', 'Include_doc=0', 'Include_pip=0')
  $proc = Start-Process -FilePath $downloaded -ArgumentList $installArgs -PassThru -Wait
  if ($proc.ExitCode -ne 0) { throw "Python installer failed with exit code $($proc.ExitCode)" }
  return (Find-Python)
}
function Find-HomeAssistant {
  foreach ($name in @('homeassistant.local', 'homeassistant')) {
    try {
      $addresses = [System.Net.Dns]::GetHostAddresses($name)
      foreach ($address in $addresses) {
        if ($address.AddressFamily -eq [System.Net.Sockets.AddressFamily]::InterNetwork) { return $address.IPAddressToString }
      }
    } catch { }
  }
  return $null
}
function Stop-TargetRuntime([string]$Dir) {
  $needle = $Dir.TrimEnd('\').ToLowerInvariant()
  $oldProcs = @(Get-CimInstance Win32_Process -ErrorAction SilentlyContinue | Where-Object {
    $_.ProcessId -ne $PID -and $_.CommandLine -and $_.Name -match '^(powershell|pwsh|pythonw?|python[0-9.]+|wscript)\.exe' -and
    $_.CommandLine.ToLowerInvariant().Contains($needle) -and
    $_.CommandLine -match '(ha-bridge|quiet-activity-guard|quiet-watchdog|quiet-return-popup|quiet-busy-popup|quiet-popup-guard)\.ps1|lan-proxy\.py|quiet-(watchdog|activity-guard)\.vbs'
  })
  foreach ($proc in $oldProcs) {
    Write-Host ("Stopping previous runtime process PID " + $proc.ProcessId)
    Stop-Process -Id $proc.ProcessId -Force -ErrorAction SilentlyContinue
  }
  if ($oldProcs.Count -gt 0) {
    Start-Sleep -Milliseconds 800
    foreach ($proc in $oldProcs) {
      if (Get-Process -Id $proc.ProcessId -ErrorAction SilentlyContinue) { throw ("Could not stop previous runtime PID " + $proc.ProcessId) }
    }
  }
}

function Find-InstalledBridgeDir {
  try {
    $task = Get-ScheduledTask -TaskName 'WindowsQuietWatchdog' -ErrorAction Stop
    foreach ($action in @($task.Actions)) {
      $arg = [string]$action.Arguments
      $found = [regex]::Match($arg, '(?i)(?:"([^"]+\.vbs)"|([^\s"]+\.vbs))')
      if (-not $found.Success) { continue }
      $vbs = $found.Groups[1].Value
      if (-not $vbs) { $vbs = $found.Groups[2].Value }
      if (-not (Test-Path -LiteralPath $vbs -PathType Leaf)) { continue }
      $candidate = Split-Path -Parent $vbs
      if ((Test-Path -LiteralPath (Join-Path $candidate 'quiet-watchdog.vbs')) -and (Test-Path -LiteralPath (Join-Path $candidate 'lan-proxy.py'))) { return $candidate }
    }
  } catch { }
  return $null
}
foreach ($name in $runtimeFiles) {
  if (-not (Test-Path -LiteralPath (Join-Path $sourceBridge $name) -PathType Leaf)) { throw "Incomplete package: missing bridge\$name" }
}
if ([string]::IsNullOrWhiteSpace($InstallDir)) {
  $installedDir = Find-InstalledBridgeDir
  if ($installedDir) {
    $InstallDir = $installedDir
    Write-Step ("Existing Windows Quiet bridge found; upgrading in place: " + $InstallDir)
  } else {
    $InstallDir = Join-Path $env:LOCALAPPDATA 'Programs\WindowsQuietBridge'
  }
}
$target = [System.IO.Path]::GetFullPath($InstallDir)
$sourceFull = [System.IO.Path]::GetFullPath($sourceBridge)
if ($target -eq [System.IO.Path]::GetPathRoot($target)) { throw 'InstallDir must not be a drive root.' }
if (-not (Test-Path -LiteralPath $target)) { New-Item -ItemType Directory -Path $target -Force | Out-Null }

# Read existing allow-list before replacing files, so an upgrade or repeat run
# without -Allow keeps the previous settings from this install directory.
$existingAllow = @()
$existingPort = $null
$existingProxy = Join-Path $target 'lan-proxy.py'
if (Test-Path -LiteralPath $existingProxy) {
  $oldText = [System.IO.File]::ReadAllText($existingProxy)
  $m = [regex]::Match($oldText, 'ALLOW\s*=\s*\(([^)]*)\)')
  if ($m.Success) {
    $existingAllow = Normalize-AllowedHosts @([regex]::Matches($m.Groups[1].Value, "'[^']+'") | ForEach-Object { $_.Value.Trim("'") })
  }
  $pm = [regex]::Match($oldText, 'LISTEN_PORT\s*=\s*(\d+)')
  if ($pm.Success) { $existingPort = [int]$pm.Groups[1].Value }
}
$allowed = @(Normalize-AllowedHosts $Allow)
if ($allowed.Count -eq 0 -and $existingAllow.Count -gt 0) { $allowed = @($existingAllow) }
if ($allowed.Count -eq 0) {
  $candidate = Find-HomeAssistant
  if ($candidate) { Write-Host ("Discovered Home Assistant address: " + $candidate) }
  $interactive = $true
  try { if ([Console]::IsInputRedirected) { $interactive = $false } } catch { $interactive = $false }
  if ($interactive) {
    while ($true) {
      $prompt = 'Home Assistant IPv4 address (required for LAN control)'
      if ($candidate) { $prompt += " [$candidate]" }
      $answer = Read-Host $prompt
      if (-not $answer -and $candidate) { $answer = $candidate }
      try {
        $parsed = @(Normalize-AllowedHosts @($answer))
        if ($parsed.Count -gt 0) { $allowed = $parsed; break }
      } catch { Write-Warning $_.Exception.Message }
    }
  } elseif ($candidate) { $allowed = @($candidate) }
}
if ($allowed.Count -eq 0) { throw 'No allowed Home Assistant address. Re-run with: -Allow <HA-IP>' }
if (-not $PSBoundParameters.ContainsKey('Port') -and $existingPort) { $Port = $existingPort }

Write-Step ("Windows Quiet bridge " + $version + " -> " + $target)
$py = Find-Python -ExistingDir $target
if (-not $py) { $py = Install-Python }
if (-not $py) { throw 'Python 3 could not be installed. Install 64-bit Python 3.12 for this user, then run this installer again.' }
Write-Host ("python : " + $py)

# Disable the per-minute task while replacing code; install.ps1 recreates it.
& schtasks.exe /Change /TN $taskWatchdog /DISABLE *> $null
Stop-TargetRuntime $target

if ($sourceFull.TrimEnd('\').ToLowerInvariant() -ne $target.TrimEnd('\').ToLowerInvariant()) {
  if (Test-Path -LiteralPath $target) {
    $existing = @(Get-ChildItem -LiteralPath $target -Force -ErrorAction SilentlyContinue)
    if ($existing.Count -gt 0) {
      $stamp = Get-Date -Format 'yyyyMMdd-HHmmss'
      $backup = $target.TrimEnd('\') + '.bak-' + $stamp
      Write-Step ("Backing up previous installation to " + $backup)
      Copy-Item -LiteralPath $target -Destination $backup -Recurse -Force
    }
  }
  foreach ($name in $runtimeFiles) {
    Copy-Item -LiteralPath (Join-Path $sourceBridge $name) -Destination (Join-Path $target $name) -Force
  }
}
[System.IO.File]::WriteAllText((Join-Path $target 'quiet-bridge-version.txt'), $version, (New-Object System.Text.UTF8Encoding($false)))

Write-Step ("Registering watchdog and starting bridge (LAN port " + $Port + ", allowed: " + ($allowed -join ', ') + ")")
& (Join-Path $target 'install.ps1') -Allow $allowed -Port $Port
if (-not (Test-Path -LiteralPath (Join-Path $target 'quiet-watchdog-state.json'))) { throw 'Installer finished without watchdog state; inspect quiet-watchdog.log.' }
Write-Host ''
Write-Host "Windows Quiet bridge is installed." -ForegroundColor Green
Write-Host ("  Folder  : " + $target)
Write-Host ("  Version : " + $version)
Write-Host ("  Allowed : " + ($allowed -join ', ') + "   LAN port: " + $Port)
Write-Host 'Next: in Home Assistant open Settings > Devices & services > Add integration > Windows Quiet Mode.'
Write-Host ("Enter this PC's IPv4 address and port " + $Port + ". The integration then pairs the popup settings link automatically.")
Write-Host 'To update later, extract a newer release and run Install-WindowsQuiet.cmd again; settings and backups are kept.'
Write-Host 'To uninstall: run bridge\install.ps1 -Uninstall from the installed folder.'
