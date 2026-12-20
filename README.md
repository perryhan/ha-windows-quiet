# Windows Quiet Mode for Home Assistant

把 Windows 主机的「静音档」接进 Home Assistant。夜间需要安静时可一键开启，也可以在集成里设置每日定时：到开始时间先看电脑是不是真的空闲，仍在操作就跳过这次自动开启；到结束时间关闭。开启后收紧 CPU 性能与能耗，并把系统音量静音。静音期间如果你离开电脑后又回来，屏幕右下角只弹一次小窗提醒你「回到电脑前了」；这个提醒不会解除静音、也不会调回音量，静音会一直保持到你关闭开关或定时结束。

- 自定义集成（config flow，无 YAML），原生 UI 即可添加
- **内置每日定时（空闲才自动开）**：在集成的「配置」里勾选启用并填写开始/结束时间，例如每晚 23:00 开启静音、08:00 关闭。到开始时间仅当键鼠空闲达到「离开判定时间」才开启；仍在用电脑或无法确认空闲则跳过本次，不事后突然补开。结束时间总是关闭。支持跨午夜；默认关闭，不影响已有安装
- 自带 Lovelace 卡片（`windows-quiet-card`），无需 HACS 前端资源；显示静音状态以及 CPU 使用率、内存、音量、风扇转速
- Windows 侧一键安装包：双击安装桥、自愈任务和 Python 依赖；HA 集成添加成功后自动把本机设置深链关联到提醒浮窗
- **回到电脑时的提醒**（之前叫「回座提醒」）：用键鼠空闲时间判断你是否离开后又回来；回来时在屏幕右下角弹一次普通小窗提醒你，**只是提醒，不会自动解除静音或恢复音量**。提醒可以在 HA 单独关闭，离开多久算离开也可调，同一阈值也用于判断定时开始能否自动开启
- 软件降噪只调 Windows 电源策略和系统音量，不杀进程、不改 BIOS / 风扇曲线

> 命名：集成域名 `windows_quiet`，实体形如 `switch.windows_quiet_<host>_quiet_mode`；`<host>` 是添加集成时填写的主机标识。

---

## 1. 它是怎么工作的

```
Home Assistant
      │ HTTP /quiet/{status|on|off|restore|metrics|guard|pair}
      ▼
Windows 0.0.0.0:8765  lan-proxy.py  ← LAN 白名单网关
      │ HTTP 127.0.0.1:8766
      ▼
      ha-bridge.ps1                ← powercfg / Core Audio，实际开关与状态
      ▲ 读取心跳（/quiet/metrics 原样返回）
      │
      quiet-activity-guard.ps1     ← 每秒只读采样用户空闲时间，只写心跳

quiet-watchdog.ps1（每分钟计划任务）→ 检查并拉起 proxy / bridge / guard
```

- `lan-proxy.py`：只接受回环地址和 `ALLOW` 白名单中的地址；只转发 `/quiet/` 下的 GET 请求。默认 `ALLOW = ()`，因此从局域网访问前必须用 `-Allow` 填写允许访问的 Home Assistant 主机地址。
- `ha-bridge.ps1`：只监听 `127.0.0.1:8766`，执行 `powercfg` 与音频控制，并通过 `metrics.ps1` 输出只读指标。
- `quiet-activity-guard.ps1` + `quiet-return-popup.ps1`：独立进程只读取 Windows 用户输入空闲时间并写心跳；静音生效且提醒开启时，检测到你离开后重新使用电脑就在屏幕右下角弹一次普通浮窗。它不向桥发送开关命令，也不修改电源或音量。
- `quiet-watchdog.ps1`：由 Windows 计划任务 `WindowsQuietWatchdog` 每分钟运行，负责让代理、桥和空闲观测进程保持存活；它只巡检，不会自动开启或解除静音。
- 自动关联：HA 配置条目加载成功后，把「来自 HA 的可达 URL + 本机静音开关的设置深链」通过 `/quiet/pair` 写进 Windows 桥的 `quiet-pair.json`；浮窗优先读它，手写的 `quiet-popup.json` 保留作后备。HA 地址改变或条目重载后会自动刷新。

