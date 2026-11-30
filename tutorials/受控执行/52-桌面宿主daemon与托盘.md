# 52 · 桌面宿主 daemon 与托盘：谁管窗口，谁管进程

林澈关掉了 CareerLens 的窗口，但那个后台 Run 还在继续，几分钟后通知弹了出来。他有点困惑：应用不是关了吗，谁在跑任务？

这一课讲桌面宿主的进程边界：**Tauri Host 管窗口和原生文件，daemon 管进程监督，业务事实在 FastAPI + 业务库**。关窗只是隐藏到托盘，不是退出；daemon 重启进程，但不生成回答、不碰业务表。阅读约 21 分钟，动手约 18 分钟。需要本机构建产物或按 ADR 0005 打包。 [上一课：AppContainer 沙箱与攻击矩阵](51-AppContainer沙箱与攻击矩阵.md) · 下一课进入第 9 章画像与成长。

**对应版本**：按 ADR 0001/0007/0008/0009/0014/0025 与 `contracts/daemon-control-v1.json` 核对。

**对应源码**：`backend/app/runtime/daemon/`（contract/supervisor/control_ipc/lifecycle）、`desktop/src-tauri/src/`、`desktop/README.md`。

---

## 先把三层进程放在一张图里

V4 的进程边界按"状态权威"划分：

| 进程 | 管什么 | 不管什么 |
| --- | --- | --- |
| Tauri Host | 窗口、托盘、原生文件对话框、关窗行为 | 不写业务事实、不生成回答 |
| daemon（用户级） | 监督 API/Worker 进程、退避重启、控制管道 | 不生成回答、不读业务表、不创建 Run |
| FastAPI + 业务库 | Run/会话/事件/审批/证据的唯一事实源 | 不管窗口 |
| Agent CLI（每会话一个） | 执行一轮 Agent，说 JSONL v1 | 不直连业务库 |

<details>
<summary>一张图（文字版在下面）</summary>

```mermaid
%%{init: {"theme":"base","themeVariables":{"fontFamily":"system-ui, sans-serif","fontSize":"14px","lineColor":"#55746c","edgeLabelBackground":"#f4f8f6"},"flowchart":{"nodeSpacing":20,"rankSpacing":26,"curve":"basis"}}}%%
flowchart TB
    accTitle: 桌面宿主三层进程边界
    accDescr: Tauri Host 通过命名管道控制 daemon，daemon 监督 API 与 Worker，二者写业务库；关窗隐藏到托盘不中断后台 Run。
    T["Tauri Host<br/>窗口/托盘/文件"] -->|命名管道 v1| D["daemon<br/>监督/重启/控制"]
    D --> API["API 进程"]
    D --> W["Worker 进程"]
    API --> DB["业务库<br/>唯一事实源"]
    W --> DB
    API --> C["每会话 CLI<br/>沙箱内"]
    C --> API
    T -.关窗.-> X["隐藏到托盘<br/>后台继续"]
```

箭头方向很重要：Host 只通过控制管道吩咐 daemon 做事；daemon 只保证进程活着；真正的事实流动发生在 API/Worker 与业务库之间。

</details>

## 第 1 块：daemon 的控制协议

`contracts/daemon-control-v1.json` 冻结了管道控制面：握手 `hello` + 四条命令（`ping`/`status`/`restart`/`stop`）、6 个错误码、四条边界规则。

四条规则是设计的核心：

1. daemon **不持有业务事实**（Runs、会话、内容都在业务库）；
2. `stop` **不删库**，只停进程；
3. 控制面**不暴露用户内容**（status 只报进程与版本，不报消息）；
4. 不兼容变化要**升版本**，不静默改协议。

实现上，`control_ipc.py` 按契约驱动分发：`hello` 握手后才接受命令，未握手直接拒绝；单帧超过 64 KiB 返回 `frame_too_large` 并断开该连接，不再静默丢弃。

