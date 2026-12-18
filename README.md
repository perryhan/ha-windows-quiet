# Windows Quiet Mode for Home Assistant

把 Windows 主机的「静音档」接进 Home Assistant。夜间需要安静时可一键开启：收紧 CPU 性能与能耗，并把系统音量静音；你回到电脑前时只在右下角弹一次非阻断浮窗，静音继续生效，直到你关闭或定时关闭。

- 自定义集成（config flow，无 YAML），原生 UI 即可添加
- 自带 Lovelace 卡片（`windows-quiet-card`），无需 HACS 前端资源；显示静音状态以及 CPU 使用率、内存、音量、风扇转速
- 回座提醒：用系统空闲时间判断你是否离开又回来；回来时在屏幕右下角弹一次普通浮窗，**不会自动解除静音或恢复音量**。离开判定时间和提醒开关可在 HA 调整
- 软件降噪只调 Windows 电源策略和系统音量，不杀进程、不改 BIOS / 风扇曲线

> 命名：集成域名 `windows_quiet`，实体形如 `switch.windows_quiet_<host>_quiet_mode`；`<host>` 是添加集成时填写的主机标识。

---

## 1. 它是怎么工作的

```
Home Assistant
      │ HTTP /quiet/{status|on|off|restore|metrics|guard}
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
- `quiet-activity-guard.ps1` + `quiet-return-popup.ps1`：独立进程只读取 Windows 用户输入空闲时间并写心跳；静音生效且提醒开启时，检测到回座就在屏幕右下角弹一次普通浮窗。它不向桥发送开关命令，也不修改电源或音量。
- `quiet-watchdog.ps1`：由 Windows 计划任务 `WindowsQuietWatchdog` 每分钟运行，负责让代理、桥和空闲观测进程保持存活；它只巡检，不会自动开启或解除静音。

## 2. Windows 侧准备（一次性）

1. 安装 Python 3（3.9+）。安装器优先寻找 python.org 的 `pythonw` / `python`，再查 PATH；也支持在桥目录放 `quiet-python.path` 指向解释器。
2. 把本仓库 `bridge/` 目录复制到一个固定路径，例如 `C:\quiet-bridge`。脚本会按自身目录定位，不要只复制一部分。
3. 用**管理员** PowerShell 运行（`-Allow` 填 Home Assistant 的 IP，可多个空格分隔）：
   ```powershell
   powershell -ExecutionPolicy Bypass -File C:\quiet-bridge\install.ps1 -Allow <HA-IP>
   ```
   安装器校验文件（包括回座浮窗脚本）、写入白名单与监听端口、保存运行时配置，注册每分钟一次的 `WindowsQuietWatchdog` 任务，并立即启动看门狗。
4. 可选：启用回座浮窗的「打开静音设置」按钮。在桥目录新建 `quiet-popup.json`（UTF-8），填入 Home Assistant 的主开关实体设置页深链：
   ```json
   {"settings_url":"http://<HA-IP>/config/entities?more-info-entity-id=<主开关实体ID>&more-info-view=settings"}
   ```
   主开关实体 ID 形如 `switch.windows_quiet_<host>_quiet_mode`，以你的 HA 实体页面实际显示为准。未配置时浮窗仍会正常显示，只禁用「打开静音设置」按钮；其余两个按钮不受影响。
5. 验证（在 Windows 主机本机运行）：
   ```powershell
   curl http://127.0.0.1:8765/quiet/status
   ```
   返回 `OFF` 表示静音档未开启，`ON` 表示深静音档已请求并实际应用。可再查看 `/quiet/metrics` 的 `quiet_applied`、`cpu_cap_percent`、`audio_muted` 核实。
6. 计划任务由安装器创建；不需要再手工编辑「启动」目录。可用 `schtasks /Query /TN WindowsQuietWatchdog` 检查。

> 手动控制（不需要 HA 时）：在 Windows 主机本地访问 `http://127.0.0.1:8765/quiet/on`、`/quiet/off`、`/quiet/status`。也可运行 `ha-bridge-control.ps1 start|stop|status` 管理桥进程。

## 3. Home Assistant 侧安装

### HACS
1. HACS → 集成 → 右上角菜单 → 自定义仓库，填入本项目的 GitHub 地址，类型选 **Integration**。
2. 搜索 “Windows Quiet Mode” 安装，重启 Home Assistant。