## 2. 安装顺序：Windows 一键包 → HA 添加集成

> 为什么要两步？HACS 只安装 Home Assistant 里的代码，HA 运行在另一台机器上，不能替 Windows 双击程序或替用户同意安装依赖。所以 Windows 侧需要一个一次性的安装包；之后在 HA 里添加集成，**深链关联由 HA 自动完成**，不需要手填设置地址。

### 第 1 次点按：在 Windows 上运行一键安装包

1. 从 [GitHub Releases](https://github.com/perryhan/ha-windows-quiet/releases/latest) 下载 `windows-quiet-bridge-v0.7.1.zip`，解压到任意临时目录。
2. 双击解压目录里的 **`Install-WindowsQuiet.cmd`**。不需要管理员权限；进度窗口会显示每一步，结束后按任意键关闭。
3. 安装器会：
   - 找已有的 64 位 Python 3；找不到时自动用 `winget` 以当前用户安装 Python 3.12，没有 winget 时从 python.org 下载官方安装器静默安装；
   - 把运行时部署到固定目录 `%LOCALAPPDATA%\Programs\WindowsQuietBridge`（以后临时解压目录可以删掉）；
   - 注册每分钟巡检的 `WindowsQuietWatchdog` 计划任务并立即启动桥、LAN 代理和空闲观测进程；
   - 首次运行询问允许访问的 Home Assistant IPv4 地址。若 `homeassistant.local` / `homeassistant` 能解析，会作为默认值显示，直接回车即可；也可提前传入 `-Allow`。
   - 已安装过时，先把旧安装目录完整备份成同级的 `WindowsQuietBridge.bak-<时间戳>`，保留配置、配对文件、日志和电源/音频备份，再停止旧运行时并换成新版本。
4. 若只想本地用，也可以在普通 PowerShell 中指定地址：
   ```powershell
   powershell -NoProfile -ExecutionPolicy Bypass -File .\Install-WindowsQuiet.ps1 -Allow <HA-IP>
   ```
   多个 HA 地址用逗号或空格分隔；默认 LAN 端口 8765，可用 `-Port` 改。重复运行或升级时不传 `-Allow` / `-Port` 会沿用已有安装目录中的白名单与端口。
5. 首次启动时 Windows 防火墙可能询问是否允许 Python 通信，请只勾选**专用网络**并允许；没有弹窗却连不上时，检查入站规则是否放行了新装的 `python.exe` / `pythonw.exe`。

> 一键包包含完整的 `bridge/`（含 `audio-control.ps1`、`metrics.ps1`、看门狗、活动守卫和提醒浮窗），不需要另外手动复制脚本。高级用户仍可直接运行 `bridge/install.ps1`，参数和以前相同。卸载：运行安装目录内 `bridge\install.ps1 -Uninstall`，它会移除静音巡检计划任务，不删除备份或用户文件。

### 第 2 次点按：在 HA 安装集成并填写本机地址

```text
HACS → Windows Quiet Mode → 安装并重启 HA（如需）
设置 → 设备与服务 → 添加集成 → Windows Quiet Mode
填 Windows 主机 IPv4 与端口（默认 8765）→ 提交
```

添加时会探测 `/quiet/status`，连不上会拒绝创建。成功后配置条目开始加载实体；**加载完成时 HA 自动调用桥的 `/quiet/pair`**，把可用 URL 与主开关实体深链写入 `quiet-pair.json`。提醒浮窗的「打开静音设置」按钮会直接打开该实体设置页。以后 HA 地址变化、集成重载或选项更新时都会重新配对。无需创建 HA 自动化，也不需要编辑 YAML。

### HACS / 手动安装

- **HACS**：项目已申请进入 HACS 默认商店；收录后直接在 HACS → Integrations 搜索 **Windows Quiet Mode** 安装。收录前可用 HACS → 集成 → 右上角菜单 → 自定义仓库，填入 `https://github.com/perryhan/ha-windows-quiet`，类型选 **Integration**，再搜索安装并重启 HA。
- **手动**：把 `custom_components/windows_quiet` 复制到 HA 配置目录的 `custom_components/` 下并重启。需要 **0.7.1** 才带「空闲才自动开启」的每日定时；自动配对从 0.6.0 起支持，只升级 HA 侧仍兼容旧桥，只是旧桥没有自动配对时，浮窗按钮需沿用下面的人工后备配置。

### 可选的后备：手工指定浮窗设置页

正常安装不需要这一步。只有在旧桥或自动配对失败时才手写 `quiet-popup.json`（UTF-8）：`{"settings_url":"<HA 可达地址>/config/entities?more-info-entity-id=<主开关实体ID>&more-info-view=settings"}`。主开关实体 ID 通常是 `switch.windows_quiet_<host>_quiet_mode`，以实体页实际显示为准。`quiet-pair.json` 存在时优先于手工文件；两者都没有时浮窗照常显示，只禁用「打开静音设置」按钮。

### 验证（Windows 本机）

```powershell
curl http://127.0.0.1:8765/quiet/status
curl http://127.0.0.1:8765/quiet/metrics
schtasks /Query /TN WindowsQuietWatchdog
```

`OFF` 表示静音未开启，`ON` 表示深静音已实际应用；可用 `quiet_applied`、`cpu_cap_percent`、`audio_muted` 核实。自动关联成功后，安装目录会有 `quiet-pair.json`，内容 `source=home_assistant` 与正确的 `settings_url`。

> 手动控制（不需要 HA 时）：在 Windows 本机访问 `http://127.0.0.1:8765/quiet/on`、`/quiet/off`、`/quiet/status`。不要从本机的 LAN 地址访问，因为本机 LAN IP 不在白名单；127.0.0.1 永远允许。也可运行 `ha-bridge-control.ps1 start|stop|status` 管理桥进程。

## 4. 实体与卡片（0.7.1）

| 实体 | 说明 |
|---|---|
| `switch.windows_quiet_<host>_quiet_mode` | 静音开关。状态 `ON` 表示深静音已实际生效，`OFF` 表示已关闭。属性包括最新指标（`cpu_cap_percent`、`volume_percent`、`audio_muted` 等）以及提醒状态：`quiet_requested`、`quiet_applied`、`activity_guard_enabled`、`activity_guard_idle_seconds`、`activity_guard_alive`、`activity_guard_active`、`user_idle_seconds`、`activity_suspended`、`suspended_reason` |
| `switch.windows_quiet_<host>_activity_guard` | **回到电脑时的提醒开关**（实体 ID 为兼容旧版仍叫 `activity_guard`）。开：离开后回来时弹一次提醒小窗；关：不弹提醒。它**不会改变已开启的静音档，也不会恢复音量**。旧版桥没有该能力时实体为不可用 |
| `number.windows_quiet_<host>_idle_wait_before_quiet_applies` | 离开判定时间（秒），默认 **120**，可调范围 **15–3600**。距最后一次键盘/鼠标输入达到此秒数视为离开，之后再输入视为回到电脑前；内置定时到开始时间也用它判断是否空闲。中文界面名「离开判定时间」 |
| `sensor.windows_quiet_<host>_cpu_usage` | CPU 使用率（%，0.5 秒采样）。`cpu_cap_percent` 是 AC 最大处理器状态上限，不是实测频率 |
| `sensor.windows_quiet_<host>_memory_usage` | 内存使用率（%），属性含已用 / 总内存（MB） |
| `sensor.windows_quiet_<host>_volume` | 当前系统音量（%），属性 `muted` 表示是否静音 |
| `sensor.windows_quiet_<host>_fan_speed` | 风扇转速（RPM）；系统不暴露读数时为「不可用」 |

卡片示例（把实体替换为自己的）：

```yaml
type: custom:windows-quiet-card
entity: switch.windows_quiet_<host>_quiet_mode
```

卡片由集成自动注册（`/windows_quiet/quiet-card.js?v=5`），不需要手动添加资源。点击卡片可切换静音模式，下方四块显示 CPU 使用率（附「CPU 上限」）、内存、音量、风扇转速。

手动开启（或内置定时到点时已空闲满离开判定时间）会立即套用深静音并一直保持。卡片不再显示暂缓或待命状态；你离开再回来时只提醒，不自动解除静音。关闭开关（或等到内置定时的结束时间）才会还原电源设置与音量。

> 升级自 0.4.0 时，已有实体 ID 保持不变（上表沿用旧 ID）；新装时实际 entity_id 按英文名生成，请在设备页确认。

### 离开电脑再回来时的提醒（0.5.0 起，0.7.0 起名称更直白）

**先看一个例子**：23:00 前你已经离开电脑，超过「离开判定时间」（默认 120 秒）没有动键盘鼠标 → 23:00 到点自动开启静音 → 你回来摸了一下鼠标 → 右下角弹出一张小窗「回到电脑前了」。它只是告诉你：你回来了，但电脑仍保持静音；如果你要继续玩游戏或看视频，请自己点小窗上的「关闭静音」，或者不用管它、到 08:00 定时结束会自动关闭。如果你 23:00 时还在用电脑，这次自动开启会被跳过，也不会弹窗。

- **状态判定**：距最后一次键盘/鼠标输入达到「离开判定时间」视为离开，此时 `activity_guard_active=false`；再次输入使空闲时间低于该值即为回到电脑前，`activity_guard_active=true`。判定只看空闲时间，不采集键鼠内容。
- **开启静音**：手动点开关（或直接请求桥 `/quiet/on`）无论当时是否活跃、是否打开提醒，都立即实际应用 CPU 上限 65%、1800 MHz 等深静音设置并静音。内置定时的自动开启则要求到点时电脑已空闲达到离开判定时间；不满足只跳过当次。开启生效后 `quiet_requested=true`、`quiet_applied=true`、`activity_suspended=false`。
- **回到电脑前**：静音、限频和系统静音状态全部保持不变。活动守卫只在 `activity_guard_active` 从 `false` 变为 `true` 且静音生效、提醒开关打开时，在屏幕右下角弹一次普通浮窗；浮窗不依赖手机在线或 HA 自动化。
- **关闭静音开关**：立即取消静音请求，从本次备份恢复电源与音量（`OFF`）。
- **提醒开关 / 离开判定时间**：提醒开关只决定是否弹窗，不操作静音，也不解除定时的空闲检查（观测进程仍写心跳）；离开判定时间同时影响弹窗和定时自动开启的门槛。HA 中可直接改数值实体，或调用桥的 `GET /quiet/guard?enabled=true|false&idle_seconds=N`。
- **兼容字段**：`activity_suspended` 与 `suspended_reason` 仍保留在接口中，0.5.0 下分别为 `false` 和空字符串；旧接口 `/quiet/_suspend` 为空操作。

#### 提醒如何送达

当你回来时，由 Windows 本机在右下角弹出非阻断浮窗显示「回到电脑前了」，说明静音模式仍在生效、不会自动解除。浮窗沿用简洁卡片样式，是普通 WinForms 窗口，**不是 Windows 系统通知，也不是模态对话框**：显示时不抢焦点、不出现在任务栏或 Alt+Tab，不锁定主界面，可以继续操作其它窗口；只有点击它自身的小卡片时才接收鼠标操作，需用户点击按钮或关闭才消失。三个按钮：稍后处理只关浮窗（静音继续）；关闭静音调用本机桥 `/quiet/off`（手动结束静音）；打开静音设置用默认浏览器打开 Home Assistant 的静音模式实体设置页：0.6.0 起由 HA 添加集成后自动配对，地址优先读 `quiet-pair.json`，手写 `quiet-popup.json` 仅作后备；两者都没有时按钮禁用。无需创建 HA 自动化，也不依赖手机推送是否在线；`quiet-activity-guard.log` 的 `return-popup-launched` 与 `quiet-return-popup.log` 的 `popup-shown` 是已显示的证据。

提醒只在「离开 → 回来」的上升沿弹一次；静音开着但一直没有离开再回来时不会打扰。若还想同步推送到手机，可自行在 HA 中用 `activity_guard_active` 由 `false` 变 `true` 做自动化，并确认手机 Companion App 已连接推送。

### 指标从哪来、能到什么程度

桥的 `GET /quiet/metrics` 返回 JSON，例如：

```json
{"ok":true,"timestamp":"2026-12-16T00:02:00+08:00","cpu_percent":10.6,"cpu_cap_percent":100,"memory_percent":59.7,"memory_total_mb":32536,"memory_used_mb":18422,"volume_percent":51,"audio_muted":false,"fan_rpm":null,"fan_available":false,"user_idle_seconds":496.2,"quiet_requested":false,"quiet_applied":false,"activity_guard_enabled":true,"activity_guard_idle_seconds":120,"activity_guard_alive":true,"activity_suspended":false,"suspended_reason":"","activity_guard_active":false}
```

| 指标 | 数据来源 | 说明 |
|---|---|---|
| CPU 使用率 | `kernel32!GetSystemTimes`，两次采样间隔约 0.5 秒 | 普通权限可读；采样期间桥的其它请求会排队约 0.5 秒 |
| CPU 上限 | 当前电源方案 AC 的 `PROCTHROTTLEMAX` | 深静音生效时 65%，常规通常 100% |
| 内存使用率 | `kernel32!GlobalMemoryStatusEx` | 附总内存 / 已用内存（MB） |
| 音量 / 静音 | Core Audio `IAudioEndpointVolume`（经 `audio-control.ps1`） | 标量音量 ×100；静音时保留原音量数值，`audio_muted=true` |
| 风扇转速 | WMI `Win32_Fan.DesiredSpeed` | 多数主板对普通用户不暴露 RPM。在 Z790M AORUS ELITE 上该值为空、无 RPM 字段，`Win32_TemperatureProbe` 也为空，`MSAcpi_ThermalZoneTemperature` 拒绝访问；因此 `fan_rpm=null`、`fan_available=false`，传感器显示「不可用」。真实转速通常需要管理员硬件监控（如 LibreHardwareMonitor）或 BIOS；若 WMI 暴露数值，本集成会自动显示 |
| 用户空闲 | `user32!GetLastInputInfo` + `kernel32!GetTickCount` | 整机最后一次键盘/鼠标输入到现在的秒数 |

- 指标接口只读，不改电源、音量或风扇。协调器每轮先取状态与指标，桥的指标失败只影响传感器，不影响开关状态。
- 空闲观测进程每秒只读采样；HA 在请求命令和设置变更后立即刷新一次，传感器与心跳在无事件时按轮询间隔更新（默认 30 秒）。

## 5. 配置选项：内置每日定时与刷新

进入 **设置 → 设备与服务 → Windows Quiet Mode → 配置**，可以设置：

| 选项 | 默认 | 说明 |
|---|---|---|
| 启用每日定时 | 关闭 | 勾选后，每天在开始时间检查空闲并开启静音，在结束时间关闭静音 |
| 开始时间（空闲时开启静音） | `23:00` | 每天到点读取桥的活动指标；只有空闲观测心跳新鲜且空闲时间达到「离开判定时间」才调用 `/quiet/on`。仍在使用、观测不可用或读指标失败则跳过本次 |
| 结束时间（关闭静音） | `08:00` | 每天到点无条件调用桥的 `/quiet/off`（恢复电源设置与音量），不看是否空闲 |
| 轮询间隔（秒） | `30` | 5–3600 秒；决定 HA 多久刷新一次状态、指标与心跳 |

- **跨午夜**：结束时间早于开始时间就是跨午夜，例如 23:00 到 08:00 会在当晚 23:00 开启、次日 08:00 关闭。
- **时间校验**：开始和结束可以是任意两个不同的 24 小时制时间；两者相同会提示错误且不保存。时间按 Home Assistant 所在系统的本地时区计算。
- **默认关闭**：从旧版升级时不会擅自改变现有开关状态或定时；开启并保存后，集成会在每天的两个时间点自动执行。手动开关仍然可用（包括你在 23:00 时仍用电脑、自动开启被跳过后手动打开静音）；如果中途手动改过状态，到下一个开始/结束时间仍按定时执行。
- **与旧的手写自动化并存**：若你以前自己写过 23:00/08:00 的 HA 自动化，内置定时与它同时存在不会把状态设错（桥对重复的开关请求是幂等的），但同一边界会收到重复请求；建议在新版内置定时启用后停用那条旧自动化，集成不会自动修改或删除你的 `automations.yaml`。
- **触发时刻**：定时是 HA 内按本地时钟触发的；如果那个时刻 HA 正在停机或重启，不会在恢复后补执行，要到下一个时间边界才触发。到开始时间若因仍在操作、守卫心跳过期、无法读取活动指标而跳过，也只跳过这一次，不会稍后重试或延迟补开。

**回到电脑时的提醒开关**（`switch...activity_guard`）只控制回座弹窗，不影响静音开关和定时是否执行。**离开判定时间**（`number...`，15–3600 秒，默认 120）既决定回座弹窗何时判定为离开，也决定开始时间自动开启静音的空闲门槛。二者都是设备下的独立实体，可直接在仪表盘或自动化里调用。

## 6. 深静音档到底改了什么

| 电源项 | GUID | 深静音生效时 | 恢复时 |
|---|---|---|---|
| 处理器最大状态 (AC) | `bc5038f7-23e0-4960-96da-33abaf5935ec` | 65 % | 从备份还原 |
| 处理器性能提升模式 | `be337238-0d82-4146-a960-4f3749d470c7` | 0（禁用） | 从备份还原 |
| 系统散热方式 (AC) | `94d3a615-a899-4ac5-ae2b-e4d8f634367f` | 0（被动 Passive） | 从备份还原 |
| AC 最大频率 / 类别 0 | `75b0ae3f-bce0-45a7-8c89-c9611c25e100` | 1800 MHz | 从备份还原；旧备份无此项则 0（不限） |
| AC 最大频率 / 类别 1 | `75b0ae3f-bce0-45a7-8c89-c9611c25e101` | 1800 MHz | 从备份还原；旧备份无此项则 0（不限） |
| 异构调度策略 (AC) | `93b8b6dc-0698-4d1c-9ee4-0644e900c85d` | 3（高效处理器） | 从备份还原；旧备份无此项则 5（自动） |
| 系统音量 | — | 静音（旧音量单独写入音频备份） | 还原原音量与静音标志 |

两项 AC 频率上限分别对应性能核与能效核。桥启动参数可用 `-MaxFrequencyMhz`（0–20000，默认 1800，0 表示不限）和 `-SchedulerPolicy`（0–5，默认 3）调整深静音档。

开启时写入 `power-backup-YYYYMMDD-HHMMSS.json` 与 `audio-backup-*.json`，再修改电源与静音；`off` 会恢复本次有效备份与音量。后续回到电脑时的提醒不会重新写备份或覆盖「原始值」；手工实验的 `power-backup-manual-*.json` 会被忽略。备份位于 `%LOCALAPPDATA%\windows-quiet-mode\`。

**实测参考（本机 i7-13700K，2026-12-15）**：Windows Energy Meter 的 RAPL CPU 封装功率 5 次均值，原始约 23.5 W / 3007 MHz；深静音档约 12.9 W / 1822 MHz，封装功率约降 45%。这是 CPU 侧功率/频率代理指标，不是声压测量。真正的风扇最低转速由 BIOS / EC 决定，本集成不会改风扇曲线，也不能保证完全无声。

## 7. 排错

- **集成添加时报无法连接**：先在 HA 主机上 `curl http://<windows-ip>:8765/quiet/status`；检查 `install.ps1 -Allow` 是否含 HA 的 IP，以及 Windows 防火墙是否放行 python。
- **回到电脑时没有弹出提醒**：确认主开关为 `on` 且属性 `quiet_applied=true`、提醒开关为 `on`；需要先离开满「离开判定时间」（默认 120 秒），再回来操作键鼠，触发 `activity_guard_active` 由 `false` 到 `true`。检查 `quiet-activity-guard.log` 是否有 `return-popup-launched`，以及同目录 `quiet-return-popup.log` 是否有 `popup-shown`；浮窗不依赖 Windows 通知设置。提醒不会解除静音。
- **到了开始时间没有自动开静音**：这是设计内的空闲门控。先确认当时键鼠空闲已达到「离开判定时间」（默认 120 秒）、`sensor`/桥指标显示 `activity_guard_alive=true`；查看 HA 日志中 `windows_quiet` 的 `Scheduled quiet on skipped`（正在使用或活动数据不可用、读取指标失败）或 `Scheduled quiet on failed`（到点发开关命令失败）。跳过不会补开；需要静音可随时手动打开开关或请求 `/quiet/on`。若结束时间没有关闭，检查日志中的 `Scheduled quiet off`，结束边界不受空闲限制。
- **开关显示 OFF/ON 与物理状态**：0.5.0 的 `ON` 就表示深静音已实际生效；可用 `/quiet/metrics` 的 `quiet_applied` 与 `cpu_cap_percent` / `audio_muted` 复核。
- **实体偶尔 unavailable 或刷新有延迟**：桥是单线程的，执行 `on/off` 时并发状态查询可能由代理短时返回上一次缓存；默认 30 秒轮询，命令后会立即请求刷新。若长时间不可用，检查看门狗状态与端口监听。
- **重启后桥没起来**：检查计划任务 `WindowsQuietWatchdog` 和安装目录里的 `quiet-watchdog-state.json`（`bridgeHealthy`、`proxyHealthy`、`guardHealthy`）。默认安装目录是 `%LOCALAPPDATA%\Programs\WindowsQuietBridge`；旧版手工放在「启动」目录的脚本不参与自愈。
- **一键安装或升级失败**：安装窗口会显示失败步骤和原因。确认解压完整（同目录应有 `bridge\install.ps1`）、网络可用于安装依赖，再重跑；升级前的旧运行时在同级 `.bak-<时间戳>`。不要手工删除 `.bak-*`。
- **浮窗的「打开静音设置」是灰色或打开错误页面**：确认 Windows 安装包与 HA 集成都升级到 0.7.1，在 HA 重新加载该配置条目并检查安装目录的 `quiet-pair.json`（`source` 应为 `home_assistant`，URL 的 HA 主机地址必须是 Windows 浏览器可达的地址）；必要时用上面的手工后备配置。
- 日志：HA 里看 `ha core logs | grep windows_quiet`；Windows 桥目录的 `quiet-watchdog.log`、`quiet-activity-guard.log`、`quiet-return-popup.log` 分别记录看门狗、空闲观测/回到电脑时的提醒触发和浮窗动作。

## 8. 安全说明

`/quiet/*` 是**无鉴权**的局域网 HTTP 接口，仅靠来源地址白名单防护。请只在可信内网使用，不要把 8765 端口映射到公网；`-Allow` 只填需要控制它的主机。

## 9. 许可

MIT，见 [LICENSE](LICENSE)。