**为什么握手是必须的**：命名管道按 SID 限定 DACL，只让当前用户访问；握手再确认客户端懂同一版协议。两者一起防止误连和版本错配。Host 侧的客户端常量写成字段表更直观：

| 常量 | 值 | 约束 |
| --- | --- | --- |
| `DEFAULT_PIPE` | `\\.\pipe\careerlens-daemon` | 可用 `CAREERLENS_DAEMON_PIPE` 覆盖 |
| `PROTOCOL` | `1` | 握手返回不一致即 `protocol mismatch` |
| `CLIENT` / `CLIENT_VERSION` | `careerlens-desktop` / `0.4.0` | hello 参数 |
| `MAX_FRAME_BYTES` | `65536` | 请求帧 ≥ 该值直接拒绝 |
| `PIPE_TIMEOUT_MS` | `1500` | `WaitNamedPipeW` 等待上限 |
| `HANDSHAKE_ATTEMPTS` | `3` | 连不上/握手失败的重试次数 |

`desktop/src-tauri/src/daemon.rs::send()` 最能说明"为什么不能拆成两次连接"：

```rust
// desktop/src-tauri/src/daemon.rs（精简）
let hello = json!({"command": "hello", "params": {
    "protocol": PROTOCOL, "client": CLIENT, "client_version": CLIENT_VERSION}});
let request = json!({ "command": command, "params": params });
for _ in 0..HANDSHAKE_ATTEMPTS {
    let handle = open_pipe(pipe_name)?;
    let handshake = exchange(handle, &hello);
    // 握手成功后必须复用同一个 handle 发命令
    let result = exchange(handle, &request);
    close(handle);
    return result;
}
```

注释写得很直白：daemon 的会话状态是**按连接**保存的，把 hello 和命令分到两条连接上，`status` 会永远拿到 `not_ready`。契约里的 `ping` 在握手前可用（`test_ping_works_before_ready`），其他命令都要先握手；`restart` 的 `role` 参数被限成 `api`/`worker`/`scheduler`（`test_restart_only_allows_known_roles`）。

## 第 2 块：监督与回收

`supervisor.py` 是纯逻辑（依赖注入假进程/假时钟，Linux 也能测）：

- 退避重启：`0.5 × 2ⁿ` 秒，上限 15 秒；
- 熔断：6 次/分钟内不再重启，避免崩溃循环；
- 健康判据：`GET /health/live` 返回 200 才算活；
- 单实例：命名互斥量，第二个实例退出码 3；
- 进程组回收：daemon 自己在 Job Object 里，`KILL_ON_JOB_CLOSE` 保证强杀 daemon 后子进程也被回收。

一个真实 Windows 坑写在 ADR 0007 里：`CreateJobObjectW`/`CreateNamedPipeW` 不声明 `restype` 时，HANDLE 在 64 位被截断，`AssignProcessToJobObject` 报 `ERROR_INVALID_HANDLE`。另一个坑是关闭仍阻塞在 `ConnectNamedPipe` 的管道句柄会挂住退出，必须先做一次客户端连接唤醒再 join/close。

退避与熔断的参数不是写死在流程里的魔数，而是 `Supervisor` 的构造参数：

```python
# backend/app/runtime/daemon/supervisor.py
class Supervisor:
    def __init__(self, roles=DEFAULT_ROLES, *, spawn, health,
                 now=time.time, sleep=time.sleep,
                 max_restarts=6, restart_window=60.0,
                 backoff_base=0.5, backoff_cap=15.0):
```

| 参数 | 默认值 | 对应现象 |
| --- | --- | --- |
| `max_restarts` / `restart_window` | `6` / `60.0` 秒 | 一分钟内重启 6 次后熔断，不再重启 |
| `backoff_base` / `backoff_cap` | `0.5` / `15.0` 秒 | 第 n 次等待 `0.5 × 2ⁿ`，封顶 15 秒 |
| `health` | 注入的探针 | `GET /health/live` 返回 200 才算健康 |
| `now` / `sleep` | 注入的时钟与睡眠 | 让 `test_crashed_child_restarts_with_backoff` 不用等真实秒数 |

