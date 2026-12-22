<#
 .SYNOPSIS
   LAN-enabled HTTP bridge for Home Assistant to control the quiet switch.
 .DESCRIPTION
   Uses .NET System.Net.Sockets.TcpListener (no URLACL / admin needed, unlike HttpListener).
   Listens on 0.0.0.0:8765/quiet. Endpoints:
     GET /quiet/status  -> read-only power state (plain text)
     GET /quiet/on      -> Balanced + AC max CPU 65% + boost off + AC frequency cap + efficient-core scheduling + passive cooling (writes JSON backup first)
     GET /quiet/off     -> restore the pre-quiet AC/DC processor settings from backup
     GET /quiet/restore?file=<path> -> restore a saved backup JSON
     GET /quiet/metrics -> read-only JSON metrics (CPU load, memory, audio, fan when available)
      GET /quiet/pair?settings_url=... -> remember the HA settings link for the return popup
   Access control: only loopback and the IPs in -Allow are served; everything else gets 403.
   All logic runs in-process (no nested powershell -File, which deadlocked).
   Does not kill processes or touch services.
#>
[CmdletBinding()]
param(
  # Loopback-only worker. LAN access is provided by lan-proxy.py on 0.0.0.0:8765,
  # because the host firewall blocks inbound connections to powershell.exe.
  [int]$Port = 8766,
  [string[]]$Allow = @(),
  [ValidateRange(0,20000)][int]$MaxFrequencyMhz = 1800,
  [ValidateRange(0,5)][int]$SchedulerPolicy = 3
)
$ErrorActionPreference = 'Stop'
Set-Content -LiteralPath (Join-Path $PSScriptRoot 'ha-bridge.pid') -Value $PID -Encoding ASCII -NoNewline
$SUB = '54533251-82be-4824-96c1-47b60b740d00'
$GUID_MAX    = 'bc5038f7-23e0-4960-96da-33abaf5935ec'
$GUID_MIN    = '893dee8e-2bef-41e0-89c6-b55d0929964c'
$GUID_BOOST  = 'be337238-0d82-4146-a960-4f3749d470c7'
$GUID_COOLING= '94d3a615-a899-4ac5-ae2b-e4d8f634367f'
$GUID_FREQ0  = '75b0ae3f-bce0-45a7-8c89-c9611c25e100'
$GUID_FREQ1  = '75b0ae3f-bce0-45a7-8c89-c9611c25e101'
$GUID_SCHED  = '93b8b6dc-0698-4d1c-9ee4-0644e900c85d'
$TrackedGuids = @($GUID_MAX, $GUID_MIN, $GUID_BOOST, $GUID_COOLING, $GUID_FREQ0, $GUID_FREQ1, $GUID_SCHED)
$BackupDir = Join-Path $env:LOCALAPPDATA 'windows-quiet-mode'
$helper = Join-Path $PSScriptRoot 'audio-control.ps1'
if (Test-Path $helper) { . $helper }
$metricsHelper = Join-Path $PSScriptRoot 'metrics.ps1'
if (Test-Path $metricsHelper) { . $metricsHelper }

