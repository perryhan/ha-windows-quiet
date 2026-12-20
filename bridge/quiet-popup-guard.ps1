# Shared read-only guard for local popup toasts. Never shows or activates windows.
# If foreground detection fails, Test-QuietWindowSuppressed fails closed.
function Initialize-QuietWindowGuard {
  if (-not ('WQWindowGuard' -as [type])) {
    Add-Type -TypeDefinition @'
using System;
using System.Diagnostics;
using System.Runtime.InteropServices;
using System.Text;
public static class WQWindowGuard {
  [StructLayout(LayoutKind.Sequential)] struct RECT { public int Left; public int Top; public int Right; public int Bottom; }
  [StructLayout(LayoutKind.Sequential)] struct MONITORINFO { public int cbSize; public RECT rcMonitor; public RECT rcWork; public uint dwFlags; }
  [DllImport("user32.dll")] static extern IntPtr GetForegroundWindow();
  [DllImport("user32.dll")] static extern uint GetWindowThreadProcessId(IntPtr hWnd, out uint pid);
  [DllImport("user32.dll", SetLastError=true)] static extern bool GetWindowRect(IntPtr hWnd, out RECT rect);
  [DllImport("user32.dll")] static extern IntPtr MonitorFromWindow(IntPtr hWnd, uint flags);
  [DllImport("user32.dll", CharSet=CharSet.Auto, SetLastError=true)] static extern bool GetMonitorInfo(IntPtr monitor, ref MONITORINFO info);
  [DllImport("user32.dll", CharSet=CharSet.Unicode)] static extern int GetClassName(IntPtr hWnd, StringBuilder name, int maxCount);
  [DllImport("user32.dll")] static extern bool IsWindowVisible(IntPtr hWnd);
  [DllImport("user32.dll")] static extern IntPtr GetShellWindow();
  [DllImport("dwmapi.dll")] static extern int DwmGetWindowAttribute(IntPtr hWnd, int attr, out int value, int size);
  [DllImport("shell32.dll")] static extern int SHQueryUserNotificationState(out int state);

  // Pure geometry check: a visible borderless/fullscreen window covers its whole monitor.
  public static bool CoversMonitor(int left, int top, int right, int bottom, int monitorLeft, int monitorTop, int monitorRight, int monitorBottom) {
    if (right <= left || bottom <= top || monitorRight <= monitorLeft || monitorBottom <= monitorTop) return false;
    const int tolerance = 8;
    return left <= monitorLeft + tolerance && top <= monitorTop + tolerance
      && right >= monitorRight - tolerance && bottom >= monitorBottom - tolerance;
  }

  public static string ForegroundState() {
    try {
      IntPtr fg = GetForegroundWindow();
      if (fg == IntPtr.Zero || fg == GetShellWindow()) return "desktop";
      uint pid;
      GetWindowThreadProcessId(fg, out pid);
      string proc = "";
      try { proc = Process.GetProcessById((int)pid).ProcessName.ToLowerInvariant(); } catch {}
      StringBuilder name = new StringBuilder(256);
      GetClassName(fg, name, name.Capacity);
      string cls = name.ToString();
      int cloaked = 0;
      try {
        if (DwmGetWindowAttribute(fg, 14, out cloaked, 4) == 0 && cloaked != 0) return "cloaked:" + proc + ":" + cls;
      } catch {}
      if (proc == "explorer" && (cls == "Progman" || cls == "WorkerW")) return "desktop";
      int quns = -1;
      try {
        // Fullscreen D3D, busy/presentation, store apps and quiet hours must not be interrupted.
        if (SHQueryUserNotificationState(out quns) == 0 && (quns == 1 || quns == 2 || quns == 3 || quns == 4 || quns == 6 || quns == 7)) {
          return "fullscreen-quns:" + quns + ":" + proc + ":" + cls;
        }
      } catch {}
      RECT r;
      if (IsWindowVisible(fg) && GetWindowRect(fg, out r)) {
        IntPtr mon = MonitorFromWindow(fg, 2);
        if (mon != IntPtr.Zero) {
          MONITORINFO mi = new MONITORINFO();
          mi.cbSize = Marshal.SizeOf(typeof(MONITORINFO));
          if (GetMonitorInfo(mon, ref mi)) {
            RECT m = mi.rcMonitor;
            if (CoversMonitor(r.Left, r.Top, r.Right, r.Bottom, m.Left, m.Top, m.Right, m.Bottom)) {
              return "fullscreen-rect:" + proc + ":" + cls + ":" + r.Left + "," + r.Top + "," + r.Right + "," + r.Bottom + ":" + m.Left + "," + m.Top + "," + m.Right + "," + m.Bottom;
            }
          }
        }
      }
      return "normal:" + proc + ":" + cls;
    } catch (Exception ex) {
      throw new InvalidOperationException("foreground detection failed", ex);
    }
  }

  public static bool IsSuppressedState(string state) {
    return state != null && (state.StartsWith("fullscreen-rect:") || state.StartsWith("fullscreen-quns:"));
  }

  public static bool IsFullscreenOrGame() {
    return IsSuppressedState(ForegroundState());
  }
}
'@
  }
}

function Test-QuietWindowSuppressed {
  try {
    $state = [WQWindowGuard]::ForegroundState()
    return @{ Suppress = [bool]([WQWindowGuard]::IsSuppressedState($state)); State = [string]$state }
  } catch {
    return @{ Suppress = $true; State = ("detector-error: " + $_.Exception.Message) }
  }
}