`status()` 只暴露 `pid`/`restarts`/`running` 三个字段——这是"控制面不暴露用户内容"的具体落点；消息、Run、证据一张表都不在这里。

## 第 3 块：关窗为什么不中断 Run

Tauri Host 处理"关窗"时不是退出应用，而是隐藏到托盘，并通知 daemon 保持 API/Worker 运行。Run 的状态在业务库，CLI 进程由 scheduler 按会话管理——两者都不依赖窗口是否可见。

所以：关窗 → 后台继续 → 完成写库 → 桌面 toast 通知（第 47 课）。重新打开窗口，`/agent` 从业务库现读，消息和结果都在。`main.rs` 的事件处理把这件事写得很短：

```rust
// desktop/src-tauri/src/main.rs
RunEvent::WindowEvent {
    label, event: WindowEvent::CloseRequested { api, .. }, ..
} => {
    api.prevent_close();                       // 取消默认退出
    if let Some(window) = app.get_webview_window(&label) {
        let _ = window.hide();                 // 只是隐藏
    }
}
RunEvent::Exit => {
    app.state::<DaemonState>().shutdown();     // 真正退出才停 daemon
}
```

托盘菜单只有两项：`open_main_window`（打开主窗口）与 `quit`（退出）；左键点托盘图标也会 `show_main_window()`。也就是说，只有托盘"退出"或系统会话结束才走到 `shutdown()`。从登录项启动时，`setup()` 还会主动 `window.hide()`，避免抢走用户刚登录时的焦点。

**单 exe 的陷阱**：同一个打包 exe 按环境变量拉起不同角色。当前源码里的角色标志是 `CAREERLENS_SERVE`（api）、`CAREERLENS_WORKER`（worker），源码模式还多一个 `CAREERLENS_SCHEDULER`（见 `backend/app/runtime/daemon/lifecycle.py` 的 `SOURCE_ROLES`）。`test_build_spawner_passes_role_flag_and_base_env` 断言了 `build_spawner()` 会把角色的 `env_flag` 写成 `1`。只跑 API 不跑 Worker，Run 会永远停在 `queued`。早期笔记里写的 `CAREERLENS_PROBE_SERVE`/`CAREERLENS_PROBE_WORKER` 在当前源码里已搜不到，别再照抄。

## 第 4 块：开机自启与 WakeToRun

`/settings` 页可以切换开机自启（ADR 0025）。实现走 per-user Run 键：

```
HKCU\Software\Microsoft\Windows\CurrentVersion\Run
命令：<exe> --autostart
```

`--autostart` 启动时只驻留托盘，不弹主窗口。它不需要管理员权限，因为写的是当前用户的 Run 键。Rust 侧把状态和命令都冻结得很清楚：

```rust
// desktop/src-tauri/src/autostart.rs
const RUN_KEY: &str = r"Software\Microsoft\Windows\CurrentVersion\Run";
const VALUE_NAME: &str = "CareerLens";
pub const AUTOSTART_FLAG: &str = "--autostart";

pub struct AutostartStatus {
    pub supported: bool,
    pub enabled: bool,
    pub matches_current_exe: bool,  // 旧路径是否与当前 exe 一致
    pub command: String,
}
```

`autostart_status` / `autostart_set` 是仅有的两个 Tauri command，没有任何隐式打开自启的路径。`matches_current_exe` 是排查搬迁后自启失效的关键：移动或升级安装后，Run 键仍指向旧路径，此时 `enabled=true` 但 `matches_current_exe=false`，需要用户再切一次开关。`launched_by_autostart()` 只认**精确等于** `--autostart` 的参数，`--autostart=true` 不算。

`WakeToRun` 任务定义也已提供（`backend/app/runtime/windows_tasks.py`），但**未在本机注册、未在真机睡过**——按用户决定，真实睡眠/唤醒验收不做。第 48 课的唤醒对账是进程重启后的补账，不是 OS 定时唤醒。这两件事别混。

