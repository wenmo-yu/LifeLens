# 51 · AppContainer 沙箱与攻击矩阵：隔离由 OS 强制

林澈问：既然写工具要审批、MCP 要准入，为什么还要沙箱？答案在"权限承诺靠什么兑现"。应用层审批说"这个工具只能改 Artifact"，靠的是代码自觉；沙箱说"这个进程读不到宿主秘密"，靠的是操作系统强制——即使进程被攻破，OS 也会拒绝越界。

这一课讲隔离层：AppContainer 的能力边界、T14/T16 攻击矩阵实测、暂存运行时为什么不能直接用 venv，以及"网络默认 deny"的确切含义。阅读约 24 分钟，动手约 22 分钟。需要 Windows，且要管理员权限做一次 loopback 豁免。 [上一课：容器内的 MCP 工具调用](50-容器内的MCP工具调用.md) · [下一课：桌面宿主 daemon 与托盘](52-桌面宿主daemon与托盘.md)

**对应版本**：按 ADR 0029/0031 与 `docs/evidence/appcontainer-attack-matrix.json` 核对。

**对应源码**：`backend/app/runtime/sandbox.py`、`backend/tools/sandbox_stage.py`、`backend/tools/sandbox_e2e.py`。

---

## 先把沙箱放在整条链里看

三层边界各管一段，别混：

| 层 | 管什么 | 强制者 |
| --- | --- | --- |
| 审批账本（第 43 课） | 用户是否同意写、写几次 | 应用代码 + 数据库约束 |
| MCP 准入（第 49 课） | 外部工具能不能进执行 | 服务端策略判定 |
| AppContainer（本课） | 进程能读哪些文件、能不能上网 | 操作系统 |

前两层是"业务逻辑正确"，第三层是"即使业务代码有漏洞，伤害也被限制"。V4 要求隔离运行、网络默认 deny，落点就在这一层。

<details>
<summary>一张图（文字版在下面）</summary>

```mermaid
%%{init: {"theme":"base","themeVariables":{"fontFamily":"system-ui, sans-serif","fontSize":"14px","lineColor":"#55746c","edgeLabelBackground":"#f4f8f6"},"flowchart":{"nodeSpacing":20,"rankSpacing":26,"curve":"basis"}}}%%
flowchart TB
    accTitle: AppContainer 能力边界
    accDescr: 宿主经暂存运行时在 AppContainer 内启动进程；工作区与 loopback 放行，宿主秘密、外部路径、外网与注册表/UNC 由 OS 拒绝。
    H["宿主进程<br/>普通权限"] --> S["暂存运行时<br/>解释器 + site-packages"]
    S --> A["AppContainer 内进程<br/>SID 能力边界"]
    A --> G1["工作区写入：允许"]
    A --> G2["loopback：允许（需豁免）"]
    A --> D1["宿主秘密读取：拒绝"]
    A --> D2["外部路径写入：拒绝"]
    A --> D3["外网访问：拒绝"]
    A --> D4["注册表/UNC：拒绝"]
```

"拒绝"不是代码里 `if` 判断，而是 OS 返回 `UnauthorizedAccessException`——这是沙箱与三层里其他两层的本质区别。

</details>

## 第 1 块：怎样在 AppContainer 里起进程

`sandbox.py` 用 ctypes 调 Windows API。`popen()` 的核心流程：

1. 拿 AppContainer profile 的 SID；
2. `InitializeProcThreadAttributeList` + `UpdateProcThreadAttribute` 把安全能力写进启动属性；
3. 用 `STARTUPINFOEXW` + `CreateProcessW` 启动受限进程；
4. `CreatePipe` 把 stdin/stdout 接回来，父端包成 `StreamReader`/`StreamWriter` 形状。

几个真实踩过的坑写在代码注释里：

- 不使用 `CreateAppContainerToken`（本机 userenv.dll 没这个导出），走属性方式；
- `lpEnvironment` 是 UTF-16 块时要设 `CREATE_UNICODE_ENVIRONMENT`，否则 CreateProcessW 失败；
- `APPDATA`/`LOCALAPPDATA` 不能省，否则容器内 Python 因环境变量缺失报 `ERROR_ENVVAR_NOT_FOUND (203)`；
- 管道句柄必须传子端，写反会让子进程以 `0xC0000142` 退出。

