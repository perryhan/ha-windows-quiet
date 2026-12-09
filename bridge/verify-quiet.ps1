<#
 .SYNOPSIS
   Read-only verification of the current quiet-mode power settings.
 .DESCRIPTION
   Reads the same registry locations as the skill's Get-SchemeSetting,
   prints active scheme, plus AC/DC max, min, boost and cooling values.
   Does not change anything.
#>
$ErrorActionPreference = 'Stop'
$SUB = '54533251-82be-4824-96c1-47b60b740d00'
$out = powercfg /getactivescheme
if ("$out" -notmatch '([0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12})') { throw "Cannot read active scheme: $out" }
$scheme = $matches[1].ToLower()
Write-Output "Active scheme: $scheme"
$map = [ordered]@{
  'MAX  bc5038f7-23e0-4960-96da-33abaf5935ec' = 'bc5038f7-23e0-4960-96da-33abaf5935ec'
  'MIN  893dee8e-2bef-41e0-89c6-b55d0929964c' = '893dee8e-2bef-41e0-89c6-b55d0929964c'
  'BOOST be337238-0d82-4146-a960-4f3749d470c7' = 'be337238-0d82-4146-a960-4f3749d470c7'
  'COOL 94d3a615-a899-4ac5-ae2b-e4d8f634367f' = '94d3a615-a899-4ac5-ae2b-e4d8f634367f'
}
foreach ($k in $map.Keys) {
  $p = "HKLM:\SYSTEM\CurrentControlSet\Control\Power\User\PowerSchemes\$scheme\$SUB\$($map[$k])"
  if (Test-Path $p) {
    $v = Get-ItemProperty -Path $p
    Write-Output ("{0}: AC={1} DC={2}" -f $k, $v.ACSettingIndex, $v.DCSettingIndex)
  } else {
    Write-Output ("{0}: (not present)" -f $k)
  }
}
