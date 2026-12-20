param(
  [int]$BridgePort = 8766
)
$ErrorActionPreference = 'Stop'
$here = Split-Path -Parent $MyInvocation.MyCommand.Path
$logFile = Join-Path $here 'quiet-schedule-popup.log'
function Write-PopupLog([string]$m) {
  try { Add-Content -LiteralPath $logFile -Value ((Get-Date -Format 'yyyy-MM-dd HH:mm:ss') + ' ' + $m) -Encoding ASCII } catch {}
}
$mutex = New-Object System.Threading.Mutex($false, 'Local\WindowsQuietReturnPopup')
$owned = $false
try { $owned = $mutex.WaitOne(0) } catch {}
if (-not $owned) { Write-PopupLog 'popup-suppressed reason=another-popup'; $mutex.Dispose(); exit 0 }
try {
  try {
    . (Join-Path $here 'quiet-popup-guard.ps1')
    Initialize-QuietWindowGuard
  } catch {
    Write-PopupLog ('popup-suppressed reason=guard-init-error ' + $_.Exception.Message)
    exit 0
  }
  $guardCheck = Test-QuietWindowSuppressed
  if ($guardCheck.Suppress) {
    Write-PopupLog ('popup-suppressed reason=fullscreen-or-game state=' + $guardCheck.State)
    exit 0
  }
  Add-Type -AssemblyName System.Windows.Forms
  Add-Type -AssemblyName System.Drawing
  [System.Windows.Forms.Application]::EnableVisualStyles()
  Add-Type -TypeDefinition @'
using System.Windows.Forms;
public sealed class QuietBusyToastForm : Form {
  protected override bool ShowWithoutActivation { get { return true; } }
  protected override CreateParams CreateParams {
    get {
      CreateParams cp = base.CreateParams;
      // Tool window without taskbar/Alt+Tab entry; NOACTIVATE keeps focus where it was.
      cp.ExStyle |= 0x00000080 | 0x08000000;
      return cp;
    }
  }
}
'@ -ReferencedAssemblies @('System.Windows.Forms.dll')
  $bg = [System.Drawing.Color]::FromArgb(246, 248, 247)
  $ink = [System.Drawing.Color]::FromArgb(28, 45, 40)
  $muted = [System.Drawing.Color]::FromArgb(91, 108, 102)
  $accent = [System.Drawing.Color]::FromArgb(21, 112, 86)
  $danger = [System.Drawing.Color]::FromArgb(176, 65, 55)
  $form = New-Object QuietBusyToastForm
  $form.Text = '正在使用电脑'
  $form.ClientSize = New-Object System.Drawing.Size(486, 238)
  $form.StartPosition = [System.Windows.Forms.FormStartPosition]::Manual
  $form.FormBorderStyle = [System.Windows.Forms.FormBorderStyle]::FixedDialog
  $form.MaximizeBox = $false
  $form.MinimizeBox = $false
  $form.ShowInTaskbar = $false
  $form.TopMost = $true
  $area = [System.Windows.Forms.Screen]::PrimaryScreen.WorkingArea
  $margin = 16
  $form.Location = New-Object System.Drawing.Point(($area.Right - $form.Width - $margin), ($area.Bottom - $form.Height - $margin))
  $form.BackColor = $bg
  $form.Font = New-Object System.Drawing.Font('Microsoft YaHei UI', 10.5, [System.Drawing.FontStyle]::Regular, [System.Drawing.GraphicsUnit]::Point)
  $form.Icon = [System.Drawing.SystemIcons]::Information
  $heading = New-Object System.Windows.Forms.Label
  $heading.Text = '正在使用，已延迟静音'
  $heading.Font = New-Object System.Drawing.Font('Microsoft YaHei UI', 19, [System.Drawing.FontStyle]::Bold, [System.Drawing.GraphicsUnit]::Point)
  $heading.ForeColor = $ink
  $heading.AutoSize = $true
  $heading.Location = New-Object System.Drawing.Point(28, 22)
  $form.Controls.Add($heading)
  $body = New-Object System.Windows.Forms.Label
  $body.Text = "到了定时静音时间，检测到电脑仍在使用。`r`n本次不会自动静音；需要安静时可立即开启。"
  $body.Font = New-Object System.Drawing.Font('Microsoft YaHei UI', 10.5, [System.Drawing.FontStyle]::Regular, [System.Drawing.GraphicsUnit]::Point)
  $body.ForeColor = $ink
  $body.AutoSize = $true
  $body.MaximumSize = New-Object System.Drawing.Size(430, 0)
  $body.Location = New-Object System.Drawing.Point(30, 76)
  $form.Controls.Add($body)
  $note = New-Object System.Windows.Forms.Label
  $note.Text = '「立即静音」会开启静音并降低音量；不会自动开启。'
  $note.Font = New-Object System.Drawing.Font('Microsoft YaHei UI', 9, [System.Drawing.FontStyle]::Regular, [System.Drawing.GraphicsUnit]::Point)
  $note.ForeColor = $muted
  $note.AutoSize = $true
  $note.Location = New-Object System.Drawing.Point(30, 131)
  $form.Controls.Add($note)
  $btnLater = New-Object System.Windows.Forms.Button
  $btnLater.Text = '暂不静音'
  $btnLater.Location = New-Object System.Drawing.Point(28, 174)
  $btnLater.Size = New-Object System.Drawing.Size(104, 40)
  $btnLater.Font = New-Object System.Drawing.Font('Microsoft YaHei UI', 10, [System.Drawing.FontStyle]::Regular, [System.Drawing.GraphicsUnit]::Point)
  $btnLater.FlatStyle = [System.Windows.Forms.FlatStyle]::Flat
  $btnLater.FlatAppearance.BorderSize = 0
  $btnLater.BackColor = $bg
  $btnLater.ForeColor = $muted
  $btnLater.Cursor = [System.Windows.Forms.Cursors]::Hand
  $btnOn = New-Object System.Windows.Forms.Button
  $btnOn.Text = '立即静音'
  $btnOn.Location = New-Object System.Drawing.Point(272, 174)
  $btnOn.Size = New-Object System.Drawing.Size(186, 40)
  $btnOn.Font = New-Object System.Drawing.Font('Microsoft YaHei UI', 10, [System.Drawing.FontStyle]::Bold, [System.Drawing.GraphicsUnit]::Point)
  $btnOn.FlatStyle = [System.Windows.Forms.FlatStyle]::Flat
  $btnOn.FlatAppearance.BorderSize = 0
  $btnOn.FlatAppearance.MouseOverBackColor = [System.Drawing.Color]::FromArgb(17, 92, 70)
  $btnOn.BackColor = $accent
  $btnOn.ForeColor = [System.Drawing.Color]::White
  $btnOn.Cursor = [System.Windows.Forms.Cursors]::Hand
  $form.Controls.Add($btnLater)
  $form.Controls.Add($btnOn)
  $screenTimer = New-Object System.Windows.Forms.Timer
  $screenTimer.Interval = 250
  $script:popupClosingByGuard = $false
  $screenTimer.Add_Tick({
    $probe = Test-QuietWindowSuppressed
    if ($probe.Suppress -and -not $script:popupClosingByGuard) {
      $script:popupClosingByGuard = $true
      $script:popupResult = 'suppressed-fullscreen'
      Write-PopupLog ('popup-hidden-midshow state=' + $probe.State)
      $screenTimer.Stop()
      $form.Close()
    }
  })
  $screenTimer.Start()
  $form.Add_FormClosed({ try { $screenTimer.Stop() } catch {} })
  $btnLater.Add_Click({
    $script:popupResult = 'later'
    Write-PopupLog 'action=dismiss'
    $form.Close()
  })
  $btnOn.Add_Click({
    $btnOn.Enabled = $false
    $btnLater.Enabled = $false
    $note.ForeColor = $accent
    $note.Text = '正在开启静音模式…'
    [System.Windows.Forms.Application]::DoEvents()
    try {
      $resp = Invoke-WebRequest -Uri ('http://127.0.0.1:' + $BridgePort + '/quiet/on') -UseBasicParsing -TimeoutSec 20
      if ($resp.StatusCode -lt 200 -or $resp.StatusCode -ge 300) { throw ('HTTP ' + [string]$resp.StatusCode) }
      $reply = [string]$resp.Content
      if ($reply -notmatch '(?i)QUIET ON') { throw ('unexpected reply: ' + $reply) }
      $script:popupResult = 'quiet-on'
      Write-PopupLog ('action=quiet-on http=' + [string]$resp.StatusCode)
      $form.Close()
    } catch {
      Write-PopupLog ('error=quiet-on ' + $_.Exception.Message)
      $note.ForeColor = $danger
      $note.Text = '开启静音失败：' + $_.Exception.Message
      $btnLater.Enabled = $true
      $btnOn.Enabled = $true
    }
  })
  $form.Add_Shown({
    Write-PopupLog 'popup-shown'
    Write-PopupLog ('popup-position x=' + $form.Left + ' y=' + $form.Top + ' w=' + $form.Width + ' h=' + $form.Height + ' work_right=' + $area.Right + ' work_bottom=' + $area.Bottom)
  })
  $script:popupResult = 'closed'
  [void]$form.Show()
  [System.Windows.Forms.Application]::Run($form)
  Write-PopupLog ('popup-closed result=' + $script:popupResult)
  $form.Dispose()
} catch {
  Write-PopupLog ('popup-error ' + $_.Exception.Message)
} finally {
  try { if ($owned) { $mutex.ReleaseMutex() } } catch {}
  $mutex.Dispose()
}
exit 0