## 可复跑实验：daemon 契约与生命周期

**固定输入**（合成）：打包 exe + daemon，按角色环境变量起 API/Worker/scheduler；控制面走命名管道 v1。

**前置条件与命令**：Python 3.12 + 后端依赖；完整桌面动手还需要 Windows/WebView2/Node 22/pnpm/Rust。逻辑层从 `backend/` 跑：

```bash
cd D:/work/career/careerlens/backend
python -m pytest tests/test_daemon_contract.py tests/test_daemon_lifecycle.py -q
# CI 的 daemon-windows job 实际跑这五个文件：
python -m pytest tests/test_daemon_contract.py tests/test_daemon_supervisor.py tests/test_daemon_control.py tests/test_daemon_lifecycle.py tests/test_daemon_windows.py -q
```

本机实测：前两个文件 `18 passed in 0.40s`；五个文件合计 `50 passed in 0.62s`（本机是 Windows，管道/互斥量用例都真实执行了）。Rust 侧的运行命令是 `cargo test --manifest-path desktop/src-tauri/Cargo.toml`；本次环境的 shell 没把 `cargo` 放进 PATH，所以 Rust 测试**未在本机复跑**，相关结论来自源码与 `desktop/README.md`。

**先预测，再核对**：

| 要观察什么 | 预期 | 依据 |
| --- | --- | --- |
| daemon 就绪与三进程存活 | 是 | `/health/live`；`SOURCE_ROLES` |
| 单实例锁 | 第二个实例退出码 3，输出 `DAEMON_ALREADY_RUNNING` | `test_run_daemon_exits_three_when_instance_exists` |
| `taskkill /F` 后 API | 自动重启，`restarts=1` | 退避重启；`test_crashed_child_restarts_with_backoff` |
| `stop` 命令 | 退出码 0，无孤儿 | 进程组回收 |
| 强杀 daemon | Job Object 回收子进程 | `KILL_ON_JOB_CLOSE`；ADR 0005 |
| 未握手发命令 | `not_ready` 拒绝 | `test_command_without_hello_is_not_ready` |
| `ping` 在就绪前 | 可用 | `test_ping_works_before_ready` |
| 单帧 > 64 KiB | `frame_too_large` 并断开该连接 | `test_oversized_frame_is_rejected_before_parsing` |
| `restart` 传未知角色 | 拒绝 | `test_restart_rejects_unknown_role` |

**完整桌面路径**（可选，需要构建产物）：在仓库根目录执行 `.\desktop\scripts\start.ps1`，再用 `Invoke-RestMethod http://127.0.0.1:8123/health/ready` 看 `status: ok`；`/settings` 切自启后，用 `autostart_status` 对照 `matches_current_exe`。

**失败恢复**：

| 现象 | 判断 | 恢复 |
| --- | --- | --- |
| Run 一直 `queued` | 只起了 API 没起 Worker/scheduler | 查三个角色进程都在 |
| daemon 重启不了 | 一分钟内熔断（6 次） | 看重启计数与日志 |
| 第二个 daemon 退出 3 | 单实例锁，正常 | 不是错误 |
| 控制命令被拒 | 没先 `hello` | 同一连接完成握手+命令 |
| 强杀后留孤儿 | Job Object 没覆盖 | 查回退路径与 ADR 0005 |
| 点自启没反应 | 旧路径，`matches_current_exe=false` | 重跑 `start.ps1` 并重新切开关 |
| 本机无 cargo | Rust 工具链不在 PATH | 按 `desktop/README.md` 装 Rust stable（MSVC） |

## 常见坑，提前绕开

