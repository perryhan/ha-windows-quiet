<#
 .SYNOPSIS
   System playback mute helper for the quiet switch (default render endpoint).
 .DESCRIPTION
   Uses the Windows Core Audio COM API IAudioEndpointVolume on the default
   multimedia render endpoint (same device the system volume slider controls).
   Official API: IAudioEndpointVolume::SetMute / GetMute / SetMasterVolumeLevelScalar
   https://learn.microsoft.com/en-us/windows/win32/api/endpointvolume/nf-endpointvolume-iaudioendpointvolume-setmute
   Before muting, the current mute flag and scalar volume are saved as JSON under
   %LOCALAPPDATA%\windows-quiet-mode\audio-backup-<timestamp>.json so it is reversible.
   ASCII-only on purpose: Windows PowerShell 5.1 misreads UTF-8 .ps1 files.
#>
[CmdletBinding()]
param()
$ErrorActionPreference = 'Stop'
$script:AudioBackupDir = Join-Path $env:LOCALAPPDATA 'windows-quiet-mode'

function Ensure-AudioType {
  if (-not ('Aud' -as [type])) {
    $src = @'
using System;
using System.Globalization;
using System.Runtime.InteropServices;
[Guid("5CDF2C82-841E-4546-9722-0CF74078229A"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
interface IAEV {
  int RegisterControlChangeNotify(IntPtr p);
  int UnregisterControlChangeNotify(IntPtr p);
  int GetChannelCount(out int c);
  int SetMasterVolumeLevel(float level, ref Guid ctx);
  int SetMasterVolumeLevelScalar(float level, ref Guid ctx);
  int GetMasterVolumeLevel(out float level);
  int GetMasterVolumeLevelScalar(out float level);
  int SetChannelVolumeLevel(uint ch, float level, ref Guid ctx);
  int SetChannelVolumeLevelScalar(uint ch, float level, ref Guid ctx);
  int GetChannelVolumeLevel(uint ch, out float level);
  int GetChannelVolumeLevelScalar(uint ch, out float level);
  int SetMute([MarshalAs(UnmanagedType.Bool)] bool mute, ref Guid ctx);
  int GetMute(out bool mute);
}
[Guid("A95664D2-9614-4F35-A746-DE8DB63617E6"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
interface IMMDevEnum {
  int EnumAudioEndpoints(int dataFlow, int stateMask, out IntPtr devices);
  int GetDefaultAudioEndpoint(int dataFlow, int role, out IntPtr dev);
}
[Guid("D666063F-1587-4E43-81F1-B948E807363F"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
interface IMMDevice {
  int Activate(ref Guid iid, int ctx, IntPtr param, out IntPtr iface);
}
public class Aud {
  static IAEV Endpoint() {
    var e = (IMMDevEnum)Activator.CreateInstance(Type.GetTypeFromCLSID(new Guid("BCDE0395-E52F-467C-8E3D-C4579291692E")));
    IntPtr d;
    int hr = e.GetDefaultAudioEndpoint(0, 1, out d);
    if (hr != 0 || d == IntPtr.Zero) throw new Exception("GetDefaultAudioEndpoint HR=" + hr);
    var dm = (IMMDevice)Marshal.GetObjectForIUnknown(d);
    Guid iid = new Guid("5CDF2C82-841E-4546-9722-0CF74078229A");
    IntPtr p;
    hr = dm.Activate(ref iid, 1, IntPtr.Zero, out p);
    if (hr != 0 || p == IntPtr.Zero) throw new Exception("Activate HR=" + hr);
    return (IAEV)Marshal.GetObjectForIUnknown(p);
  }
  public static string Get() {
    var v = Endpoint(); bool m; float vol;
    int h1 = v.GetMute(out m); int h2 = v.GetMasterVolumeLevelScalar(out vol);
    return (m ? "True" : "False") + "|" + vol.ToString("R", CultureInfo.InvariantCulture) + "|" + h1 + "|" + h2;
  }
  public static string SetMute(bool m) {
    var v = Endpoint(); Guid ctx = Guid.Empty;
    return v.SetMute(m, ref ctx).ToString(CultureInfo.InvariantCulture);
  }
  public static string SetVolume(float vol) {
    var v = Endpoint(); Guid ctx = Guid.Empty;
    return v.SetMasterVolumeLevelScalar(vol, ref ctx).ToString(CultureInfo.InvariantCulture);
  }
}
'@
    Add-Type -TypeDefinition $src -ErrorAction Stop
  }
}

function Get-AudioState {
  Ensure-AudioType
  $raw = [Aud]::Get()
  $p = $raw -split '\|'
  if ($p.Count -lt 4) { throw "Unexpected audio state: $raw" }
  return [pscustomobject]@{
    Muted  = ($p[0] -eq 'True')
    Volume = [double]::Parse($p[1], [System.Globalization.CultureInfo]::InvariantCulture)
    Hr     = ($p[2] + '/' + $p[3])
  }
}
function Assert-AudioHr([string]$hr, [string]$what) {
  if ($hr -notin @('0','1')) { throw "$what failed with HRESULT $hr" }
}
function Get-AudioStatusText {
  try {
    $s = Get-AudioState
    return ("Audio: Muted={0} Volume={1:N0}%" -f $s.Muted, ($s.Volume * 100))
  } catch { return ("Audio: unavailable ({0})" -f $_.Exception.Message) }
}
function Get-LatestAudioBackup {
  if (-not (Test-Path $script:AudioBackupDir)) { return $null }
  return Get-ChildItem -Path $script:AudioBackupDir -Filter 'audio-backup-*.json' -File |
    Sort-Object LastWriteTime -Descending | Select-Object -First 1
}
function Set-AudioMute {
  $before = Get-AudioState
  $backupFile = '(already muted, existing backup kept)'
  if (-not $before.Muted) {
    $rec = [pscustomobject]@{
      timestamp = (Get-Date).ToString('s')
      muted = [bool]$before.Muted
      volume = [double]$before.Volume
    }
    if (-not (Test-Path $script:AudioBackupDir)) { New-Item -ItemType Directory -Path $script:AudioBackupDir -Force | Out-Null }
    $stamp = Get-Date -Format 'yyyyMMdd-HHmmss'
    $backupFile = Join-Path $script:AudioBackupDir "audio-backup-$stamp.json"
    $rec | ConvertTo-Json -Depth 4 | Set-Content -Path $backupFile -Encoding UTF8
  }
  $hr = [Aud]::SetMute($true)
  Assert-AudioHr $hr 'SetMute(true)'
  $after = Get-AudioState
  if (-not $after.Muted) { throw 'SetMute(true) did not take effect' }
  return "Audio muted. Backup: $backupFile (previous volume $([int]($before.Volume * 100))%)"
}
function Restore-Audio([string]$BackupFile) {
  Ensure-AudioType
  $file = $BackupFile
  if (-not $file) { $f = Get-LatestAudioBackup; if ($f) { $file = $f.FullName } }
  if ($file -and (Test-Path $file)) {
    $d = Get-Content -Path $file -Raw | ConvertFrom-Json
    $vol = [double]$d.volume
    if (-not $d.muted) {
      $hr = [Aud]::SetVolume([float]$vol)
      Assert-AudioHr $hr 'SetMasterVolumeLevelScalar'
    }
    $hr = [Aud]::SetMute([bool]$d.muted)
    Assert-AudioHr $hr 'SetMute(restore)'
    return "Audio restored from $([System.IO.Path]::GetFileName($file)): mute=$($d.muted) volume=$([int]($vol * 100))%"
  }
  $hr = [Aud]::SetMute($false)
  Assert-AudioHr $hr 'SetMute(false)'
  return 'Audio unmuted (no audio backup found).'
}