function Get-ActiveSchemeGuid {
  $out = powercfg /getactivescheme
  if ("$out" -match '([0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12})') { return $matches[1].ToLower() }
  return $null
}
function Get-PowerAcValue([string]$scheme, [string]$guid) {
  $p = "HKLM:\SYSTEM\CurrentControlSet\Control\Power\User\PowerSchemes\$scheme\$SUB\$guid"
  if (-not (Test-Path $p)) { return $null }
  return (Get-ItemProperty -Path $p).ACSettingIndex
}
function Get-PhysicalStatusText {
  # Physical power state: ON only when the complete quiet profile is actually applied.
  $scheme = Get-ActiveSchemeGuid
  if (-not $scheme) { return 'OFF' }
  $maxAc = Get-MaxAc $scheme
  if ("$maxAc" -ne '65') { return 'OFF' }
  if ("$(Get-PowerAcValue $scheme $GUID_COOLING)" -ne '0') { return 'OFF' }
  if ("$(Get-PowerAcValue $scheme $GUID_SCHED)" -ne "$SchedulerPolicy") { return 'OFF' }
  foreach ($g in @($GUID_FREQ0, $GUID_FREQ1)) {
    if ("$(Get-PowerAcValue $scheme $g)" -ne "$MaxFrequencyMhz") { return 'OFF' }
  }
  return 'ON'
}
function Read-JsonFile([string]$path, $default) {
  if (-not (Test-Path -LiteralPath $path)) { return $default }
  try {
    $raw = Get-Content -LiteralPath $path -Raw -ErrorAction Stop
    if ([string]::IsNullOrWhiteSpace($raw)) { return $default }
    return ($raw | ConvertFrom-Json)
  } catch { return $default }
}
function Write-JsonAtomic([string]$path, $obj) {
  $tmp = $path + '.tmp'
  ($obj | ConvertTo-Json -Depth 8 -Compress) | Set-Content -LiteralPath $tmp -Encoding UTF8
  Move-Item -LiteralPath $tmp -Destination $path -Force
}
function Get-GuardConfig {
  $raw = Read-JsonFile $GuardConfigFile $null
  $enabled = $true
  $idle = 120
  if ($null -ne $raw) {
    if ($null -ne $raw.enabled) { $enabled = [bool]$raw.enabled }
    if ($null -ne $raw.idle_resume_seconds) {
      $v = [int]$raw.idle_resume_seconds
      if ($v -ge 15 -and $v -le 3600) { $idle = $v }
    }
  }
  return [pscustomobject]@{ enabled = $enabled; idle_resume_seconds = $idle }
}
function Save-GuardConfig([bool]$enabled, [int]$idle) {
  if ($idle -lt 15 -or $idle -gt 3600) { throw 'idle_resume_seconds must be between 15 and 3600.' }
  Write-JsonAtomic $GuardConfigFile ([ordered]@{ enabled = $enabled; idle_resume_seconds = $idle; updated = (Get-Date).ToString('o') })
}
function Save-ModeState($state) {
  Write-JsonAtomic $ModeStateFile ([ordered]@{
    wanted = [bool]$state.wanted
    applied = [bool]$state.applied
    suspended = [bool]$state.suspended
    reason = [string]$state.reason
    session_backup = [string]$state.session_backup
    updated = (Get-Date).ToString('o')
  })
}
function Get-GuardHeartbeat {
  return (Read-JsonFile $GuardHeartFile $null)
}
function Test-GuardAlive {
  $hb = Get-GuardHeartbeat
  if ($null -eq $hb) { return $false }
  try { return (((Get-Date) - [datetime]$hb.last_seen).TotalSeconds -le 15) } catch { return $false }
}
function Get-StatusText {
  # ON means quiet mode is requested and stays applied until /quiet/off.
  return $(if ((Get-ModeState).wanted) { 'ON' } else { 'OFF' })
}
function Set-QuietAc([string]$guid, [int]$value) {
  powercfg /setacvalueindex SCHEME_BALANCED $SUB $guid $value | Out-Null
  if ($LASTEXITCODE -ne 0) { throw "powercfg /setacvalueindex failed for $guid=$value (exit $LASTEXITCODE)" }
}
function New-PowerBackup {
  $scheme = Get-ActiveSchemeGuid
  $settings = @{}
  $fallbackAc = @{ $GUID_FREQ0 = 0; $GUID_FREQ1 = 0; $GUID_SCHED = 5 }
  foreach ($g in $TrackedGuids) {
    $p = "HKLM:\SYSTEM\CurrentControlSet\Control\Power\User\PowerSchemes\$scheme\$SUB\$g"
    if (Test-Path $p) { $v = Get-ItemProperty -Path $p; $settings[$g] = [pscustomobject]@{ AC = $v.ACSettingIndex; DC = $v.DCSettingIndex } }
    else {
      $ac = $null
      if ($fallbackAc.ContainsKey($g)) { $ac = $fallbackAc[$g] }
      $settings[$g] = [pscustomobject]@{ AC = $ac; DC = $null }
    }
  }
  if (-not (Test-Path $BackupDir)) { New-Item -ItemType Directory -Path $BackupDir -Force | Out-Null }
  $stamp = Get-Date -Format 'yyyyMMdd-HHmmss'
  $backupFile = Join-Path $BackupDir "power-backup-$stamp.json"
  $backup = [pscustomobject]@{ timestamp = (Get-Date).ToString('s'); activeScheme = $scheme; settings = $settings }
  $backup | ConvertTo-Json -Depth 5 | Set-Content -Path $backupFile -Encoding UTF8
  return $backupFile
}
function Get-ModeState {
  $raw = Read-JsonFile $ModeStateFile $null
  if ($null -eq $raw) {
    $applied = ((Get-PhysicalStatusText) -eq 'ON')
    return [pscustomobject]@{ wanted = $applied; applied = $applied; suspended = $false; reason = ''; session_backup = $null }
  }
  $sb = ''
  if ($raw.PSObject.Properties.Name -contains 'session_backup' -and $null -ne $raw.session_backup) { $sb = [string]$raw.session_backup }
  return [pscustomobject]@{
    wanted = [bool]$raw.wanted
    applied = [bool]$raw.applied
    suspended = [bool]$raw.suspended
    reason = [string]$raw.reason
    session_backup = $sb
  }
}
function Restore-PowerState([string]$path) {
  $lines = @()
  $fallbackAc = @{ $GUID_FREQ0 = 0; $GUID_FREQ1 = 0; $GUID_SCHED = 5 }
  if ($path -and (Test-Path -LiteralPath $path)) {
    $data = Get-Content -LiteralPath $path -Raw | ConvertFrom-Json
    $scheme = $data.activeScheme
    $count = 0
    foreach ($p in $data.settings.PSObject.Properties) {
      $ac = $p.Value.AC; $dc = $p.Value.DC
      if ($null -ne $ac -and "$ac" -ne '') { powercfg /setacvalueindex $scheme $SUB $p.Name $ac | Out-Null; $count++ }
      if ($null -ne $dc -and "$dc" -ne '') { powercfg /setdcvalueindex $scheme $SUB $p.Name $dc | Out-Null }
    }
    foreach ($g in $fallbackAc.Keys) {
      if ($data.settings.PSObject.Properties.Name -notcontains $g) {
        powercfg /setacvalueindex $scheme $SUB $g $fallbackAc[$g] | Out-Null
        $count++
      }
    }
    if ($scheme) { powercfg /setactive $scheme | Out-Null }
    $lines += "Restored from $(Split-Path -Leaf $path): scheme $scheme, $count AC values."
  } else {
    Set-QuietAc $GUID_MAX 100
    Set-QuietAc $GUID_FREQ0 0
    Set-QuietAc $GUID_FREQ1 0
    Set-QuietAc $GUID_SCHED 5
    Set-QuietAc $GUID_COOLING 1
    powercfg /setactive SCHEME_BALANCED | Out-Null
    $lines += 'No backup found; AC limits reset to Windows defaults on Balanced.'
  }
  if (Get-Command Restore-Audio -ErrorAction SilentlyContinue) { $lines += (Restore-Audio) }
  return ($lines -join "`n")
}
function Invoke-ApplyQuiet {
  $state = Get-ModeState
  if (-not $state.wanted) { return 'Quiet mode is not requested.' }
  $backupFile = $state.session_backup
  $newBackup = $false
  if (-not $backupFile -or -not (Test-Path -LiteralPath $backupFile)) {
    $backupFile = New-PowerBackup
    $newBackup = $true
  }
  powercfg /setactive SCHEME_BALANCED | Out-Null
  if ($LASTEXITCODE -ne 0) { throw "powercfg /setactive failed with exit $LASTEXITCODE" }
  Set-QuietAc $GUID_MAX 65
  Set-QuietAc $GUID_BOOST 0
  Set-QuietAc $GUID_COOLING 0
  Set-QuietAc $GUID_FREQ0 $MaxFrequencyMhz
  Set-QuietAc $GUID_FREQ1 $MaxFrequencyMhz
  Set-QuietAc $GUID_SCHED $SchedulerPolicy
  powercfg /setactive SCHEME_BALANCED | Out-Null
  if ($LASTEXITCODE -ne 0) { throw "powercfg /setactive failed with exit $LASTEXITCODE" }
  $lines = @("QUIET ON done at $(Get-Date -Format 'yyyy-MM-dd HH:mm:ss')", "Backup: $backupFile", "AC max CPU=65%, turbo boost off, AC frequency cap=$MaxFrequencyMhz MHz (performance + efficiency classes), scheduler policy=$SchedulerPolicy, passive cooling.")
  if ($newBackup) { $lines[0] = "QUIET ON done at $(Get-Date -Format 'yyyy-MM-dd HH:mm:ss')" }
  if (Get-Command Set-AudioMute -ErrorAction SilentlyContinue) { $lines += (Set-AudioMute) }
  $state.applied = $true
  $state.suspended = $false
  $state.reason = ''
  $state.session_backup = $backupFile
  Save-ModeState $state
  return ($lines -join "`n")
}
function Invoke-QuietOn {
  $state = Get-ModeState
  if (-not $state.wanted) { $state.applied = $false; $state.suspended = $false; $state.reason = ''; $state.session_backup = '' }
  $state.wanted = $true
  $state.suspended = $false
  $state.reason = ''
  Save-ModeState $state
  return Invoke-ApplyQuiet
}
function Invoke-SuspendQuiet {
  # Compatibility no-op for an older guard process. Activity never releases quiet mode.
  return 'Quiet mode stays applied; use /quiet/off to restore.'
}
function Get-LatestBackup {
  if (-not (Test-Path $BackupDir)) { return $null }
  return Get-ChildItem -Path $BackupDir -Filter 'power-backup-*.json' -File |
    Where-Object { $_.Name -match '^power-backup-[0-9]{8}-[0-9]{6}[.]json$' } |
    Sort-Object LastWriteTime -Descending | Select-Object -First 1
}
function Get-MaxAc([string]$scheme) {
  return Get-PowerAcValue $scheme $GUID_MAX
}
function Invoke-QuietOff {
  $state = Get-ModeState
  $wasActive = ($state.applied -or ((Get-PhysicalStatusText) -eq 'ON'))
  $lines = @("QUIET OFF done at $(Get-Date -Format 'yyyy-MM-dd HH:mm:ss')")
  if ($wasActive) {
    $path = $state.session_backup
    if (-not $path -or -not (Test-Path -LiteralPath $path)) {
      $f = Get-LatestBackup
      if ($f) { $path = $f.FullName }
    }
    $lines += Restore-PowerState $path
  } else {
    $lines += 'Already at normal power state; nothing to restore.'
  }
  $state.wanted = $false
  $state.applied = $false
  $state.suspended = $false
  $state.reason = ''
  $state.session_backup = ''
  Save-ModeState $state
  return ($lines -join "`n")
}
function Get-GuardView {
  $cfg = Get-GuardConfig
  $state = Get-ModeState
  $hb = Get-GuardHeartbeat
  return [ordered]@{
    enabled = [bool]$cfg.enabled
    idle_resume_seconds = [int]$cfg.idle_resume_seconds
    alive = (Test-GuardAlive)
    wanted = [bool]$state.wanted
    applied = [bool]$state.applied
    suspended = [bool]$state.suspended
    reason = [string]$state.reason
    idle_seconds = $(if ($null -ne $hb -and $null -ne $hb.idle_seconds) { [double]$hb.idle_seconds } else { $null })
    active = $(if ($null -ne $hb -and $null -ne $hb.active) { [bool]$hb.active } else { $null })
  }
}
function Invoke-GuardConfig([string]$q) {
  $cfg = Get-GuardConfig
  $changed = $false
  $m = [regex]::Match($q, '(?i)[?&]enabled=([^&]+)')
  if ($m.Success) {
    $v = $m.Groups[1].Value.ToLower()
    if ($v -in @('1','true','yes','on')) { $cfg.enabled = $true }
    elseif ($v -in @('0','false','no','off')) { $cfg.enabled = $false }
    else { throw 'enabled must be true/false.' }
    $changed = $true
  }
  $m = [regex]::Match($q, '(?i)[?&]idle_seconds=([0-9]+)')
  if ($m.Success) { $cfg.idle_resume_seconds = [int]$m.Groups[1].Value; $changed = $true }
  if ($changed) { Save-GuardConfig $cfg.enabled $cfg.idle_resume_seconds }
  return ((Get-GuardView) | ConvertTo-Json -Compress -Depth 4)
}
function Invoke-PairPopup([string]$q) {
  # Home Assistant calls this after creating the config entry. Keep the
  # generated URL separate from a hand-written quiet-popup.json override.
  try {
    $m = [regex]::Match($q, '(?i)[?&]settings_url=([^&]+)')
    if (-not $m.Success) { throw 'Missing settings_url.' }
    $url = [System.Uri]::UnescapeDataString($m.Groups[1].Value).Trim()
    if ($url.Length -gt 2048) { throw 'settings_url is too long.' }
    $uri = [System.Uri]$url
    if ($uri.Scheme -notin @('http', 'https') -or [string]::IsNullOrWhiteSpace($uri.Host)) {
      throw 'settings_url must be an absolute http(s) URL.'
    }
    $entityId = ''
    $em = [regex]::Match($q, '(?i)[?&]entity_id=([^&]+)')
    if ($em.Success) { $entityId = [System.Uri]::UnescapeDataString($em.Groups[1].Value) }
    $pair = [ordered]@{
      ok = $true
      settings_url = $url
      entity_id = $entityId
      source = 'home_assistant'
      updated = (Get-Date).ToString('o')
    }
    Write-JsonAtomic (Join-Path $PSScriptRoot 'quiet-pair.json') $pair
    return ($pair | ConvertTo-Json -Compress -Depth 4)
  } catch {
    return (@{ ok = $false; error = [string]$_.Exception.Message } | ConvertTo-Json -Compress)
  }
}
function Invoke-QuietReminder([string]$q) {
  $mode = 'in_use'
  try {
    $rm = [regex]::Match($q, '(?i)[?&]reason=([^&]+)')
    if ($rm.Success) { $mode = [System.Uri]::UnescapeDataString($rm.Groups[1].Value).ToLowerInvariant() }
    if ($mode -notin @('in_use', 'scheduled_on')) { throw 'Unsupported reminder reason.' }
    $popup = Join-Path $PSScriptRoot 'quiet-busy-popup.ps1'
    if (-not (Test-Path -LiteralPath $popup -PathType Leaf)) { throw 'quiet-busy-popup.ps1 is missing.' }
    $psi = New-Object System.Diagnostics.ProcessStartInfo
    $psi.FileName = 'powershell.exe'
    $psi.Arguments = '-NoProfile -STA -ExecutionPolicy Bypass -WindowStyle Hidden -File "' + $popup + '" -BridgePort ' + $Port + ' -Mode ' + $mode
    $psi.UseShellExecute = $false
    $psi.CreateNoWindow = $true
    $proc = [System.Diagnostics.Process]::Start($psi)
    if ($null -eq $proc) { throw 'Could not start the schedule reminder popup.' }
    [void]$proc.Dispose()
    return (@{ ok = $true; accepted = $true; reason = $mode } | ConvertTo-Json -Compress)
  } catch {
    return (@{ ok = $false; accepted = $false; reason = $mode; error = [string]$_.Exception.Message } | ConvertTo-Json -Compress)
  }
}
function Get-RuntimeMetricsJson {
  $m = Get-MetricsObject
  $cfg = Get-GuardConfig
  $state = Get-ModeState
  $hb = Get-GuardHeartbeat
  $m['quiet_requested'] = [bool]$state.wanted
  $m['quiet_applied'] = [bool]$state.applied
  $m['activity_guard_enabled'] = [bool]$cfg.enabled
  $m['activity_guard_idle_seconds'] = [int]$cfg.idle_resume_seconds
  $m['activity_guard_alive'] = (Test-GuardAlive)
  $m['activity_suspended'] = [bool]$state.suspended
  $m['suspended_reason'] = [string]$state.reason
  if ($null -ne $hb -and $null -ne $hb.idle_seconds) { $m['user_idle_seconds'] = [double]$hb.idle_seconds }
  if ($null -ne $hb -and $null -ne $hb.active) { $m['activity_guard_active'] = [bool]$hb.active } else { $m['activity_guard_active'] = $null }
  return ($m | ConvertTo-Json -Compress -Depth 5)
}
function Invoke-Restore([string]$file) {
  if (-not (Test-Path $file)) { throw "Backup not found: $file" }
  $data = Get-Content -Path $file -Raw | ConvertFrom-Json
  $scheme = $data.activeScheme
  foreach ($p in $data.settings.PSObject.Properties) {
    $ac = $p.Value.AC; $dc = $p.Value.DC
    if ($null -ne $ac) { powercfg /setacvalueindex $data.activeScheme $SUB $p.Name $ac | Out-Null }
    if ($null -ne $dc) { powercfg /setdcvalueindex $data.activeScheme $SUB $p.Name $dc | Out-Null }
  }
  $fallbackAc = @{ $GUID_FREQ0 = 0; $GUID_FREQ1 = 0; $GUID_SCHED = 5 }
  foreach ($g in $fallbackAc.Keys) {
    if ($data.settings.PSObject.Properties.Name -notcontains $g) { powercfg /setacvalueindex $scheme $SUB $g $fallbackAc[$g] | Out-Null }
  }
  if ($data.activeScheme) { powercfg /setactive $data.activeScheme | Out-Null }
  return ("Restored from {0}" -f $file)
}