| 现象 | 原因 | 怎么判断 |
| --- | --- | --- |
| Run 一直 queued | 只起了 API 没起 Worker | 查两个进程都在 |
| daemon 重启不了 | 熔断触发（6 次/分钟） | 看重启计数与日志 |
| 第二个 daemon 退出 3 | 单实例锁，正常 | 不是错误 |
| 强杀后留孤儿 | Job Object 没覆盖 | 查回退路径 |
| 控制命令被拒 | 没先 `hello` | 同一连接完成握手+命令 |
| 把 `ping` 也当成要握手 | 它是契约里的例外 | `test_ping_works_before_ready` |
| 把 hello 和 status 拆两条连接 | 会话状态按连接保存 | 必得 `not_ready` |
| `restart` 传 `api-worker` | 角色只认三个 | 看 `restart_roles` |
| 照抄 `CAREERLENS_PROBE_SERVE` | 旧笔记里的变量已不存在 | 用 `CAREERLENS_SERVE`/`_WORKER` |
| 把自启当成唤醒睡眠机器 | 二者不同 | `WakeToRun` 未注册未真机验证 |

## 边界：签名与真实安装不做

Tauri 2 骨架能构建通过，NSIS 包能生成，但**签名、自动更新、真实安装与用户试学按用户决定不做**。本课的进程边界与监督逻辑有本机证据，不等于"安装包可发布"。

## 这些代码在真实项目里落在哪

- daemon：`backend/app/runtime/daemon/` 五个模块；入口 `python -m app.runtime.daemon --api-exe <path>`。
- 协议：`contracts/daemon-control-v1.json`；ADR 0007/0008/0009。
- 桌面：`desktop/src-tauri/src/`（`autostart.rs` 等）、`desktop/README.md`；ADR 0014/0019/0025。
- 打包：ADR 0005；`desktop/scripts/build-frontend.mjs`。

## 只改一个变量，再跑一次

固定输入：合约 `contracts/daemon-control-v1.json`（protocol 1）、一个假进程/假时钟的 `Supervisor`、同一连接内的 JSON 帧。命令从 `backend/` 执行：

```bash
python -m pytest tests/test_daemon_control.py::test_command_without_hello_is_not_ready -q
python -m pytest tests/test_daemon_control.py::test_ping_works_before_ready -q
python -m pytest tests/test_daemon_control.py::test_restart_rejects_unknown_role -q
python -m pytest tests/test_daemon_control.py::test_oversized_frame_is_rejected_before_parsing -q
python -m pytest tests/test_daemon_lifecycle.py::test_run_daemon_exits_three_when_instance_exists -q
python -m pytest tests/test_daemon_supervisor.py -q
```

**先预测，再核对**：

| 组别 | 只改的变量 | 先写下你的预测 | 本次实测 / 预期 | 源码依据 |
| --- | --- | --- | --- | --- |
| 控制面基线 | 无 | | 五个节点合计 `5 passed in 0.10s` | `tests/test_daemon_control.py` |
| 握手 | 去掉 `hello`，直接发 `status` | | `not_ready` | `ControlPlane.dispatch()` 的 `session.handshaken` 判断 |
| 例外 | 命令换成 `ping` | | 握手前也能用 | 契约例外；`test_ping_works_before_ready` |
| 重启角色 | `role` 改成 `api-worker` | | 拒绝 | `restart_roles=("api","worker","scheduler")` |
| 帧大小 | 从 64 KiB 内改到超上限 | | `frame_too_large`，不再解析 | `MAX_FRAME_CHARS = 64*1024` |
| 单实例 | 让 `SingleInstance.acquire()` 返回 false | | 退出码 3 + `DAEMON_ALREADY_RUNNING` | `run_daemon()` |
| 退避 | 让假时钟推进到第一次崩溃后 | | 等待约 `0.5×2ⁿ`，封顶 15 秒 | `Supervisor.__init__` 默认参数 |

`tests/test_daemon_supervisor.py` 用假进程和假时钟跑完整退避/熔断逻辑，不需要真的杀进程；本机五个控制面节点的输出是实跑所得。`test_daemon_windows.py` 里的命名管道、互斥量用例在本机（Windows）也真实执行了，CI 的 `daemon-windows` job 覆盖同一组文件。

