# Windows Quiet Mode for Home Assistant

把 Windows 主机的「静音模式」接进 Home Assistant：一键收紧 CPU 的 AC 最高频率（性能核与能效核各 1800 MHz）、优先调度高效核心、关闭性能提升、采用被动散热并把系统音量静音。

- 自定义集成（config flow，无 YAML）——原生 UI 即可添加
- 自带 Lovelace 卡片（`windows-quiet-card`），无需 HACS 前端资源；卡片同时显示当前 CPU 使用率、内存、音量和风扇转速
- 只读系统指标：`/quiet/metrics` 由桥直接采样，每轮轮询（默认 30 秒）刷新传感器
- 秒级响应：Windows 侧本地桥直接调 `powercfg`
- 本集成只做「电源方案调优」，不杀进程、不改服务

> 命名：集成域名 `windows_quiet`，实体形如 `switch.windows_quiet_192_168_3_3_quiet_mode`。

---

## 1. 它是怎么工作的

```
Home Assistant (容器/主机)
        │  HTTP  GET /quiet/{on|off|status|metrics}
        ▼
Windows 主机  8765  lan-proxy.py   ← / LAN 白名单网关（0.0.0.0:8765）
        │  HTTP 127.0.0.1:8766
        ▼
              ha-bridge.ps1        ← powercfg / 音量，逻辑全部在这一层
```

- `lan-proxy.py`：因为 Windows 防火墙通常拦截入站到 `powershell.exe`，但放行 `python.exe`，所以让 Python 做对外网关。默认只允许回环与白名单 IP。
- `ha-bridge.ps1`：只监听 `127.0.0.1:8766`，执行 `powercfg`、返回纯文本状态，并通过同目录的 `metrics.ps1` 输出 JSON 指标。

## 2. Windows 侧准备（一次性）

1. 安装 Python 3（3.9+，勾选 “Add python.exe to PATH”）。
2. 把本仓库 `bridge/` 目录复制到一个**固定路径**，例如 `C:\quiet-bridge`。
3. 用管理员 PowerShell 运行：
   ```powershell
   powershell -ExecutionPolicy Bypass -File C:\quiet-bridge\install.ps1 -Allow 192.168.1.10
   ```
   `-Allow` 填 Home Assistant 的 IP（可多个，空格分隔）。
4. 验证：
   ```powershell
   curl http://127.0.0.1:8765/quiet/status   # 期望输出 ON 或 OFF
   ```
5. 脚本会在「启动」目录生成 `start-quiet-bridge.vbs`，登录后自动拉起桥。

> 手动控制（不需要 HA 时）：
> `powershell -File C:\quiet-bridge\ha-bridge-control.ps1 start|stop|status`
> 或直接 `curl http://127.0.0.1:8765/quiet/on`。

## 3. Home Assistant 侧安装

### HACS
1. HACS → 集成 → 右上角 ⋮ → 自定义仓库 → 添加 `https://github.com/34236/ha-windows-quiet`，类型选 **Integration**。
2. 搜索 “Windows Quiet Mode” 安装，重启 Home Assistant。

### 手动
把 `custom_components/windows_quiet` 复制到 HA 配置目录的 `custom_components/` 下，重启。

### 添加条目
设置 → 设备与服务 → 添加集成 → **Windows Quiet Mode** → 填 Windows 主机 IP 与端口（默认 8765）。添加时会立即探测 `/quiet/status`，连不上会拒绝创建。

## 4. 实体与卡片

| 实体 | 说明 |
|---|---|
| `switch.windows_quiet_<host>_quiet_mode` | 静音模式开关；属性 `status_text` 为桥返回的原始状态（ON/OFF），另带最新指标 `cpu_percent`、`cpu_cap_percent`、`memory_percent`、`memory_used_mb`、`memory_total_mb`、`volume_percent`、`audio_muted`、`fan_rpm`、`fan_available` |
| `sensor.windows_quiet_<host>_cpu_usage` | CPU 使用率（%，0.5 秒采样）；`cpu_cap_percent` 仍表示处理器最大状态百分比（静音时 65），不是实测频率 |
| `sensor.windows_quiet_<host>_memory_usage` | 内存使用率（%），属性含已用/总内存（MB） |
| `sensor.windows_quiet_<host>_volume` | 当前系统音量（%），属性 `muted` 表示是否静音 |
| `sensor.windows_quiet_<host>_fan_speed` | 风扇转速（RPM）；系统不暴露读数时为「不可用」 |

卡片：

```yaml
type: custom:windows-quiet-card
entity: switch.windows_quiet_192_168_3_3_quiet_mode
```

卡片由集成自动注册（`/windows_quiet/quiet-card.js`），不需要手动添加资源。点击卡片仍可切换静音模式；下方四块实时显示 CPU 使用率（附「CPU 上限」）、内存（含已用/总量）、音量（静音时标注「已静音」并换成静音喇叭图标）、风扇转速（无读数显示「暂无读数」）。指标读取失败或旧版桥没有 `/quiet/metrics` 时，开关照常工作，卡片显示占位符。

### 指标从哪来、能到什么程度（0.3.0）

桥的 `GET /quiet/metrics` 返回示例：

```json
{"ok":true,"timestamp":"2026-12-15T00:07:50+08:00","cpu_percent":7.7,"cpu_cap_percent":65,"memory_percent":56.6,"memory_total_mb":32536,"memory_used_mb":18422,"volume_percent":63,"audio_muted":true,"fan_rpm":null,"fan_available":false}
```

