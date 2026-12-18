' ascii-only: start ha-bridge.ps1 hidden in one layer. PID file is written by ha-bridge.ps1 itself.
Option Explicit
Dim fso, sh, here, bridge
Set fso = CreateObject("Scripting.FileSystemObject")
here = fso.GetParentFolderName(WScript.ScriptFullName)
bridge = here & "\ha-bridge.ps1"
Set sh = CreateObject("WScript.Shell")
' Run with window style 0 so PowerShell does not attach a visible Windows Terminal window.
sh.Run "powershell.exe -NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden -File """ & bridge & """", 0, False