$ModeStateFile = Join-Path $PSScriptRoot 'quiet-mode.json'
$GuardConfigFile = Join-Path $PSScriptRoot 'quiet-guard.json'
$GuardHeartFile = Join-Path $PSScriptRoot 'quiet-activity-guard.json'
$bootState = Get-ModeState
if (-not (Test-Path -LiteralPath $ModeStateFile)) { Save-ModeState $bootState }
if (-not (Test-Path -LiteralPath $GuardConfigFile)) { Save-GuardConfig $true 120 }
$AllowList = @('127.0.0.1', '::1') + $Allow
$Reason = @{ 200 = 'OK'; 400 = 'Bad Request'; 403 = 'Forbidden'; 404 = 'Not Found'; 500 = 'Internal Server Error' }

function Send-Response($stream, [int]$code, [string]$text, [string]$ContentType = 'text/plain; charset=utf-8') {
  $body = if ($null -eq $text) { '' } else { [string]$text }
  $bytes = [System.Text.Encoding]::UTF8.GetBytes($body)
  $head = "HTTP/1.1 $code $($Reason[$code])`r`nContent-Type: $ContentType`r`nContent-Length: $($bytes.Length)`r`nConnection: close`r`n`r`n"
  $hb = [System.Text.Encoding]::ASCII.GetBytes($head)
  $stream.Write($hb, 0, $hb.Length)
  $stream.Write($bytes, 0, $bytes.Length)
  $stream.Flush()
}

