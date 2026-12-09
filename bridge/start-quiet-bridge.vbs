' ascii-only: start the quiet bridge (loopback 8766) and the LAN gate (8765) hidden
Option Explicit
Dim fso, sh, here
Set fso = CreateObject("Scripting.FileSystemObject")
Set sh = CreateObject("WScript.Shell")
here = fso.GetParentFolderName(WScript.ScriptFullName)

' 1) loopback bridge: ha-bridge.ps1 on 127.0.0.1:8766
sh.Run "powershell.exe -NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden -File """ & here & "\ha-bridge.ps1""", 0, False

' 2) LAN gate: lan-proxy.py on 0.0.0.0:8765 (python3.12.exe is the only python the firewall allows)
sh.Run """" & "C:\program files\windowsapps\pythonsoftwarefoundation.python.3.12_3.12.2800.0_x64__qbz5n2kfra8p0\python3.12.exe" & """ """ & here & "\lan-proxy.py""", 0, False
