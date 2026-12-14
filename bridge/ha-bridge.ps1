<#
 .SYNOPSIS
   LAN-enabled HTTP bridge for Home Assistant to control the quiet switch.
 .DESCRIPTION
   Uses .NET System.Net.Sockets.TcpListener (no URLACL / admin needed, unlike HttpListener).
   Listens on 0.0.0.0:8765/quiet. Endpoints:
     GET /quiet/status  -> read-only power state (plain text)
     GET /quiet/on      -> Balanced + AC max CPU 65% + boost off + passive cooling (writes JSON backup first)
     GET /quiet/off     -> AC max CPU back to 100%
     GET /quiet/restore?file=<path> -> restore a saved backup JSON
     GET /quiet/metrics -> read-only JSON metrics (CPU load, memory, audio, fan when available)
   Access control: only loopback and the IPs in -Allow are served; everything else gets 403.
   All logic runs in-process (no nested powershell -File, which deadlocked).
   Does not kill processes or touch services.
#>
[CmdletBinding()]
param(
  # Loopback-only worker. LAN access is provided by lan-proxy.py on 0.0.0.0:8765,
  # because the host firewall blocks inbound connections to powershell.exe.
  [int]$Port = 8766,
  [string[]]$Allow = @()
)
$ErrorActionPreference = 'Stop'
$SUB = '54533251-82be-4824-96c1-47b60b740d00'
$GUID_MAX    = 'bc5038f7-23e0-4960-96da-33abaf5935ec'
$GUID_MIN    = '893dee8e-2bef-41e0-89c6-b55d0929964c'
$GUID_BOOST  = 'be337238-0d82-4146-a960-4f3749d470c7'
$GUID_COOLING= '94d3a615-a899-4ac5-ae2b-e4d8f634367f'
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
function Get-StatusText {
  # Machine-readable state for Home Assistant: ON when quiet is active (AC max CPU = 65),
  # otherwise OFF. No volume or other power details, so the value_template stays trivial.
  $scheme = Get-ActiveSchemeGuid
  if (-not $scheme) { return 'OFF' }
  $maxAc = Get-MaxAc $scheme
  if ($null -eq $maxAc) { return 'OFF' }
  if ("$maxAc" -eq '65') { return 'ON' }
  return 'OFF'
}
function Invoke-QuietOn {
  $scheme = Get-ActiveSchemeGuid
  $settings = @{}
  foreach ($g in @($GUID_MAX, $GUID_MIN, $GUID_BOOST, $GUID_COOLING)) {
    $p = "HKLM:\SYSTEM\CurrentControlSet\Control\Power\User\PowerSchemes\$scheme\$SUB\$g"
    if (Test-Path $p) { $v = Get-ItemProperty -Path $p; $settings[$g] = [pscustomobject]@{ AC = $v.ACSettingIndex; DC = $v.DCSettingIndex } }
    else { $settings[$g] = [pscustomobject]@{ AC = $null; DC = $null } }
  }
  $backup = [pscustomobject]@{ timestamp = (Get-Date).ToString('s'); activeScheme = $scheme; settings = $settings }
  if ("$(Get-MaxAc $scheme)" -eq '65') {
    # Already quiet: do not overwrite the real pre-quiet backup with 65% values.
    $backupFile = '(already quiet, existing backup kept)'
  } else {
    if (-not (Test-Path $BackupDir)) { New-Item -ItemType Directory -Path $BackupDir -Force | Out-Null }
    $stamp = Get-Date -Format 'yyyyMMdd-HHmmss'
    $backupFile = Join-Path $BackupDir "power-backup-$stamp.json"
    $backup | ConvertTo-Json -Depth 5 | Set-Content -Path $backupFile -Encoding UTF8
  }
  powercfg /setactive SCHEME_BALANCED | Out-Null
  powercfg /setacvalueindex SCHEME_BALANCED $SUB $GUID_MAX 65 | Out-Null
  powercfg /setacvalueindex SCHEME_BALANCED $SUB $GUID_BOOST 0 | Out-Null
  powercfg /setacvalueindex SCHEME_BALANCED $SUB $GUID_COOLING 1 | Out-Null
  powercfg /setactive SCHEME_BALANCED | Out-Null
  $lines = @("QUIET ON done at $(Get-Date -Format 'yyyy-MM-dd HH:mm:ss')", "Backup: $backupFile", 'AC max CPU=65%, turbo boost off, passive cooling.')
  if (Get-Command Set-AudioMute -ErrorAction SilentlyContinue) { $lines += (Set-AudioMute) }
  return ($lines -join "`n")
}
function Get-LatestBackup {
  if (-not (Test-Path $BackupDir)) { return $null }
  return Get-ChildItem -Path $BackupDir -Filter 'power-backup-*.json' -File |
    Sort-Object LastWriteTime -Descending | Select-Object -First 1
}
function Get-MaxAc([string]$scheme) {
  $p = "HKLM:\\SYSTEM\\CurrentControlSet\\Control\\Power\\User\\PowerSchemes\\$scheme\\$SUB\\$GUID_MAX"
  if (-not (Test-Path $p)) { return $null }
  return (Get-ItemProperty -Path $p).ACSettingIndex
}
function Invoke-QuietOff {
  $lines = @("QUIET OFF done at $(Get-Date -Format 'yyyy-MM-dd HH:mm:ss')")
  $file = Get-LatestBackup
  if ($file) {
    $data = Get-Content -Path $file.FullName -Raw | ConvertFrom-Json
    $scheme = $data.activeScheme
    $count = 0
    foreach ($p in $data.settings.PSObject.Properties) {
      $ac = $p.Value.AC; $dc = $p.Value.DC
      if ($null -ne $ac -and "$ac" -ne '') { powercfg /setacvalueindex $scheme $SUB $p.Name $ac | Out-Null; $count++ }
      if ($null -ne $dc -and "$dc" -ne '') { powercfg /setdcvalueindex $scheme $SUB $p.Name $dc | Out-Null }
    }
    if ($scheme) { powercfg /setactive $scheme | Out-Null }
    $lines += "Restored from $($file.Name): scheme $scheme, $count AC values."
  } else {
    powercfg /setacvalueindex SCHEME_BALANCED $SUB $GUID_MAX 100 | Out-Null
    $lines += 'No backup found; AC max CPU set to 100 percent on Balanced.'
  }
  if (Get-Command Restore-Audio -ErrorAction SilentlyContinue) { $lines += (Restore-Audio) }
  return ($lines -join "`n")
}
function Invoke-Restore([string]$file) {
  if (-not (Test-Path $file)) { throw "Backup not found: $file" }
  $data = Get-Content -Path $file -Raw | ConvertFrom-Json
  foreach ($p in $data.settings.PSObject.Properties) {
    $ac = $p.Value.AC; $dc = $p.Value.DC
    if ($null -ne $ac) { powercfg /setacvalueindex $data.activeScheme $SUB $p.Name $ac | Out-Null }
    if ($null -ne $dc) { powercfg /setdcvalueindex $data.activeScheme $SUB $p.Name $dc | Out-Null }
  }
  if ($data.activeScheme) { powercfg /setactive $data.activeScheme | Out-Null }
  return ("Restored from {0}" -f $file)
}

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
          '/quiet/metrics' {
            if (Get-Command Get-MetricsJson -ErrorAction SilentlyContinue) {
              $body = Get-MetricsJson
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
          default { $code = 404; $body = 'Not found. Use /quiet/status|on|off|restore|metrics.' }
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