| 指标 | 数据来源 | 说明 |
|---|---|---|
| CPU 使用率 | `kernel32!GetSystemTimes` 两次采样间隔 0.5 秒 | 普通用户权限即可读取；采样期间桥的其它请求会排队约 0.5 秒 |
| CPU 上限 | 当前电源方案 AC 的 `PROCTHROTTLEMAX` | 静音开启时 65%，关闭时通常 100% |
| 内存使用率 | `kernel32!GlobalMemoryStatusEx` | 附总内存/已用内存（MB） |
| 音量 / 静音 | Core Audio `IAudioEndpointVolume`（复用 `audio-control.ps1`） | 标量音量 ×100；静音时保留原音量数值，同时 `audio_muted` 为 true |
| 风扇转速 | WMI `Win32_Fan.DesiredSpeed` | **多数主板对普通用户不暴露 RPM**：本项目所在的 Z790M AORUS ELITE 上三个 `Win32_Fan` 实例的 `DesiredSpeed` 为空、无 RPM 字段，`Win32_TemperatureProbe` 也为空，`MSAcpi_ThermalZoneTemperature` 拒绝访问。因此传感器显示「不可用」，需要管理员权限的硬件监控（如 LibreHardwareMonitor / GCC）才能读到真实转速；桥的 JSON 里 `fan_rpm` 为 `null`、`fan_available` 为 `false`。若以后 firmware/WMI 暴露了数值，传感器会自动显示，无需改集成。 |

- 所有指标都只是**读**，不改音量、不调整风扇、不改电源方案。
- 协调器每轮先取 `/quiet/status`，再取 `/quiet/metrics`；指标请求失败只影响传感器，不影响开关状态。

## 5. 选项

设置 → 设备与服务 → Windows Quiet Mode → 配置 → 调整轮询间隔（5–3600 秒，默认 30）。

## 6. 开启静音到底改了什么

| 电源项 | GUID | 静音时 | 恢复时 |
|---|---|---|---|
| 处理器最大状态 (AC) | `bc5038f7-23e0-4960-96da-33abaf5935ec` | 65 % | 从备份还原 |
| 处理器性能提升模式 | `be337238-0d82-4146-a960-4f3749d470c7` | 0（禁用） | 从备份还原 |
| 系统散热方式 (AC) | `94d3a615-a899-4ac5-ae2b-e4d8f634367f` | 0（被动 Passive） | 从备份还原 |
| AC 最大频率 / 类别 0 | `75b0ae3f-bce0-45a7-8c89-c9611c25e100` | 1800 MHz | 从备份还原；旧备份无此项则 0（不限） |
| AC 最大频率 / 类别 1 | `75b0ae3f-bce0-45a7-8c89-c9611c25e101` | 1800 MHz | 从备份还原；旧备份无此项则 0（不限） |
| 异构调度策略 (AC) | `93b8b6dc-0698-4d1c-9ee4-0644e900c85d` | 3（高效处理器） | 从备份还原；旧备份无此项则 5（自动） |
| 系统音量 | — | 静音（旧音量单独写进音频备份） | 还原 |

两项 AC 频率上限分别对应性能核与能效核；只设处理器最大状态 65% 时，本机实测仍会跑到约 3007 MHz，因此 0.3.0 增加了设置 `PROCFREQMAX` / `PROCFREQMAX1` 与调度策略，让上限真正生效。可在桥启动时用参数 `-MaxFrequencyMhz`（0–20000，默认 1800，0 表示不限）和 `-SchedulerPolicy`（0–5，默认 3）调整深静音档。

桥在 `on` 时若检测到当前最大状态已是 65%，视为「已经静音」，不会覆盖之前真正的静音前备份。完整流程生效（最大状态、被动散热、调度策略与两项频率上限全部匹配）时 `/quiet/status` 才返回 `ON`。`off` 会从最新的有效备份 `power-backup-YYYYMMDD-HHMMSS.json` 还原这些 AC/DC 电源项、切回备份里的方案，并恢复音量；手工实验生成的 `power-backup-manual-*.json` 会被忽略。备份位于 `%LOCALAPPDATA%\windows-quiet-mode\`。

**实测参考（本机 i7-13700K，2026-12-15）**：Windows Energy Meter 的 RAPL 封装功率 5 次均值，原始约 23.5 W、约 3007 MHz；深静音档约 12.9 W、约 1822 MHz，封装功率约降 45%。这是 CPU 侧的功率/频率代理指标，不是声压测量。真正的风扇最低转速由 BIOS/EC 决定，本集成不会改写 BIOS/风扇曲线，也不能保证完全无声。

## 7. 排错

- **集成添加时报无法连接**：先在 HA 主机上 `curl http://<windows-ip>:8765/quiet/status`；不通就检查 `install.ps1 -Allow` 里是否含 HA 的 IP、Windows 防火墙是否放行 python。
- **实体一会 unavailable 一会正常**：桥是单线程的，执行 `on/off` 时状态查询会被代理用上一次的缓存答复（最长 5 分钟），属预期。
- **重启后桥没起来**：检查「启动」目录里的 `start-quiet-bridge.vbs` 是否指向 `bridge/` 的真实路径。
- 日志：`ha core logs` 里搜 `windows_quiet`。

## 8. 安全说明

`/quiet/*` 是**无鉴权**的局域网接口，仅靠 IP 白名单防护。请只在可信内网使用，不要把 8765 端口映射到公网。

## 9. 许可

MIT，见 [LICENSE](LICENSE)。