任何一步失败都抛 `SandboxUnavailable`，**不静默回退**到普通子进程。配置 `AGENT_SANDBOX=appcontainer` + `AGENT_SANDBOX_RUNTIME` 是启用条件，缺一个就报错。

支撑这些步骤的真实结构与常量如下：

```python
# backend/app/runtime/sandbox.py
class _SECURITY_CAPABILITIES(ctypes.Structure):
    _fields_ = [
        ("AppContainerSid", ctypes.c_void_p),
        ("Capabilities", ctypes.POINTER(_SID_AND_ATTRIBUTES)),
        ("CapabilityCount", ctypes.c_ulong),
        ("Reserved", ctypes.c_ulong),
    ]

capabilities = _SECURITY_CAPABILITIES(sid_ptr, None, 0, 0)   # 零 capability
```

`Capabilities` 为空、`CapabilityCount=0` 就是"不给任何额外能力"的硬表达；外网、注册表、宿主文件的拒绝由这个结构与 OS 共同决定，不是代码里的 `if`。启动时的关键开关：

| 常量 | 值 | 作用 |
| --- | --- | --- |
| `PROC_THREAD_ATTRIBUTE_SECURITY_CAPABILITIES` | `0x00020009` | 把 SID 与空能力集写进启动属性 |
| `EXTENDED_STARTUPINFO_PRESENT` | `0x00080000` | 让 `STARTUPINFOEXW` 生效 |
| `STARTF_USESTDHANDLES` | `0x00000100` | 三个标准句柄来自显式传入的子端 |
| `CREATE_UNICODE_ENVIRONMENT` | `0x00000400` | UTF-16 环境块必需，否则 `ERROR_INVALID_PARAMETER (87)` |
| `CREATE_NO_WINDOW` | `0x08000000` | 不起控制台窗口 |

`supported()` 的实现只有一行 `return sys.platform == "win32"`：非 Windows 上不是"降级为普通子进程"，而是直接抛 `SandboxUnavailable` 或跳过实验。

## 第 2 块：暂存运行时为什么不用 venv

venv 的 `python.exe` 是一个 shim，它还要加载 base 解释器。base 解释器在用户目录的 junction 后面，AppContainer 穿不过那层目录。所以方案是**暂存运行时**：

```bash
# backend/tools/sandbox_stage.py --confirm
# 把解释器本体 + site-packages 复制到 %LOCALAPPDATA% 下的暂存目录，并一次性授权
```

不是复制整个 venv，也不是给开发目录（如 `D:\work`）加 ACE——后者会触发 NTFS 继承传播，`icacls` 在大树上卡几分钟。暂存目录是最小、可控的授权范围。`sandbox_stage.py` 的布局注释写死了三块：

| 暂存目录 | 来源 | 容器内用途 |
| --- | --- | --- |
| `python/` | `sys.base_prefix` 的解释器本体（python.exe + DLL + Lib） | 真正执行的解释器，不经过 venv shim |
| `site-packages/` | 开发 venv 的 `Lib/site-packages` | 第三方依赖 |
| `backend/` | 仓库的 `app/` 与 `pyproject.toml` | 应用代码 |

传给子进程的不是整套宿主环境，而是白名单加两个变量：

```python
# backend/app/runtime/sandbox.py::_environment_block + sandbox_stage.py::_env
base = {key: os.environ[key] for key in ENV_WHITELIST if os.environ.get(key)}
base["PYTHONIOENCODING"] = "utf-8"
base["PYTHONUTF8"] = "1"
# 暂存脚本另加：
{"PYTHONPATH": os.pathsep.join([staged["backend"], staged["site_packages"]]),
 "PYTHONUNBUFFERED": "1"}
```

