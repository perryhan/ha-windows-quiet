' ascii-only: start ha-bridge.ps1 hidden in one layer, remember PID for stop control
Option Explicit
Dim fso, sh, here, bridge, pidFile, obj
Set fso = CreateObject("Scripting.FileSystemObject")
here = fso.GetParentFolderName(WScript.ScriptFullName)
bridge = here & "\ha-bridge.ps1"
pidFile = here & "\ha-bridge.pid"
Set sh = CreateObject("WScript.Shell")
Set obj = sh.Exec("powershell.exe -NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden -File """ & bridge & """")
fso.OpenTextFile(pidFile, 2, True).Write CStr(obj.ProcessID)
