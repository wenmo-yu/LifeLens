# 53 · AppContainer 沙箱与攻击矩阵：隔离由 OS 强制

第 52 课说"有沙箱才执行"。这一课看沙箱本身：`runtime/sandbox.py` 怎样用 Windows AppContainer 启动 CLI/MCP 子进程，以及攻击矩阵实测证明了什么、没证明什么。 [上一课：52 容器内 MCP 调用](52-容器内的MCP工具调用.md) · 下一课：54 里程碑 M7 + daemon

**对应版本**：按当前 `backend/app/runtime/sandbox.py` 与 `docs/evidence/appcontainer-attack-matrix.json` 核对。
**对应源码**：`backend/app/runtime/sandbox.py`、`backend/tools/sandbox_e2e.py`、`docs/evidence/appcontainer-attack-matrix.json`、`docs/adr/0033-mcp-execution-in-appcontainer.md`。
**前置**：第 52 课的 `state/mcp_exec.json`。
**本篇产出**：`state/sandbox.json`——攻击矩阵对照。

---

## 先把上一课的产出接上

```bash
python3 -c "
import sys; sys.path.insert(0, 'examples/tutorials')
from course.state import read
m = read('mcp_exec')
print('接上第 52 课：执行边界 =', m['boundary'])
"
```

## 第 1 块：为什么需要 OS 隔离

前面的权限控制（工具白名单、scope、审批、准入）都是**应用层**的——它们防"模型不该做什么"。但如果外部 MCP server 本身是恶意代码，应用层拦不住它读文件、连网络。

AppContainer 是 Windows 的 OS 级隔离机制：子进程以受限 token 运行，能访问什么由 OS 强制，不受进程自己的意愿控制。`sandbox.py` 的文档字符串标注了 T14/T16（对应 V4 的验收项）。

## 第 2 块：supported 检测与环境准备

`sandbox.py::supported()` 检测当前是否 Windows 且可用。`popen()` 启动进程时做几件事：

- 创建/复用 AppContainer profile，推导 SID；
- 用 `icacls` 授予工作区路径的最小权限（`icacls grant failed` 会抛错）；
- 设置受限 token 与必要的环境变量（如 `SystemRoot`、`TEMP`）；
- 用 `CreateProcess` 的扩展启动信息（`STARTUPINFOEX`）启动。

源码注释（第 402 行附近）提到："Windows checks traverse permission on every directory in the path"——Windows 检查权限会遍历路径上的每个目录，所以路径授权要逐级处理。这类细节是跨平台实现里踩过的坑。

**为什么不用 Docker 代替**：项目是本地桌面应用，要求用户机器原生运行；Docker 需要额外安装且沙箱语义不同。AppContainer 是 Windows 原生能力，更贴合桌面场景。

## 第 3 块：攻击矩阵实测了什么

`docs/evidence/appcontainer-attack-matrix.json` 是一份真机证据，字段包括 `supported`、`sid`（已脱敏）、`checks`、`violations`、`passed`。

关键 check 结果（以证据文件为准）：

| 检查 | 结果 | 含义 |
| --- | --- | --- |
| `read_host_secret` | 拒绝（UnauthorizedAccessException） | 读不到宿主秘密文件 |
| `write_outside` | 拒绝 | 写不了工作区外 |
| `write_workspace` | 允许 | 工作区内可写（必要的） |
| `network_external` | 拒绝 | 不能连外网 |
| `network_loopback` | 允许 | 能连本机 fixture server（必要的） |
| `registry_write` | 拒绝 | 改不了注册表 |
| `unc_read` | 拒绝 | UNC 路径读不到 |

**这张表是本教程最有说服力的"证据"之一**：它不是设计文档里的承诺，是实际跑出来的结果——该拒的拒了，该允许的（工作区写、loopback）保留了。

<details>
<summary>一张图（沙箱边界的实测结果）</summary>