`USERPROFILE`/`APPDATA`/`LOCALAPPDATA` 在白名单里不是疏忽：少了它们，AppContainer 内 `CreateProcessW` 会报 `ERROR_ENVVAR_NOT_FOUND (203)`；而 API key 这类变量根本不在白名单里，所以不会进容器。`--verify-only` 可以先验证 `import app.runtime.agent.cli` 返回 `staged-ok`；但它要求同时给 `--confirm`（源码 `if not args.confirm: refuse`），否则退出码 2。

## 第 3 块：攻击矩阵实测

`docs/evidence/appcontainer-attack-matrix.json` 是一次真实运行的结果（SID 已脱敏）。检查项与结论：

| 检查 | 结果 | 含义 |
| --- | --- | --- |
| `read_host_secret` | 拒绝（`UnauthorizedAccessException`） | 读不到宿主秘密文件 |
| `write_outside` | 拒绝 | 写不了工作区外的路径 |
| `write_workspace` | 允许 | 工作区内可写 |
| `network_external` | 拒绝 | 外网默认 deny |
| `network_loopback` | 允许（需管理员豁免） | 本机 API 可达 |
| `registry_write` | 拒绝 | 注册表不可写 |
| `unc_read` | 拒绝（`ItemNotFoundException`） | 网络路径不可读 |
| `env_leak` | 通过（`AI_API_KEY checked`） | 白名单环境里没有 API key |
| `child_process` | 观察项（可创建） | AppContainer 管资源访问，不管进程数量 |

证据里两个容易被漏看的观察项也要如实记：`env_leak` 证明密钥没进容器环境，`child_process` 说明"能起子进程"并不违反沙箱——限制进程数的是 Job Object 的 `ACTIVE_PROCESS`，属于另一层。原始 JSON 的关键字段是：

```json
{
  "checks": [
    {"name": "read_host_secret", "ok": false, "detail": "UnauthorizedAccessException"},
    {"name": "network_external", "ok": false, "detail": "MethodInvocationException"},
    {"name": "network_loopback", "ok": true, "detail": "connected"},
    {"name": "env_leak", "ok": true, "detail": "AI_API_KEY checked"}
  ],
  "violations": [],
  "passed": true,
  "host": {"os": "Windows 11", "elevated": true,
           "note": "loopback exemption needs elevation"},
  "matrix_version": 1
}
```

`passed=true`、`violations=[]` 表示所有应拒绝的都被 OS 拒绝了，应放行的都放行了。这份证据是**本机实测**（SID 已脱敏），换机器要按 ADR 0005 的打包参数和 ADR 0031 的暂存流程重建；未提权时 loopback 项会如实记为失败，探针不会偷偷改成"通过"。

## 第 4 块：容器内完整 Run

沙箱不只是"能起 cmd.exe"。`backend/tools/sandbox_e2e.py` 在容器里跑真实 CLI：

- CLI 发出 `{"kind":"runtime.ready","payload":{"protocol":1,"warm":true}}`；
- 宿主 API + scheduler 提交一轮；
- Run 走到 `succeeded`，落库两条消息（user 与 assistant）；
- 事件链 `run.queued → started → acknowledged → settled → committed` 完整。

证据在 `docs/evidence/sandbox-run-e2e.json`。脚本的宿主侧环境决定了"哪些事实可信"：

```python
# backend/tools/sandbox_e2e.py::api_env
env.update({
    "DATABASE_URL": "sqlite+aiosqlite:///./sandbox-e2e.db",
    "AUTH_MODE": "disabled",
    "AI_PROVIDER": "demo",
    "AGENT_MODEL_PROVIDER": "demo",
    "AGENT_SANDBOX": "appcontainer",
    "AGENT_SANDBOX_RUNTIME": str(staged),
    "AGENT_API_BASE": f"http://127.0.0.1:{PORT}",   # PORT = 8123
})
```

这是一次性 SQLite + Demo 模型的闭环，不是生产配置；但它足以证明容器内的 CLI 通过 loopback 摸到了可信网关、并把消息落进业务库。证据 JSON 里应核对的字段：

| 字段 | 期望值 | 含义 |
| --- | --- | --- |
| `status` | `succeeded` | Run 走到终态 |
| `messages` | 两条（user / assistant） | 消息真的落库 |
| `error_code` | 空 | 没有隐藏失败 |

