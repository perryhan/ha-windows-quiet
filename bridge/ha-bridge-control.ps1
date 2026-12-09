<#
 .SYNOPSIS
   Start / stop / status the quiet-mode HTTP bridge.
 .DESCRIPTION
   start: launches ha-bridge.vbs hidden (records its PID in ha-bridge.pid)
   stop: stops only the PID recorded by the launcher
   status: shows port 8766 (worker) listener and tries GET /quiet/status
#>
[CmdletBinding()]
param([Parameter(Mandatory=$true)][ValidateSet('start','stop','status')][string]$Action)
$here = $PSScriptRoot
$pidFile = Join-Path $here 'ha-bridge.pid'

function Test-BridgePort {
  $o = netstat -ano
  $hit = $o | Select-String ':8766\s+.*LISTENING'
  if ($hit) { return $true } else { return $false }
}

switch ($Action) {
  'start' {
    if (Test-BridgePort) { Write-Output 'Bridge already listening on 127.0.0.1:8766.'; return }
    $vbs = Join-Path $here 'ha-bridge.vbs'
    cscript //nologo $vbs | Out-Null
    Start-Sleep -Seconds 2
    Write-Output "Bridge start requested. PID file: $pidFile"
    if (Test-BridgePort) { Write-Output 'Confirmed: listening on 127.0.0.1:8766.' }
    else { Write-Output 'WARNING: port 8766 not listening yet. Check ha-bridge.log.' }
  }
  'stop' {
    if (-not (Test-Path $pidFile)) { Write-Output 'No PID file; bridge may not be running via this control.'; return }
    $p = [int](Get-Content -Path $pidFile -Raw)
    $proc = Get-Process -Id $p -ErrorAction SilentlyContinue
    if ($proc) { Stop-Process -Id $p -Force; Write-Output "Stopped bridge PID $p." }
    else { Write-Output "PID $p no longer running." }
    Remove-Item -Path $pidFile -Force -ErrorAction SilentlyContinue
  }
  'status' {
    if (Test-BridgePort) { Write-Output 'Port 8766: LISTENING' } else { Write-Output 'Port 8766: not listening' }
    try {
      $r = Invoke-WebRequest -Uri 'http://127.0.0.1:8766/quiet/status' -UseBasicParsing -TimeoutSec 5
      Write-Output ("HTTP {0}: {1}" -f $r.StatusCode, $r.Content)
    } catch { Write-Output ("Health check failed: {0}" -f $_.Exception.Message) }
  }
}
