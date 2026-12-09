# Windows Quiet Mode for Home Assistant

把 Windows 主机的「静音模式」接进 Home Assistant：一键限制 CPU 最高频率、关闭性能提升、把风扇曲线交给被动散热，并可选择把系统音量静音。

- 自定义集成（config flow，无 YAML）——原生 UI 即可添加
- 自带 Lovelace 卡片（`windows-quiet-card`），无需 HACS 前端资源
- 秒级响应：Windows 侧本地桥直接调 `powercfg`
- 本集成只做「电源方案调优」，不杀进程、不改服务

> 命名：集成域名 `windows_quiet`，实体形如 `switch.windows_quiet_192_168_3_3_quiet_mode`。

---

## 1. 它是怎么工作的

```
Home Assistant (容器/主机)
        │  HTTP  GET /quiet/{on|off|status}
        ▼
Windows 主机  8765  lan-proxy.py   ← / LAN 白名单网关（0.0.0.0:8765）
        │  HTTP 127.0.0.1:8766
        ▼
              ha-bridge.ps1        ← powercfg / 音量，逻辑全部在这一层
```

- `lan-proxy.py`：因为 Windows 防火墙通常拦截入站到 `powershell.exe`，但放行 `python.exe`，所以让 Python 做对外网关。默认只允许回环与白名单 IP。
- `ha-bridge.ps1`：只监听 `127.0.0.1:8766`，执行 `powercfg` 并返回纯文本状态。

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
| `switch.windows_quiet_<host>_quiet_mode` | 静音模式开关；属性 `status_text` 为桥返回的原始状态（ON/OFF） |

卡片：

```yaml
type: custom:windows-quiet-card
entity: switch.windows_quiet_192_168_3_3_quiet_mode
```

卡片由集成自动注册（`/windows_quiet/quiet-card.js`），不需要手动添加资源。

## 5. 选项

设置 → 设备与服务 → Windows Quiet Mode → 配置 → 调整轮询间隔（5–3600 秒，默认 30）。

## 6. 开启静音到底改了什么

| 电源项 | GUID | 静音时 | 恢复时 |
|---|---|---|---|
| 处理器最大状态 (AC) | `bc5038f7-23e0-4960-96da-33abaf5935ec` | 65 % | 100 % |
| 处理器性能提升模式 | `be337238-0d82-4146-a960-4f3749d470c7` | 0（禁用） | 保持原值 |
| 系统散热方式 | `94d3a615-a899-4ac5-ae2b-e4d8f634367f` | 被动（Passive） | 保持原值 |
| 系统音量 | — | 静音（旧音量写进备份） | 还原 |

每次 `on` 之前都会把当前电源项导出为 JSON 备份，位于 `%LOCALAPPDATA%\windows-quiet-mode\`。

## 7. 排错

- **集成添加时报无法连接**：先在 HA 主机上 `curl http://<windows-ip>:8765/quiet/status`；不通就检查 `install.ps1 -Allow` 里是否含 HA 的 IP、Windows 防火墙是否放行 python。
- **实体一会 unavailable 一会正常**：桥是单线程的，执行 `on/off` 时状态查询会被代理用上一次的缓存答复（最长 5 分钟），属预期。
- **重启后桥没起来**：检查「启动」目录里的 `start-quiet-bridge.vbs` 是否指向 `bridge/` 的真实路径。
- 日志：`ha core logs` 里搜 `windows_quiet`。

## 8. 安全说明

`/quiet/*` 是**无鉴权**的局域网接口，仅靠 IP 白名单防护。请只在可信内网使用，不要把 8765 端口映射到公网。

## 9. 许可

MIT，见 [LICENSE](LICENSE)。