### 手动
把 `custom_components/windows_quiet` 复制到 HA 配置目录的 `custom_components/` 下，重启。需要 **0.5.0 或更高版本**并使用其配套 `bridge/`。

### 添加条目
设置 → 设备与服务 → 添加集成 → **Windows Quiet Mode** → 填 Windows 主机 IP 与端口（默认 8765）。添加时会探测 `/quiet/status`，连不上会拒绝创建。

## 4. 实体与卡片（0.5.0）

| 实体 | 说明 |
|---|---|
| `switch.windows_quiet_<host>_quiet_mode` | 静音开关。状态 `ON` 表示深静音已实际生效，`OFF` 表示已关闭。属性包括最新指标（`cpu_cap_percent`、`volume_percent`、`audio_muted` 等）以及提醒状态：`quiet_requested`、`quiet_applied`、`activity_guard_enabled`、`activity_guard_idle_seconds`、`activity_guard_alive`、`activity_guard_active`、`user_idle_seconds`、`activity_suspended`、`suspended_reason` |
| `switch.windows_quiet_<host>_activity_guard` | 回座提醒开关。开：允许自动化发回座提醒；关：不发提醒。它**不会改变已开启的静音档**。旧版桥没有该能力时实体为不可用 |
| `number.windows_quiet_<host>_idle_wait_before_quiet_applies` | 离开判定时间（秒），默认 **120**，可调范围 **15–3600**。距最后一次键盘/鼠标输入达到此秒数视为离开，之后再输入视为回座。中文界面名「离开判定时间」 |
| `sensor.windows_quiet_<host>_cpu_usage` | CPU 使用率（%，0.5 秒采样）。`cpu_cap_percent` 是 AC 最大处理器状态上限，不是实测频率 |
| `sensor.windows_quiet_<host>_memory_usage` | 内存使用率（%），属性含已用 / 总内存（MB） |
| `sensor.windows_quiet_<host>_volume` | 当前系统音量（%），属性 `muted` 表示是否静音 |
| `sensor.windows_quiet_<host>_fan_speed` | 风扇转速（RPM）；系统不暴露读数时为「不可用」 |

卡片示例（把实体替换为自己的）：

```yaml
type: custom:windows-quiet-card
entity: switch.windows_quiet_<host>_quiet_mode
```

卡片由集成自动注册（`/windows_quiet/quiet-card.js?v=4`），不需要手动添加资源。点击卡片可切换静音模式，下方四块显示 CPU 使用率（附「CPU 上限」）、内存、音量、风扇转速。

开启后立即套用深静音并一直保持。卡片不再显示暂缓或待命状态；你回座时只提醒，不自动解除静音。关闭开关才会还原电源设置与音量。

> 升级自 0.4.0 时，已有实体 ID 保持不变（上表沿用旧 ID）；新装时实际 entity_id 按英文名生成，请在设备页确认。

### 回座提醒的行为（0.5.0）

- **状态判定**：距最后一次键盘/鼠标输入达到「离开判定时间」视为离开，此时 `activity_guard_active=false`；再次输入使空闲时间低于该值即为回座，`activity_guard_active=true`。判定只看空闲时间，不采集键鼠内容。
- **开启静音**：无论当时是否活跃、是否打开提醒，都立即实际应用 CPU 上限 65%、1800 MHz 等深静音设置并静音。`quiet_requested=true`、`quiet_applied=true`、`activity_suspended=false`。
- **回座**：静音、限频和系统静音状态全部保持不变。活动守卫只在 `activity_guard_active` 从 `false` 变为 `true` 且静音生效、提醒开关打开时，在屏幕右下角弹一次普通浮窗；浮窗不依赖手机在线或 HA 自动化。
- **关闭静音开关**：立即取消静音请求，从本次备份恢复电源与音量（`OFF`）。
- **提醒开关 / 离开判定时间**：开关只决定是否弹提醒，不操作静音；HA 中可直接改数值实体，或调用桥的 `GET /quiet/guard?enabled=true|false&idle_seconds=N`。
- **兼容字段**：`activity_suspended` 与 `suspended_reason` 仍保留在接口中，0.5.0 下分别为 `false` 和空字符串；旧接口 `/quiet/_suspend` 为空操作。

#### 提醒如何送达

