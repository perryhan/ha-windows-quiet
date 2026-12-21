param(
  [int]$BridgePort = 8766,
  [string]$SettingsUrl = ''
)
$ErrorActionPreference = 'Stop'
$here = Split-Path -Parent $MyInvocation.MyCommand.Path
$logFile = Join-Path $here 'quiet-return-popup.log'
function Write-PopupLog([string]$m) {
  try { Add-Content -LiteralPath $logFile -Value ((Get-Date -Format 'yyyy-MM-dd HH:mm:ss') + ' ' + $m) -Encoding ASCII } catch {}
}
function Test-QuietReminderActive {
  # Keep the reminder only while deep quiet is actually wanted, applied, and not suspended.
  try {
    $stateFile = Join-Path $here 'quiet-mode.json'
    if (-not (Test-Path -LiteralPath $stateFile)) { return $false }
    $state = [System.IO.File]::ReadAllText($stateFile, [System.Text.Encoding]::UTF8) | ConvertFrom-Json
    return ($null -ne $state -and [bool]$state.wanted -and [bool]$state.applied -and -not [bool]$state.suspended)
  } catch { return $false }
}
# Manual quiet-popup.json is the fallback. HA pairing in quiet-pair.json takes
# precedence so the integration can keep the settings link up to date.
foreach ($cfgName in @('quiet-popup.json', 'quiet-pair.json')) {
  $cfgFile = Join-Path $here $cfgName
  if (Test-Path -LiteralPath $cfgFile) {
    try {
      $cfg = [System.IO.File]::ReadAllText($cfgFile, [System.Text.Encoding]::UTF8) | ConvertFrom-Json
      if (-not [string]::IsNullOrWhiteSpace([string]$cfg.settings_url)) { $SettingsUrl = ([string]$cfg.settings_url).Trim() }
    } catch { Write-PopupLog ('config-error ' + $cfgName + ' ' + $_.Exception.Message) }
  }
}
$mutex = New-Object System.Threading.Mutex($false, 'Local\WindowsQuietReturnPopup')
$owned = $false
try { $owned = $mutex.WaitOne(0) } catch {}
if (-not $owned) { $mutex.Dispose(); exit 0 }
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
  if (-not (Test-QuietReminderActive)) {
    Write-PopupLog 'popup-suppressed reason=quiet-inactive'
    exit 0
  }
  Add-Type -AssemblyName System.Windows.Forms
  Add-Type -AssemblyName System.Drawing
  [System.Windows.Forms.Application]::EnableVisualStyles()
  Add-Type -TypeDefinition @'
