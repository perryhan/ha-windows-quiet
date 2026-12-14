<#
 .SYNOPSIS
   Quiet switch OFF (daytime): remove all AC quiet limits on Balanced.
 .DESCRIPTION
   Uses only powercfg user setting, same GUID as the skill's apply-quiet.ps1:
     SUB_PROCESSOR = 54533251-82be-4824-96c1-47b60b740d00
     GUID_MAX      = bc5038f7-23e0-4960-96da-33abaf5935ec
   Resets max processor state to 100%, frequency caps to 0 (no cap), scheduler
   policy to 5 (Windows default) and cooling to active (1). Turbo boost,
   minimum processor state and other settings are left at their current values;
   the running bridge (/quiet/off) restores from a full pre-quiet backup instead.
   No admin needed. Every change is verifiable with powercfg /query.
#>
[CmdletBinding()]
param()
$ErrorActionPreference = 'Stop'
$ScriptDir = Split-Path -Parent $MyInvocation.MyCommand.Path
$helper = Join-Path $ScriptDir 'audio-control.ps1'
if (Test-Path $helper) { . $helper }
$SUB_PROCESSOR = '54533251-82be-4824-96c1-47b60b740d00'
$GUID_MAX      = 'bc5038f7-23e0-4960-96da-33abaf5935ec'
$GUID_COOLING  = '94d3a615-a899-4ac5-ae2b-e4d8f634367f'
$GUID_FREQ0    = '75b0ae3f-bce0-45a7-8c89-c9611c25e100'
$GUID_FREQ1    = '75b0ae3f-bce0-45a7-8c89-c9611c25e101'
$GUID_SCHED    = '93b8b6dc-0698-4d1c-9ee4-0644e900c85d'
$settings = @(
    @($GUID_MAX, 100), @($GUID_COOLING, 1), @($GUID_FREQ0, 0),
    @($GUID_FREQ1, 0), @($GUID_SCHED, 5)
)
foreach ($s in $settings) {
    powercfg /setacvalueindex SCHEME_BALANCED $SUB_PROCESSOR $s[0] $s[1] | Out-Null
    if ($LASTEXITCODE -ne 0) { throw "powercfg /setacvalueindex failed for $($s[0]) with exit $LASTEXITCODE" }
}
powercfg /setactive SCHEME_BALANCED | Out-Null
if ($LASTEXITCODE -ne 0) { throw "powercfg /setactive failed with exit $LASTEXITCODE" }
Write-Output "QUIET OFF done at $(Get-Date -Format 'yyyy-MM-dd HH:mm:ss')"
Write-Output "AC quiet limits removed: max state 100%, frequency caps 0, scheduler policy 5, active cooling."
if (Get-Command Restore-Audio -ErrorAction SilentlyContinue) { Write-Output (Restore-Audio) }
