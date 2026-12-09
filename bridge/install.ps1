<#
.SYNOPSIS
  One-shot setup for the Windows quiet-mode bridge (auto-start at logon).
.DESCRIPTION
  - detects python.exe / pythonw.exe
  - writes the LAN allow-list and port into lan-proxy.py
  - registers two ONLOGON scheduled tasks (bridge + LAN proxy)
  - starts both immediately and checks /quiet/status
.PARAMETER Allow
  IPs allowed to reach the LAN port, usually the Home Assistant host.
.PARAMETER Port
  LAN port for lan-proxy.py. Default 8765.
.PARAMETER Uninstall
  Remove the scheduled tasks instead of installing.
.EXAMPLE
  powershell -ExecutionPolicy Bypass -File install.ps1 -Allow 192.168.1.10
#>
[CmdletBinding()]
param(
  [string[]]$Allow = @(),
  [int]$Port = 8765,
  [switch]$Uninstall
)
$ErrorActionPreference = 'Stop'
$here  = Split-Path -Parent $MyInvocation.MyCommand.Path
$proxy = Join-Path $here 'lan-proxy.py'
$bridge= Join-Path $here 'ha-bridge.vbs'
$taskBridge = 'WindowsQuietBridge'
$taskProxy  = 'WindowsQuietLanProxy'

if ($Uninstall) {
  foreach ($t in @($taskBridge, $taskProxy)) {
    schtasks /Delete /TN $t /F 2>$null | Out-Null
    Write-Host "removed task: $t"
  }
  return
}

foreach ($f in @($proxy, $bridge)) { if (-not (Test-Path $f)) { throw "missing file: $f" } }

$py = $null; $pyw = $null
foreach ($c in @('pythonw.exe', 'python.exe')) {
  $cmd = Get-Command $c -ErrorAction SilentlyContinue
  if ($cmd -and -not $py) { if ($c -eq 'pythonw.exe') { $pyw = $cmd.Source; $py = $cmd.Source } else { $py = $cmd.Source } }
}
if (-not $py) {
  $guess = Get-ChildItem (Join-Path $env:LOCALAPPDATA 'Programs\Python') -Filter python.exe -Recurse -ErrorAction SilentlyContinue |
    Sort-Object FullName -Descending | Select-Object -First 1
  if ($guess) { $py = $guess.FullName; $pyw = $guess.FullName }
}
if (-not $py) { throw 'python.exe not found; install Python 3 and add it to PATH' }
if (-not $pyw) { $pyw = $py }
Write-Host "python : $py"

if ($Allow.Count -gt 0) {
  $list = ($Allow | ForEach-Object { $_.Trim() } | Where-Object { $_ }) | Sort-Object -Unique
  $literal = ($list | ForEach-Object { "'$_'" }) -join ', '
  $text = Get-Content -Raw -LiteralPath $proxy
  $text = [regex]::Replace($text, 'ALLOW = \([^)]*\)', "ALLOW = ($literal)")
  $text = [regex]::Replace($text, 'LISTEN_PORT = \d+', "LISTEN_PORT = $Port")
  Set-Content -LiteralPath $proxy -Value $text -Encoding UTF8
  Write-Host "allow  : $($list -join ', ')   port: $Port"
}

schtasks /Create /TN $taskBridge /SC ONLOGON /RL LIMITED /F /TR ('wscript.exe "' + $bridge + '"') | Out-Null
schtasks /Create /TN $taskProxy  /SC ONLOGON /RL LIMITED /F /TR ('"' + $pyw + '" "' + $proxy + '"') | Out-Null
Write-Host "tasks  : $taskBridge, $taskProxy (ONLOGON)"

Start-Process -FilePath 'wscript.exe' -ArgumentList ('"' + $bridge + '"')
Start-Process -FilePath $pyw -ArgumentList ('"' + $proxy + '"') -WindowStyle Hidden
Start-Sleep -Seconds 4
try {
  $r = Invoke-WebRequest -Uri "http://127.0.0.1:$Port/quiet/status" -UseBasicParsing -TimeoutSec 8
  Write-Host ("status : " + $r.Content.Trim())
} catch {
  Write-Warning "bridge did not answer yet: $($_.Exception.Message)"
}