using System.Windows.Forms;
public sealed class QuietToastForm : Form {
  protected override bool ShowWithoutActivation { get { return true; } }
  protected override CreateParams CreateParams {
    get {
      CreateParams cp = base.CreateParams;
      // Tool window: no taskbar button or Alt+Tab entry. NOACTIVATE: a toast never takes focus.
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
  $form = New-Object QuietToastForm
  $form.Text = '回到电脑前了'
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
  $heading.Text = '回到电脑前了'
  $heading.Font = New-Object System.Drawing.Font('Microsoft YaHei UI', 19, [System.Drawing.FontStyle]::Bold, [System.Drawing.GraphicsUnit]::Point)
  $heading.ForeColor = $ink
  $heading.AutoSize = $true
  $heading.Location = New-Object System.Drawing.Point(28, 22)
  $form.Controls.Add($heading)
  $body = New-Object System.Windows.Forms.Label
  $body.Text = "静音模式仍在生效，不会自动解除。`r`n需要正常性能时，可以关闭静音，或打开设置页查看。"
  $body.Font = New-Object System.Drawing.Font('Microsoft YaHei UI', 10.5, [System.Drawing.FontStyle]::Regular, [System.Drawing.GraphicsUnit]::Point)
  $body.ForeColor = $ink
  $body.AutoSize = $true
  $body.MaximumSize = New-Object System.Drawing.Size(430, 0)
  $body.Location = New-Object System.Drawing.Point(30, 76)
  $form.Controls.Add($body)
  $note = New-Object System.Windows.Forms.Label
  $note.Text = '打开设置在默认浏览器进入 Home Assistant 静音控制页。'
  $note.Font = New-Object System.Drawing.Font('Microsoft YaHei UI', 9, [System.Drawing.FontStyle]::Regular, [System.Drawing.GraphicsUnit]::Point)
  $note.ForeColor = $muted
  $note.AutoSize = $true
  $note.Location = New-Object System.Drawing.Point(30, 131)
  $form.Controls.Add($note)
  $btnLater = New-Object System.Windows.Forms.Button
  $btnLater.Text = '稍后处理'
  $btnLater.Location = New-Object System.Drawing.Point(28, 174)
  $btnLater.Size = New-Object System.Drawing.Size(96, 40)
  $btnLater.Font = New-Object System.Drawing.Font('Microsoft YaHei UI', 10, [System.Drawing.FontStyle]::Regular, [System.Drawing.GraphicsUnit]::Point)
  $btnLater.FlatStyle = [System.Windows.Forms.FlatStyle]::Flat
  $btnLater.FlatAppearance.BorderSize = 0
  $btnLater.BackColor = $bg
  $btnLater.ForeColor = $muted
  $btnLater.Cursor = [System.Windows.Forms.Cursors]::Hand
  $btnOff = New-Object System.Windows.Forms.Button
  $btnOff.Text = '关闭静音'
  $btnOff.Location = New-Object System.Drawing.Point(140, 174)
  $btnOff.Size = New-Object System.Drawing.Size(116, 40)
  $btnOff.Font = New-Object System.Drawing.Font('Microsoft YaHei UI', 10, [System.Drawing.FontStyle]::Bold, [System.Drawing.GraphicsUnit]::Point)
  $btnOff.FlatStyle = [System.Windows.Forms.FlatStyle]::Flat
  $btnOff.FlatAppearance.BorderSize = 1
  $btnOff.FlatAppearance.BorderColor = [System.Drawing.Color]::FromArgb(210, 193, 189)
  $btnOff.FlatAppearance.MouseOverBackColor = [System.Drawing.Color]::FromArgb(252, 240, 237)
  $btnOff.BackColor = [System.Drawing.Color]::White
  $btnOff.ForeColor = $danger
  $btnOff.Cursor = [System.Windows.Forms.Cursors]::Hand
  $btnOpen = New-Object System.Windows.Forms.Button
  $btnOpen.Text = '打开静音设置'
  $btnOpen.Location = New-Object System.Drawing.Point(272, 174)
  $btnOpen.Size = New-Object System.Drawing.Size(186, 40)
  $btnOpen.Font = New-Object System.Drawing.Font('Microsoft YaHei UI', 10, [System.Drawing.FontStyle]::Bold, [System.Drawing.GraphicsUnit]::Point)
  $btnOpen.FlatStyle = [System.Windows.Forms.FlatStyle]::Flat
  $btnOpen.FlatAppearance.BorderSize = 0
  $btnOpen.FlatAppearance.MouseOverBackColor = [System.Drawing.Color]::FromArgb(17, 92, 70)
  $btnOpen.BackColor = $accent
  $btnOpen.ForeColor = [System.Drawing.Color]::White
  $btnOpen.Cursor = [System.Windows.Forms.Cursors]::Hand
  $form.Controls.Add($btnLater)
  $form.Controls.Add($btnOff)
  $form.Controls.Add($btnOpen)
  $screenTimer = New-Object System.Windows.Forms.Timer
  $screenTimer.Interval = 250
  $script:popupClosingByGuard = $false
  $screenTimer.Add_Tick({
    if ($script:popupClosingByGuard) { return }
    $probe = Test-QuietWindowSuppressed
    if ($probe.Suppress) {
      $script:popupClosingByGuard = $true
      $script:popupResult = 'suppressed-fullscreen'
      Write-PopupLog ('popup-hidden-midshow state=' + $probe.State)
      $screenTimer.Stop()
      $form.Close()
      return
    }
    if (-not (Test-QuietReminderActive)) {
      $script:popupClosingByGuard = $true
      $script:popupResult = 'quiet-inactive'
      Write-PopupLog 'popup-auto-closed reason=quiet-inactive'
      $screenTimer.Stop()
      $form.Close()
    }
  })
  $screenTimer.Start()
  $form.Add_FormClosed({ try { $screenTimer.Stop() } catch {} })
  if ([string]::IsNullOrWhiteSpace($SettingsUrl)) {
    $btnOpen.Enabled = $false
    $btnOpen.BackColor = [System.Drawing.Color]::FromArgb(176, 190, 184)
    $note.Text = '尚未配置设置页地址：请在 Home Assistant 添加集成完成自动关联，或在本目录 quiet-popup.json 填写 settings_url。'
  }
  $btnLater.Add_Click({ $script:popupResult = 'later'; Write-PopupLog 'action=later'; $form.Close() })
  $btnOpen.Add_Click({
    try {
      $uri = [System.Uri]$SettingsUrl
      if ($uri.Scheme -notin @('http', 'https')) { throw 'settings_url must start with http:// or https://' }
      Start-Process -FilePath $uri.AbsoluteUri
      $script:popupResult = 'settings'
      Write-PopupLog 'action=open-settings'
      $form.Close()
    } catch {
      Write-PopupLog ('error=open-settings ' + $_.Exception.Message)
      $note.ForeColor = $danger
      $note.Text = '打开设置页失败：' + $_.Exception.Message
    }
  })
  $btnOff.Add_Click({
    $btnOpen.Enabled = $false
    $btnOff.Enabled = $false
    $btnLater.Enabled = $false
    $note.ForeColor = $accent
    $note.Text = '正在关闭静音并恢复原来的电源与音量设置…'
    [System.Windows.Forms.Application]::DoEvents()
    try {
      $resp = Invoke-WebRequest -Uri ('http://127.0.0.1:' + $BridgePort + '/quiet/off') -UseBasicParsing -TimeoutSec 20
      if ($resp.StatusCode -lt 200 -or $resp.StatusCode -ge 300) { throw ('HTTP ' + [string]$resp.StatusCode) }
      $script:popupResult = 'quiet-off'
      Write-PopupLog ('action=quiet-off http=' + [string]$resp.StatusCode)
      $form.Close()
    } catch {
      Write-PopupLog ('error=quiet-off ' + $_.Exception.Message)
      $note.ForeColor = $danger
      $note.Text = '关闭静音失败：' + $_.Exception.Message
      $btnLater.Enabled = $true
      $btnOff.Enabled = $true
      if (-not [string]::IsNullOrWhiteSpace($SettingsUrl)) { $btnOpen.Enabled = $true }
    }
  })
  $form.Add_Shown({
    Write-PopupLog 'popup-shown'
    Write-PopupLog ('popup-position x=' + $form.Left + ' y=' + $form.Top + ' w=' + $form.Width + ' h=' + $form.Height + ' work_right=' + $area.Right + ' work_bottom=' + $area.Bottom)
  })
  $script:popupResult = 'closed'
  # Modeless toast: show without activation, then pump messages until the user acts or closes it.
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
