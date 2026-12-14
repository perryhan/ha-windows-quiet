<#
 .SYNOPSIS
   Quiet switch ON: apply the WorkBuddy windows-quiet-mode profile via the skill script.
 .DESCRIPTION
   Equivalent to: powershell -ExecutionPolicy Bypass -File apply-quiet.ps1
   The skill script writes a JSON backup first, then applies the deep quiet
   profile on Balanced: AC max CPU 65%, turbo boost off, passive cooling,
   1800 MHz AC frequency cap for CPU classes 0 and 1, scheduler policy 3.
   No admin needed.
#>
[CmdletBinding()]
param()
$ErrorActionPreference = 'Stop'
$ScriptDir = Split-Path -Parent $MyInvocation.MyCommand.Path
$helper = Join-Path $ScriptDir 'audio-control.ps1'
if (Test-Path $helper) { . $helper }
$SkillScript = Join-Path (Split-Path -Parent $ScriptDir) 'scripts\apply-quiet.ps1'
if (-not (Test-Path $SkillScript)) { throw "Missing skill script: $SkillScript" }
& powershell -NoProfile -ExecutionPolicy Bypass -File $SkillScript -NoSampling
if ($LASTEXITCODE -ne 0 -and $null -ne $LASTEXITCODE) { throw "apply-quiet.ps1 failed with exit $LASTEXITCODE" }
Write-Output "QUIET ON done at $(Get-Date -Format 'yyyy-MM-dd HH:mm:ss')"
if (Get-Command Set-AudioMute -ErrorAction SilentlyContinue) { Write-Output (Set-AudioMute) }
