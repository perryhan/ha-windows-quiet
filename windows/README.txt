Windows Quiet Mode - Windows bridge package {version}

1. Extract this zip to any temporary folder.
2. Double-click Install-WindowsQuiet.cmd.
   It installs or updates the bridge for the current Windows user, installs Python 3.12 automatically if needed, registers the watchdog, and starts the bridge. No administrator PowerShell is required for the normal install.
3. If asked, enter the IPv4 address of the machine running Home Assistant (auto-discovery uses homeassistant.local when possible). To skip the prompt:
   powershell -ExecutionPolicy Bypass -File .\Install-WindowsQuiet.ps1 -Allow <HA-IP>
4. In Home Assistant install the Windows Quiet Mode integration (HACS or manual) and add it with this PC's IPv4 address and port 8765. The integration automatically sends its update/settings page to the bridge (quiet-pair.json), so the return-to-PC popup button opens the right page.

Installed folder: %LOCALAPPDATA%\Programs\WindowsQuietBridge
Verify locally: http://127.0.0.1:8765/quiet/status
To update later, extract a newer release and run Install-WindowsQuiet.cmd again. Existing settings and power/audio backups are kept, and the old program folder is backed up as WindowsQuietBridge.bak-<timestamp>.
Power and audio rollback backups are stored under %LOCALAPPDATA%\windows-quiet-mode.

Home Assistant is on a different machine, so HACS by itself cannot install software on Windows. This one-time Windows package is the bridge; pairing after adding the integration is automatic.
See the project README for full documentation and troubleshooting.