**为什么这些实验不碰业务库**：`ControlPlane.dispatch()`、`Supervisor`、`SingleInstance` 都是纯逻辑或注入依赖的对象，测试里没有 FastAPI、没有 SQLAlchemy。这正是"daemon 不持有业务事实"在测试结构上的体现——想验证某个控制行为，不需要先造一条 Run。

## 换个输入检验一下

**新案例一**：有人把 `hello` 和 `status` 分别写到两条管道连接上，理由是"反正都连同一个管道名"。请预测 `status` 的返回。

**新案例二**：用户把安装目录从 `C:\Program Files\CareerLens` 搬到 D 盘，然后打开 `/settings`，看到开机自启开关仍是"开"。这算正常吗？再问：`--autostart=true` 能不能被识别为自启启动？

<details>
<summary>展开参考答案与推理</summary>

1. 案例一返回 `not_ready`。`daemon.rs::send()` 的注释说明了原因：会话状态按连接保存，握手只在新连接上生效；必须 `hello` 之后在同一 handle 上紧跟着发命令。DACL 限制"谁能连"，握手限制"这条连接懂不懂协议"，两件事不能互相代替。
2. 案例二的第一步：`enabled=true` 但 `matches_current_exe=false`，这是**预期的诊断信息**，不是自启已经生效。Run 键里留的是搬动前的路径，登录时拉不起当前 exe；需要重新运行 `start.ps1` 或手动切一次开关写入新路径。
3. 案例二的第二步：`--autostart=true` 不会被识别。`launched_by_autostart()` 用 `arg == AUTOSTART_FLAG` 做精确比较；`autostart.rs` 的单元测试专门断言了这一点。
4. 容易混淆："关窗等于退出应用，Run 会被取消"。不是。`CloseRequested` 事件里调用了 `api.prevent_close()` 再 `window.hide()`；Run 在业务库，只有托盘"退出"或系统会话结束才调用 `shutdown()`。
5. 容易混淆："开机自启承担了睡眠唤醒"。没有。`autostart.rs` 的注释写明它不唤醒睡眠机器；`WakeToRun` 任务定义存在但未在本机注册、未在真机睡过，第 48 课的唤醒对账是进程重启后的补账，不是 OS 定时唤醒。

</details>

## 能证明什么 / 不能证明什么

**机器验证**：本机实跑 `tests/test_daemon_contract.py` + `tests/test_daemon_lifecycle.py` 得 `18 passed`，加上 supervisor/control/windows 共 `50 passed`；其中命名管道、互斥量、Job Object 相关用例在 Windows 上真实执行。`test_daemon_contract.py` 断言磁盘契约与内置副本的命令集、错误码、`restart_roles` 一致，也会拒绝未知版本（version 99）。

**源码规则推算**：Host 只通过控制管道吩咐 daemon；`status()` 只暴露 pid/version/uptime/roles 与子进程状态，不暴露消息内容；退避 `0.5×2ⁿ`、熔断 6 次/分钟、`KILL_ON_JOB_CLOSE` 回收都来自源码与 ADR 0007/0008/0009。Rust 侧 `cargo test` 本次未在 shell 中复跑（无 cargo），相关结论是源码阅读结果，不是本机 Rust 测试结论。

**明确未验证**：签名、自动更新、真实安装与用户试学按用户决定不做；NSIS 未签名产物可生成不等于"安装包可发布"。`WakeToRun` 未注册、未在真机睡眠/唤醒验证。真实供应商账号、真实第三方 MCP server 同样未验——它们分属第 50/51 课的边界。不要把"daemon 逻辑通过测试"写成"桌面发布链路已验收"。

## 下一步

第 8 章结束。进入第 9 章画像与成长：从 [53 自陈测评与约束](../画像与成长/53-自陈测评与约束.md) 开始，看三份带许可说明的量表怎样在"不改事实画像、不改匹配分"的前提下提供探索层。
