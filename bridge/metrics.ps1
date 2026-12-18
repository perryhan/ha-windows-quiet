<#
 .SYNOPSIS
   Read-only system metrics helper for the quiet-mode bridge (ASCII only).
 .DESCRIPTION
   CPU usage: kernel32 GetSystemTimes sampled over a short interval (no admin needed).
   Memory:    kernel32 GlobalMemoryStatusEx.
   Audio:     audio-control.ps1 (Core Audio IAudioEndpointVolume; volume is a 0..1 scalar).
   Fan RPM:   Win32_Fan DesiredSpeed, only when the firmware populates it. On this
              desktop it is empty for a non-admin user, so fan_available stays false.
   Docs: https://learn.microsoft.com/windows/win32/api/processthreadsapi/nf-processthreadsapi-getsystemtimes
         https://learn.microsoft.com/windows/win32/api/sysinfoapi/nf-sysinfoapi-globalmemorystatusex
         https://learn.microsoft.com/windows/win32/cimwin32prov/win32-fan
#>
$script:WQMetricsReady = $false
$script:WQMetricsError = ''
try {
  if (-not ('WQMetricsNative' -as [type])) {
    $src = @'
using System;
using System.Runtime.InteropServices;
public static class WQMetricsNative {
  [StructLayout(LayoutKind.Sequential)]
  struct FILETIME { public uint Low; public uint High; }
  [DllImport("kernel32.dll", SetLastError = true)]
  static extern bool GetSystemTimes(out FILETIME idle, out FILETIME kernel, out FILETIME user);
  [StructLayout(LayoutKind.Sequential)]
  struct MEMORYSTATUSEX {
    public uint dwLength; public uint dwMemoryLoad;
    public ulong ullTotalPhys; public ulong ullAvailPhys;
    public ulong ullTotalPageFile; public ulong ullAvailPageFile;
    public ulong ullTotalVirtual; public ulong ullAvailVirtual; public ulong ullAvailExtendedVirtual;
  }
  [DllImport("kernel32.dll", SetLastError = true)]
  static extern bool GlobalMemoryStatusEx(ref MEMORYSTATUSEX lpBuffer);
  [StructLayout(LayoutKind.Sequential)]
  struct LASTINPUTINFO { public uint cbSize; public uint dwTime; }
  [DllImport("user32.dll", SetLastError = true)]
  static extern bool GetLastInputInfo(ref LASTINPUTINFO plii);
  public static double IdleSeconds() {
    LASTINPUTINFO l = new LASTINPUTINFO();
    l.cbSize = (uint)Marshal.SizeOf(typeof(LASTINPUTINFO));
    if (!GetLastInputInfo(ref l)) return -1;
    uint idle = unchecked((uint)Environment.TickCount - l.dwTime);
    return Math.Round(idle / 1000.0, 1);
  }
  static ulong U(FILETIME ft) { return ((ulong)ft.High << 32) | ft.Low; }
  public static double CpuPercent(int ms) {
    FILETIME i1, k1, u1, i2, k2, u2;
    if (!GetSystemTimes(out i1, out k1, out u1)) return -1;
    System.Threading.Thread.Sleep(ms);
    if (!GetSystemTimes(out i2, out k2, out u2)) return -1;
    ulong idle = U(i2) - U(i1);
    ulong kernel = U(k2) - U(k1);
    ulong user = U(u2) - U(u1);
    ulong total = kernel + user;
    if (total == 0) return 0;
    double busy = (double)(total - idle) * 100.0 / total;
    if (busy < 0) busy = 0;
    if (busy > 100) busy = 100;
    return Math.Round(busy, 1);
  }
  public static ulong[] Memory() {
    MEMORYSTATUSEX m = new MEMORYSTATUSEX();
    m.dwLength = (uint)Marshal.SizeOf(typeof(MEMORYSTATUSEX));
    if (!GlobalMemoryStatusEx(ref m)) return new ulong[] { 0, 0 };
    return new ulong[] { m.ullTotalPhys, m.ullAvailPhys };
  }
}
'@
    Add-Type -TypeDefinition $src -ErrorAction Stop
  }
  $script:WQMetricsReady = $true
} catch { $script:WQMetricsError = [string]$_.Exception.Message }

function Get-MetricsObject {
  $metrics = [ordered]@{
    ok = $true
    timestamp = (Get-Date).ToString('o')
    cpu_percent = $null
    cpu_cap_percent = $null
    memory_percent = $null
    memory_total_mb = $null
    memory_used_mb = $null
    volume_percent = $null
    audio_muted = $null
    fan_rpm = $null
    fan_available = $false
    user_idle_seconds = $null
  }
  if (-not $script:WQMetricsReady) {
    $metrics['ok'] = $false
    $metrics['error'] = $script:WQMetricsError
    return $metrics
  }
  try {
    $cpu = [WQMetricsNative]::CpuPercent(500)
    if ($cpu -ge 0) { $metrics['cpu_percent'] = [double]$cpu }
  } catch { $metrics['ok'] = $false; $metrics['error'] = [string]$_.Exception.Message }
  try {
    $mem = [WQMetricsNative]::Memory()
    if ($mem[0] -gt 0) {
      $used = $mem[0] - $mem[1]
      $metrics['memory_percent'] = [math]::Round((($used * 100.0) / $mem[0]), 1)
      $metrics['memory_total_mb'] = [math]::Round(($mem[0] / 1MB), 0)
      $metrics['memory_used_mb'] = [math]::Round(($used / 1MB), 0)
    }
  } catch { }
  try {
    if ((Get-Command Get-ActiveSchemeGuid -ErrorAction SilentlyContinue) -and (Get-Command Get-MaxAc -ErrorAction SilentlyContinue)) {
      $scheme = Get-ActiveSchemeGuid
      if ($scheme) { $cap = Get-MaxAc $scheme; if ($null -ne $cap) { $metrics['cpu_cap_percent'] = [int]$cap } }
    }
  } catch { }
  try {
    if (Get-Command Get-AudioState -ErrorAction SilentlyContinue) {
      $audio = Get-AudioState
      if ($null -ne $audio) {
        $metrics['audio_muted'] = [bool]$audio.Muted
        $metrics['volume_percent'] = [math]::Round(([double]$audio.Volume * 100.0), 0)
      }
    }
  } catch { $metrics['audio_muted'] = $null; $metrics['volume_percent'] = $null }
  try { $idle = [WQMetricsNative]::IdleSeconds(); if ($idle -ge 0) { $metrics['user_idle_seconds'] = [double]$idle } } catch { }
  try {
    $fans = @(Get-CimInstance -ClassName Win32_Fan -ErrorAction SilentlyContinue)
    $rpms = @()
    foreach ($fan in $fans) {
      if ($null -ne $fan.DesiredSpeed) {
        [double]$v = 0
        if ([double]::TryParse([string]$fan.DesiredSpeed, [ref]$v) -and $v -gt 0) { $rpms += $v }
      }
    }
    if ($rpms.Count -gt 0) {
      $metrics['fan_rpm'] = [math]::Round((($rpms | Measure-Object -Average).Average), 0)
      $metrics['fan_available'] = $true
    }
  } catch { }
  return $metrics
}

function Get-MetricsJson {
  return ((Get-MetricsObject) | ConvertTo-Json -Compress -Depth 4)
}