$Listener = New-Object System.Net.Sockets.TcpListener([System.Net.IPAddress]::Loopback, $Port)
$Listener.Start()
Write-Output "Quiet bridge listening on 0.0.0.0:$Port (allow: $($AllowList -join ', ')) (PID $PID)"
try {
  while ($true) {
    $client = $Listener.AcceptTcpClient()
    try {
      $client.ReceiveTimeout = 5000
      $stream = $client.GetStream()
      $reader = New-Object System.IO.StreamReader($stream, [System.Text.Encoding]::ASCII)
      $requestLine = $reader.ReadLine()
      if (-not $requestLine) { continue }
      while ($true) { $h = $reader.ReadLine(); if ([string]::IsNullOrEmpty($h)) { break } }

      $remote = $client.Client.RemoteEndPoint.Address.ToString()
      $parts = $requestLine -split ' '
      $target = if ($parts.Length -ge 2) { $parts[1] } else { '/' }
      $rel = $target
      $q = ''
      $qi = $target.IndexOf('?')
      if ($qi -ge 0) { $rel = $target.Substring(0, $qi); $q = $target.Substring($qi) }

      $code = 200
      $body = ''
      $contentType = 'text/plain; charset=utf-8'
      if ($AllowList -notcontains $remote) {
        $code = 403
        $body = "Forbidden: $remote is not in the allow list."
      } else {
        switch ($rel) {
          '/quiet/status' { $body = Get-StatusText }
          '/quiet/on' { $body = Invoke-QuietOn }
          '/quiet/off' { $body = Invoke-QuietOff }
          '/quiet/guard' { $body = Invoke-GuardConfig $q; $contentType = 'application/json; charset=utf-8' }
          '/quiet/pair' { $body = Invoke-PairPopup $q; $contentType = 'application/json; charset=utf-8' }
          '/quiet/remind' { $body = Invoke-QuietReminder $q; $contentType = 'application/json; charset=utf-8' }
          '/quiet/_apply' { $body = Invoke-ApplyQuiet }
          '/quiet/_suspend' { $body = Invoke-SuspendQuiet }
          '/quiet/metrics' {
            if (Get-Command Get-RuntimeMetricsJson -ErrorAction SilentlyContinue) {
              $body = Get-RuntimeMetricsJson
              $contentType = 'application/json; charset=utf-8'
            } else {
              $code = 500
              $body = 'Metrics helper metrics.ps1 is not loaded.'
            }
          }
          '/quiet/restore' {
            $m = [regex]::Match($q, '(?i)file=([^&]+)')
            if (-not $m.Success) { $code = 400; $body = 'Missing file= backup path.' }
            else {
              $f = [System.Uri]::UnescapeDataString($m.Groups[1].Value)
              $body = Invoke-Restore $f
            }
          }
          default { $code = 404; $body = 'Not found. Use /quiet/status|on|off|restore|metrics|guard|pair|remind.' }
        }
      }
      Send-Response $stream $code $body $contentType
    } catch {
      try { Send-Response $stream 500 ($_ | Out-String) } catch { }
    } finally {
      try { $client.Close() } catch { }
    }
  }
} finally { $Listener.Stop() }