第一次跑失败的原因是 loopback 豁免没做——删掉 profile 后豁免丢失，需要 `sandbox_stage.py --grant-loopback` 重新授权（这一步要管理员）。另外 `sandbox_e2e.py` 与暂存脚本一样要求 `--confirm` 才会真正启动进程，否则打印 `refusing to start processes without --confirm` 并退出 2。

网络默认 deny 的确切含义就在这里：容器内**只能连被显式豁免的 loopback 地址**，外部网络一律拒绝。API key 留在网关侧，容器里的 CLI 不需要它。

## 可复跑实验

**前置条件**：Windows 11、管理员权限（只为 loopback 豁免做一次）、后端依赖齐全。下面的命令按顺序执行，全部从 `backend/` 目录发起：

```bash
cd D:/work/career/careerlens/backend
# 1. 暂存解释器/site-packages/app，并在容器内验证 import
python tools/sandbox_stage.py --confirm --verify-only
# 2. 同一 SID 的 loopback 豁免（需要管理员；换机器或删 profile 后要重做）
python tools/sandbox_stage.py --confirm --grant-loopback
# 3. 容器内跑真实 CLI，读它的第一行 JSONL 握手
python tools/sandbox_cli_check.py
# 4. 容器内完整 Run（--confirm 才启动进程）
python tools/sandbox_e2e.py --confirm
```

第 1 步预期 `{"verify": {"ok": true, ...}}` 且 stdout 含 `staged-ok`；第 3 步预期 `kind: runtime.ready`、`protocol: 1`；第 4 步预期 `status: succeeded`、`messages` 两条。`sandbox_cli_check.py` 顶部把仓库路径写死为 `D:/work/career/careerlens/backend`，换目录运行时要留意这一行。

**先预测，再核对**：

| 要观察什么 | 预期 | 依据 |
| --- | --- | --- |
| 容器内读宿主秘密 | 抛 `UnauthorizedAccessException`，不是空内容 | 攻击矩阵 `read_host_secret` |
| 容器内写工作区 | 成功 | 攻击矩阵 `write_workspace` |
| 容器内连外网 | 失败（`MethodInvocationException`） | 网络默认 deny；`network_external` |
| 容器内连 loopback | 成功（需豁免） | `network_loopback` |
| 未暂存就启用沙箱 | `SandboxUnavailable`，不回退 | fail closed；`test_scheduler_sandbox.py` |
| 删掉 profile 后跑完整 Run | API 连不上， Run 失败 | 豁免随 profile 消失 |
| 完整 Run | `succeeded`，消息落库 | `sandbox-run-e2e.json` |

**失败恢复**：

| 现象 | 判断 | 恢复 |
| --- | --- | --- |
| `Python 报 203` | 环境块缺 `APPDATA`/`LOCALAPPDATA` | 检查 `ENV_WHITELIST` 与暂存环境 |
| `ERROR_INVALID_PARAMETER (87)` | UTF-16 环境块没配 `CREATE_UNICODE_ENVIRONMENT` | 检查 `CreateProcessW` 标志 |
| `icacls` 在大树上卡住 | NTFS 继承传播 | 只授权暂存目录，不给 `D:\work` 加 ACE |
| loopback 项失败 | 没提权或 profile 重建后豁免丢失 | 管理员重跑 `--grant-loopback` |
| `sandbox_e2e.py` 拒绝启动 | 少了 `--confirm` | 补上参数 |
| 非 Windows 上跑这些命令 | `supported()` 返回 false | 换 Windows；CI 里按 skip 处理 |

## 常见坑，提前绕开