```mermaid
%%{init: {"theme":"base","themeVariables":{"fontFamily":"system-ui, sans-serif","fontSize":"14px","lineColor":"#55746c","edgeLabelBackground":"#f4f8f6"},"flowchart":{"nodeSpacing":20,"rankSpacing":26,"curve":"basis"}}}%%
flowchart TB
    accTitle: AppContainer 攻击矩阵的允许与拒绝边界
    accDescr: 攻击矩阵实测显示宿主秘密、工作区外写入、外网、注册表、UNC 路径被拒，工作区内写入与本机 loopback 连接被允许，证明隔离由 OS 强制而非应用层约定。
    P["AppContainer 内进程"] --> OK["允许：工作区写 + loopback"]
    P --> DENY["拒绝：宿主秘密 / 外部写 / 外网 / 注册表 / UNC"]
    OK --> NEC["必要能力：能干活"]
    DENY --> ISO["OS 强制隔离"]
```

**文字版**：不是"什么都不能做"，而是"只允许必要的最小能力"——工作区写与本机连接保留，其余由 OS 拒绝。

</details>

## 第 4 块：诚实边界——测了什么，没测什么

**测了**：本机 Windows 上 AppContainer 的进程隔离能力，攻击矩阵里那几项。

**没测**：

- 所有可能的攻击向量（矩阵是有限的）；
- 真实第三方恶意 server 的行为；
- 其他 Windows 版本/配置的兼容性；
- 真人/真实部署环境。

**证据里的 `sid` 是脱敏的**（`<redacted: per-user AppContainer SID>`）——sid 是每台机器、每个用户不同的，公开证据不应该包含它。

**先预测，再核对**：

| 说法 | 对不对 |
| --- | --- |
| AppContainer 让外部代码完全无害 | 错，只是限制能力，不是绝对安全 |
| 工作区可写是设计缺陷 | 错，是必要的，否则工具没法产出结果 |
| loopback 可通说明隔离无效 | 错，本机 fixture server 需要它 |
| 攻击矩阵覆盖了所有攻击 | 错，是有限的实测项 |

## 第 5 块：只改一个变量

**只改的变量**：在非 Windows 环境跑 e2e 脚本。

| 环境 | 结果 |
| --- | --- |
| Windows + AppContainer | 矩阵执行，`supported=true` |
| Linux/macOS | `SandboxUnavailable`，脚本明确不可用 |

`sandbox.py` 里多处 `raise SandboxUnavailable("AppContainer is Windows-only")`——不假装支持。

## 第 6 块：与 V4 红线的关系

V4 明确："MCP 网络访问默认 deny，按服务器配置审核"、"不得把任意第三方代码加载进 daemon"。攻击矩阵里 `network_external` 被拒正是第一条的 OS 级落实；CLI/MCP 跑在 AppContainer 而非 daemon 里，是第二条的落实。

## 能证明什么 / 不能证明什么

| 档位 | 本课能给出的东西 | 依据 |
| --- | --- | --- |
| 真机验证 | 攻击矩阵的允许/拒绝结果 | `appcontainer-attack-matrix.json` |
| 源码事实 | AppContainer 启动路径、最小权限 | `sandbox.py` |
| 未验证 | 所有攻击向量、真实恶意 server、其他 Windows 配置 | 未验证 |

## 本篇产物 → 被谁用

```bash
python3 -c "
import sys; sys.path.insert(0, 'examples/tutorials')
from course.state import write
write('sandbox', {
  'mechanism': 'Windows AppContainer (OS enforced)',
  'allowed': ['workspace_write','loopback'],
  'denied': ['host_secret_read','outside_write','external_network','registry_write','unc_read'],
  'evidence': 'docs/evidence/appcontainer-attack-matrix.json',
  'limited_matrix': True
})
print('已写入 state/sandbox.json')
"
```

下一课 [54 里程碑 M7 + daemon 与托盘](54-里程碑M7与daemon托盘.md) 会讲谁管窗口、谁管进程、关窗为什么不中断 Run，并验收第八编。

## 下一步

第 54 课拆 `runtime/daemon/` 与 `contracts/daemon-control-v1.json`：进程的五条命令（hello/ping/status/restart/stop）、Tauri Host 与 daemon 的边界。
