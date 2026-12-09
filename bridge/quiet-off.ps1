<#
 .SYNOPSIS
   Quiet switch OFF (daytime): restore AC maximum processor state to 100% on Balanced.
 .DESCRIPTION
   Uses only powercfg user setting, same GUID as the skill's apply-quiet.ps1:
     SUB_PROCESSOR = 54533251-82be-4824-96c1-47b60b740d00
     GUID_MAX      = bc5038f7-23e0-4960-96da-33abaf5935ec
   Only the AC column is changed (the skill only changes AC). Turbo boost and
   cooling policy are left at their current values; to fully roll back to a
   pre-quiet backup, run scripts\restore.ps1 instead.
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
powercfg /setacvalueindex SCHEME_BALANCED $SUB_PROCESSOR $GUID_MAX 100 | Out-Null
if ($LASTEXITCODE -ne 0) { throw "powercfg /setacvalueindex failed with exit $LASTEXITCODE" }
powercfg /setactive SCHEME_BALANCED | Out-Null
if ($LASTEXITCODE -ne 0) { throw "powercfg /setactive failed with exit $LASTEXITCODE" }
Write-Output "QUIET OFF done at $(Get-Date -Format 'yyyy-MM-dd HH:mm:ss')"
Write-Output "AC MaxProcessorState restored to 100 percent on Balanced."
if (Get-Command Restore-Audio -ErrorAction SilentlyContinue) { Write-Output (Restore-Audio) }