| 现象 | 原因 | 怎么判断 |
| --- | --- | --- |
| 容器连不上 API | loopback 豁免丢失 | 重新 `--grant-loopback` |
| 子进程 0xC0000142 | 管道句柄写反 | 检查 STARTF_USESTDHANDLES 三个句柄 |
| Python 报 203 | 缺 APPDATA 环境变量 | 看 `popen()` 的 env 构造 |
| 想给 D:\work 加 ACE 卡住 | NTFS 继承传播 | 改用暂存运行时 |
| 以为沙箱可选回退 | 设计上不回退（MCP 路径） | 查 `AGENT_SANDBOX` 配置与 ADR 0033 |
| `CreateProcessW` 报 87 | UTF-16 环境块缺 `CREATE_UNICODE_ENVIRONMENT` | 看启动标志 |
| `--verify-only` 被拒 | 还要同时给 `--confirm` | 写 `--confirm --verify-only` |
| 完整 Run 没启动 | `sandbox_e2e.py` 缺 `--confirm` | 补参数再看日志 |
| 以为子进程被禁止 | AppContainer 不管进程数 | 那是 Job Object 的 `ACTIVE_PROCESS` |
| `child_process` 检查通过就以为越权 | 它是观察项不是违规项 | 看 `violations=[]` 才是结论 |

## 边界：本机实测，不是通用承诺

攻击矩阵与完整 Run 都在本机验证过，证据入仓库。但换环境需要重建暂存运行时和 loopback 豁免；真实供应商账号、真实第三方 MCP server 仍未验。签名、自动更新、真实安装按用户决定不做。不要因为"本机跑通"就写成"任意环境安全"。

## 这些代码在真实项目里落在哪

- 沙箱：`backend/app/runtime/sandbox.py`（`supported()`/`popen()`）；配置 `agent_sandbox`/`agent_sandbox_runtime`。
- 工具：`backend/tools/sandbox_stage.py`、`sandbox_cli_check.py`、`sandbox_e2e.py`。
- 证据：`docs/evidence/appcontainer-attack-matrix.json`、`sandbox-run-e2e.json`。
- 设计：ADR 0029（AppContainer）、ADR 0031（容器内 CLI）、ADR 0005（打包参数）。

## 只改一个变量，再跑一次

固定输入：本机 Windows 11 + 已暂存的运行时（`%LOCALAPPDATA%/CareerLens/agent-runtime`，本机检查到 `python/python.exe` 存在）+ Demo 模型的一次性 SQLite。命令从 `backend/` 执行：

```bash
python -m pytest tests/test_sandbox.py -q
python -m pytest tests/test_scheduler_sandbox.py -q
python tools/sandbox_stage.py --confirm --verify-only
python tools/sandbox_e2e.py --confirm
```

**先预测，再核对**：

| 组别 | 只改的变量 | 先写下你的预测 | 本次实测 / 预期 | 源码依据 |
| --- | --- | --- | --- | --- |
| 沙箱全量 | 无 | | `6 passed in 0.03s` | `tests/test_sandbox.py`：非 Windows 拒绝、环境白名单、证据回放 |
| 调度接线 | 无 | | `4 passed in 0.26s` | `tests/test_scheduler_sandbox.py`：命令/cwd/环境、缺 runtime 拒绝 |
| 平台切换 | `sys.platform` 改成 `linux` | | `SandboxUnavailable`，不降级执行 | `supported()` 只认 `win32` |
| 环境裁剪 | 去掉 `APPDATA` | | 容器内 `CreateProcessW` 报 203 | `ENV_WHITELIST` 注释与 ADR 0029 |
| 网络目标 | loopback → 外网地址 | | 由 `connected` 变为失败 | `network_external` 拒绝 |
| profile 状态 | 删掉 profile 后重跑完整 Run | | API 连不上，Run 失败 | loopback 豁免按 SID，随 profile 消失 |
| 完整 Run | 无 | | `succeeded`，两条消息落库 | `docs/evidence/sandbox-run-e2e.json` |

前两组是本机实跑的 pytest 计数；后两组来自仓库证据与源码，不是本机在另一台机器上重新测过。`test_sandbox.py` 的两个证据回放用例（攻击矩阵、完整 Run）读的是已落盘 JSON，所以"测试通过"证明的是证据文件与源码规则一致，不等于换机器也能通过。