回座时由 Windows 本机在弹出的右下角浮窗显示「回到电脑前了」，说明静音模式仍在生效、不会自动解除。浮窗沿用简洁卡片样式，是普通 WinForms 窗口，**不是 Windows 系统通知，也不是模态对话框**：显示时不抢焦点、不出现在任务栏或 Alt+Tab，不锁定主界面，可以继续操作其它窗口；只有点击它自身的小卡片时才接收鼠标操作，需用户点击按钮或关闭才消失。三个按钮：稍后处理只关浮窗；关闭静音调用本机桥 `/quiet/off`；打开静音设置用默认浏览器打开 `quiet-popup.json` 中配置的 Home Assistant 静音模式实体设置页（需先按 Windows 侧准备第 4 步配置，否则该按钮禁用）。无需创建 HA 自动化，也不依赖手机推送是否在线；`quiet-activity-guard.log` 的 `return-popup-launched` 与 `quiet-return-popup.log` 的 `popup-shown` 是已显示的证据。

提醒只在「离开 → 回座」的上升沿弹一次；静音开着但一直没有离开再回来时不会打扰。若还想同步推送到手机，可自行在 HA 中用 `activity_guard_active` 由 `false` 变 `true` 做自动化，并确认手机 Companion App 已连接推送。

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

## 5. 选项

设置 → 设备与服务 → Windows Quiet Mode → 配置 → 调整轮询间隔（5–3600 秒，默认 30）。回座提醒开关和离开判定时间则是设备下的独立实体，可以直接在仪表盘或自动化里调用。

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

开启时写入 `power-backup-YYYYMMDD-HHMMSS.json` 与 `audio-backup-*.json`，再修改电源与静音；`off` 会恢复本次有效备份与音量。后续回座提醒不会重新写备份或覆盖「原始值」；手工实验的 `power-backup-manual-*.json` 会被忽略。备份位于 `%LOCALAPPDATA%\windows-quiet-mode\`。

**实测参考（本机 i7-13700K，2026-12-15）**：Windows Energy Meter 的 RAPL CPU 封装功率 5 次均值，原始约 23.5 W / 3007 MHz；深静音档约 12.9 W / 1822 MHz，封装功率约降 45%。这是 CPU 侧功率/频率代理指标，不是声压测量。真正的风扇最低转速由 BIOS / EC 决定，本集成不会改风扇曲线，也不能保证完全无声。

## 7. 排错

- **集成添加时报无法连接**：先在 HA 主机上 `curl http://<windows-ip>:8765/quiet/status`；检查 `install.ps1 -Allow` 是否含 HA 的 IP，以及 Windows 防火墙是否放行 python。
- **回座没有收到提醒**：确认主开关为 `on` 且属性 `quiet_applied=true`、提醒开关为 `on`；离开需满「离开判定时间」再回来，触发 `activity_guard_active` 由 `false` 到 `true`。检查 `quiet-activity-guard.log` 是否有 `return-popup-launched`，以及同目录 `quiet-return-popup.log` 是否有 `popup-shown`；浮窗不依赖 Windows 通知设置。提醒不会解除静音。
- **开关显示 OFF/ON 与物理状态**：0.5.0 的 `ON` 就表示深静音已实际生效；可用 `/quiet/metrics` 的 `quiet_applied` 与 `cpu_cap_percent` / `audio_muted` 复核。
- **实体偶尔 unavailable 或刷新有延迟**：桥是单线程的，执行 `on/off` 时并发状态查询可能由代理短时返回上一次缓存；默认 30 秒轮询，命令后会立即请求刷新。若长时间不可用，检查看门狗状态与端口监听。
- **重启后桥没起来**：检查计划任务 `WindowsQuietWatchdog` 和桥目录里的 `quiet-watchdog-state.json`（`bridgeHealthy`、`proxyHealthy`、`guardHealthy`）。安装路径应固定；旧版手工放在「启动」目录的脚本不参与 0.5.0 的自愈。
- 日志：HA 里看 `ha core logs | grep windows_quiet`；Windows 桥目录的 `quiet-watchdog.log`、`quiet-activity-guard.log`、`quiet-return-popup.log` 分别记录看门狗、空闲观测/回座触发和浮窗动作。

## 8. 安全说明

`/quiet/*` 是**无鉴权**的局域网 HTTP 接口，仅靠来源地址白名单防护。请只在可信内网使用，不要把 8765 端口映射到公网；`-Allow` 只填需要控制它的主机。

## 9. 许可

MIT，见 [LICENSE](LICENSE)。