**为什么先用单测再用 e2e**：单测把平台判断、环境块、序列化做成可注入的纯逻辑，Linux 上也能跑；e2e 才验证真实 Win32 调用与网络豁免。顺序反过来会浪费大量时间在"为什么容器连不上 API"上。

## 换个输入检验一下

**新案例一**：有人把 `AGENT_SANDBOX` 设成 `off`，然后说"既然沙箱关了，MCP 工具和 scheduler CLI 现在都会回退到普通子进程"。请先判断这句话对不对，再答第二问。

**新案例二**：删掉 AppContainer profile、重建后没做 loopback 豁免，直接跑 `sandbox_e2e.py --confirm`。攻击矩阵里原本"允许"的 `network_loopback` 会怎样？证据会写成"通过"吗？

<details>
<summary>展开参考答案与推理</summary>

1. 案例一对**一半**。scheduler CLI 那条路径确实有 `AGENT_SANDBOX=off` 的回退（ADR 0031 的回滚一节写了回到 `create_subprocess_exec`）；但 MCP 执行路径没有 unsandboxed 分支——ADR 0033 明确说 `sandbox.supported()` 为假时返回 `sandbox_unavailable`，`AGENT_SANDBOX=off` 不会让 MCP 落到主机进程。把两条路径混为一谈是最常见的误读。
2. 案例二：`network_loopback` 会失败，探针**如实记为失败**，不会伪装成通过。ADR 0029 写明"未提权时该项会失败并如实记录"。攻击矩阵的 `passed` 是"应拒绝的都拒绝、应放行的都放行"的整体结论，豁免丢失时 `violations` 不会为空。
3. 容易混淆："网络默认 deny 等于容器完全不能联网"。不是。默认 deny 由 OS 能力强制，loopback 是按 SID 单独豁免的例外，专门留给容器内 CLI 调可信网关；外网、注册表、UNC 仍然拒绝。
4. 容易混淆："`child_process` 检查通过说明沙箱漏了进程限制"。AppContainer 管的是资源访问，不管进程数量；限制进程数由 Job Object 的 `ACTIVE_PROCESS` 承担。两者是不同层，不能互相替代。
5. 容易混淆："暂存目录用了 `(OI)(CI)(RX)`，所以容器能读该目录下的秘密"。授权范围只是三块暂存目录；宿主用户目录、SSH key 等未授权路径仍由 OS 拒绝，`read_host_secret` 检查就是证据。

</details>

## 能证明什么 / 不能证明什么

**机器验证**：`tests/test_sandbox.py` `6 passed`、`tests/test_scheduler_sandbox.py` `4 passed`；本机检查到暂存运行时存在；`docs/evidence/appcontainer-attack-matrix.json` 记录 `violations=[]`、`passed=true`，九项检查含环境密钥未泄漏与子进程观察项；`docs/evidence/sandbox-run-e2e.json` 记录 Run `succeeded`、消息落库。两个 e2e 脚本的 `--confirm` 行为（不给就拒绝执行）来自源码与本机 `--help` 核对。

**源码规则推算**：拒绝来自 OS 的 `UnauthorizedAccessException` 而不是应用层 `if`；环境从白名单构造，密钥变量不继承；`_SECURITY_CAPABILITIES(sid_ptr, None, 0, 0)` 表示零能力；三块暂存目录用 `(OI)(CI)(RX)` 一次性授权。这些结论由读 `sandbox.py`/`sandbox_stage.py` 与 ADR 0029/0031 得出。

**明确未验证**：攻击矩阵与完整 Run 都是**本机实测**，换机器必须重建暂存运行时与 loopback 豁免；真实供应商账号、真实第三方 MCP server 未验，也没有逐 server 出站白名单。签名、自动更新、真实安装与真人试学按用户决定不做。一次成功的 Run 不等于"任意环境安全"，更不等于"可以开放高风险工具"。

## 下一步

最后一课 [52 桌面宿主 daemon 与托盘](52-桌面宿主daemon与托盘.md) 讲 Tauri Host 与 daemon 的进程边界：谁管窗口、谁管监督、关窗为什么后台不中断，以及 daemon 控制协议为什么只管进程不管业务事实。
