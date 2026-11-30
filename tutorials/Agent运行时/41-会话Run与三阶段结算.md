# 41 · 会话 Run 与三阶段结算：ACK 不算成功

林澈在 `/agent` 提交了一轮，看到事件列表里出现 `run.acknowledged`，就以为任务成功了。刷新后却发现状态还是 `running`，直到过了几秒才变成 `succeeded`。他把这张截图发给你问：为什么"已确认"不等于"已完成"？

这一课拆开工作台里最容易混淆的两样东西：**会话消息**和**Run 执行**。学完你能说清三段结算各自确认了什么、CLI 的身份为什么被锁死在一次执行上，以及旧代 attempt 为什么写不进新事实。需要 Python 后端依赖跑测试，阅读约 24 分钟，动手约 25 分钟。 [上一课：Agent 工作台导览](40-Agent工作台导览.md) · [下一课：模型网关与流式 SSE](42-模型网关与流式SSE.md)

**对应版本**：协议按 `contracts/runtime-jsonl-v1.methods.json` 与 ADR 0010 核对。

**对应源码**：`backend/app/runtime/agent/store.py`、`capability.py`、`cli.py`、`backend/app/runtime/agent/scheduler.py`、`backend/app/models/agent.py`。

---

## 先把一次执行放在整条链里看

工作台的"消息历史"面板读的是 `agent_session_messages`，那是用户和助手说过的话。"实时事件"面板读的是 `agent_runs` 与它的事件，那是**一次执行的过程**。两者相关但不同：一个会话能有很多轮 Run，一轮 Run 又可能追加多条助手消息。

执行链路是这样的：调度器从业务库领到一个 `agent` 类型的 Run，绑定会话与代次，签发一个短命的 capability；每会话一个 CLI 进程拿着这个 capability 去内部网关取模型与工具；CLI 用 JSONL v1 报告进度，最后给出结算信号；业务库确认后才写终态。

<details>
<summary>一张图（文字版在下面）</summary>

```mermaid
%%{init: {"theme":"base","themeVariables":{"fontFamily":"system-ui, sans-serif","fontSize":"14px","lineColor":"#55746c","edgeLabelBackground":"#f4f8f6"},"flowchart":{"nodeSpacing":20,"rankSpacing":26,"curve":"basis"}}}%%
flowchart TB
    accTitle: 一次 agent 执行的三阶段结算
    accDescr: 调度器领取 Run 并绑定会话代次，签发短命 capability；CLI 启动后依次发出 started、delta、acknowledged、settled、committed，只有 committed 是业务库确认的事实。
    A["Scheduler 领取 Run<br/>绑定 session + generation"] --> B["签发 capability<br/>user/session/run/attempt/gen"]
    B --> C["CLI 启动 warm<br/>stdio 双向 JSONL"]
    C --> D["run.started"]
    D --> E["逐字 delta / 工具调用事件"]
    E --> F["run.acknowledged<br/>CLI 接受这一轮"]
    F --> G["run.settled<br/>CLI 视角完成"]
    G --> H["run.committed + 终态<br/>业务库事务确认"]
    H --> I["消息与事件落库<br/>页面刷新可见"]
```

`acknowledged` 和 `settled` 是 CLI 视角的信号；只有 `committed` 才是业务库确认的事实。这正是林澈那张截图里"已确认却还在运行"的原因。

</details>

## 一张地图：四层各自防什么

| 层 | 关键对象 | 防什么 | 谁说了算 |
| --- | --- | --- | --- |
| 持久会话 | `agent_sessions`、`agent_session_messages` | 关窗口丢上下文 | 业务库事务 |
| 执行记录 | `agent_runs`（`executor_kind=agent`、`session_id`） | workflow 与 agent 队列混领 | 调度器只领 agent |
| 身份令牌 | HMAC capability | 一个 token 跨用户/跨轮复用 | 绑定五元组，过期即失效 |
| 结算边界 | ACK → settled → committed | 把 CLI 的"我以为完成"当事实 | 业务库确认后才写终态 |

## 第 1 块：会话与 Run 的数据面

先看迁移 `a9b8c7d6e5f4` 建立的表。下面只列本课用到的列：

```python
class AgentSession(Base):
    id: Mapped[str]                 # 会话主键
    user_id: Mapped[str]            # 归属用户
    title: Mapped[str]              # 工作台显示的标题

class AgentRun(Base):
    id: Mapped[str]
    user_id: Mapped[str]
    executor_kind: Mapped[str]      # workflow 或 agent
    session_id: Mapped[str | None]  # agent 执行绑定的会话
    status: Mapped[str]             # queued / running / succeeded / failed ...
    attempts: Mapped[int]
    fencing_token: Mapped[int]      # 代次，旧 Worker 写不进新状态
```

关键约束：**Worker 只领取 `workflow`，Scheduler 只领取 `agent`**。两类执行共用一张 Run 表，但领取方不同，避免把后台报告和 Agent 对话塞进同一个队列。同用户唯一运行索引只约束 workflow——Agent 允许同一会话串行多轮，但每轮都有独立 Run。

## 第 2 块：capability 为什么绑定一次执行

CLI 不是直接连业务库，而是访问 `/internal/agent/*`。这些端点靠 HMAC capability 鉴权。`issue()` 时写进 token 的不是一个"登录态"，而是五个绑定值加一个过期时间：

```python
# backend/app/runtime/agent/capability.py（原文）
@dataclass(frozen=True)
class Capability:
    user_id: str
    session_id: str
    run_id: str
    attempt: int
    runtime_generation: int
    expires_at: int
```

写入 token 的载荷用短键，并按 `sort_keys=True` 序列化后用 HMAC-SHA256 签名：

| 载荷键 | 含义 | 校验时的作用 |
| --- | --- | --- |
| `sub` | user_id | 会话/消息查询都带它 |
| `sid` | session_id | 限定到单个会话 |
| `rid` | run_id | 限定到单轮 Run |
| `att` | attempt | 重试换代后旧 token 失效 |
| `gen` | runtime_generation | 运行时换代后旧 CLI 失效 |
| `exp` | 过期时间戳 | `verify()` 检查 `exp <= now` 即拒 |
| `v` | 协议版本 | 版本不符直接拒 |

网关校验时要求五个值全部对上当前 Run 的状态：用户、会话、Run、执行次数、代次，任何一个不匹配就拒绝（409 capability no longer matches）。这意味着：

- 换一个 attempt，旧 token 立刻失效；
- 运行时换代，旧 CLI 手里的 token 失效；
- 拿 A 会话的 token 去读 B 会话，失败。

**为什么不用长期令牌**：Agent 会调用模型和工具，token 一旦泄露就能冒充用户读证据。把它锁死到"一次执行"后，泄露窗口只有这一轮，且换代或重试都会作废。

## 第 3 块：三段结算，各确认什么

`contracts/runtime-jsonl-v1.methods.json` 把结算拆成三段：

| 信号 | 谁发出 | 确认什么 | 不确认什么 |
| --- | --- | --- | --- |
| `run.acknowledged` | CLI | 我收到这一轮，开始处理 | 不表示模型已回答、工具已调用 |
| `run.settled` | CLI | 我这边完成了，给出结果或失败原因 | 不表示业务库已写入终态 |
| `run.committed` | 业务库 | 事实已提交：消息、事件、终态同事务落库 | 不表示前端已经刷新显示 |

契约里写得很直白：`run.settled 事件是 CLI 视角的结算信号，不等于业务库已提交；业务事实以 FastAPI 事务为准。`

事件 `seq` 与行写入在同一事务里，写事件必须带当前 fencing token。这样旧 attempt 无法插入新事实：它拿到的是旧代次，提交时校验不通过，事件和状态一起回滚。

`backend/app/runtime/agent/store.py` 的 `settle()` 把后两段写在一个事务里，顺序能直接读出"为什么 settled 不等于成功"：

```python
# backend/app/runtime/agent/store.py（精简，保留关键顺序）
async def settle(session, *, claim, generation, stop_reason, text, citations=None, usage=None):
    run = await _lock_claim(session, claim)
    acknowledged = (run.result or {}).get("acknowledged", {})
    if generation != acknowledged.get("runtime_generation"):
        raise StaleClaim("Cannot settle a run from a stale runtime generation")
    await _append(session, run, claim, "run.settled", {...}, generation=generation)  # 第一段
    record = await get_session(session, claim.user_id, claim.session_id, lock=True)
    if record is not None and text:
        await append_message(session, record=record, role="assistant", content=text, ...)  # 写消息
    await _append(session, run, claim, "run.committed", {...}, generation=generation)  # 第二段
    run.status = "succeeded" if stop_reason == "completed" else "failed"
    run.error_code = None if stop_reason == "completed" else stop_reason
```

先写 `run.settled` 事件、再追加助手消息、再写 `run.committed`、最后才把 `run.status` 改成终态，全部在同一个 `session` 里 `flush()`。所以从别的连接读到的 `succeeded` 一定伴随 `committed` 事件和那条助手消息；只看到 `settled` 时，事务还没提交，Run 仍是 `running`。

`acknowledge()` 则只写 `run.acknowledged` 并把代次记进 `run.result`，不改 `status`——这是林澈截图里"已确认却还在运行"的直接源码原因。

## 第 4 块：工具身份为什么拒绝模型传参

CLI 只有两个只读工具：`search_evidence` 和 `get_profile`。它们的身份来自 capability，不来自模型输出。工具层有一道硬性检查：

```python
# backend/app/runtime/agent/tools.py（精简）
# Model-supplied identity is never authoritative; reject it loudly.
if forbidden in args:
    raise ToolRejected("identity_in_args", f"{forbidden} must not be supplied by the model")
```

如果模型在工具参数里写 `user_id="u2"`，不会静默改成当前用户，而是**直接报错**。这条设计让越权尝试变成可见的诊断，而不是悄悄读错数据。每次调用都写审计，工作台的"待审批"只处理写工具，不处理这两个只读工具。

## 可复跑实验：三阶段与旧代拒绝

**固定输入**（合成）：一个 `agent` Run，CLI 先 `run.start` → 流式 delta → 工具调用 → `run.settled`；同时准备一个低代次的 `run.start` 重放。

**先预测，再核对**：

| 要观察什么 | 预期 | 依据 |
| --- | --- | --- |
| `acknowledged` 后 Run 状态 | 仍 `running`，不是 `succeeded` | 契约 `settlement` 说明 |
| `settled` 后直接查 Run | 可能还没 `committed`，要等业务库事务 | ADR 0010 |
| 事件 `seq` 是否连续 | 连续，且与行写入同事务 | `store.py` 事件写入 |
| 低 `runtime_generation` 重放 | `stale_generation`，不覆盖新代 | 契约代际拒绝规则 |
| 模型传 `user_id` 调只读工具 | `identity_in_args` 拒绝，不是改写成当前用户 | `tools.py` 身份检查 |

跑法：在 `backend/` 下执行：

```bash
cd D:/work/career/careerlens/backend
./.venv/Scripts/python.exe -m pytest tests/test_agent_store.py::test_submit_acks_and_commits_are_separate tests/test_agent_store.py::test_stale_claim_and_wrong_generation_are_rejected tests/test_agent_cli.py -q
```

macOS/Linux 把 `./.venv/Scripts/python.exe` 换成 `./.venv/bin/python`。

**前置条件**：`backend/.venv` 已装 dev 依赖（缺依赖时 `pip install -e '.[dev]'`）；测试用真实 CLI 子进程加桩网关，使用独立 SQLite 夹具库，**不需要真实供应商账号**，也不碰生产数据。第一次在本机跑若报原生模块加载错误，重建 `.venv` 再装依赖即可，不要用系统 Python 直接跑。

**命令怎么读**：`test_submit_acks_and_commits_are_separate` 用固定输入走完整三段——`new_turn` 写用户消息 `find Docker evidence`，`bind_and_ack` 后断言 `generation == 2`，再 `settle` 得到 `run.status == "succeeded"`；`test_cli_warm_bind_runs_a_tool_and_settles` 则起真实 CLI 子进程跑一遍工具+结算。

**预期输出**：`test_submit_acks_and_commits_are_separate` 里的事件序列断言是 `kinds[:3] == ["run.queued", "run.started", "run.acknowledged"]`、`kinds[-3:] == ["message.delta", "run.settled", "run.committed"]`，且 `event.seq` 是从 1 开始的连续整数；助手消息 `final answer` 带 `citations=[{"evidence_id": "e1"}]`。`test_stale_claim_and_wrong_generation_are_rejected` 对旧代次重放抛 `StaleClaim`，且目标 Run 仍停在 `running`。具体的 `passed` 数受依赖版本影响，属于机器验证项，换环境后要重新核对。

**失败恢复**：若断言不符，先确认在 `backend/` 目录、用 `.venv` 解释器；夹具库每次测试独立，重跑即可恢复到初始状态。若 CLI 子进程测试卡住，检查是否有上一次遗留的 CLI 进程占用，确认后停掉再跑，不要强杀无关进程。

## 常见坑，提前绕开

| 现象 | 原因 | 怎么判断 |
| --- | --- | --- |
| 看到 `settled` 就当成功 | 混淆 CLI 视角与业务库事实 | 查 Run 终态是否 `succeeded` 且有 `committed` |
| 重试后旧事件还在但状态没变 | 旧代 token 被拒，事件未提交 | 看 `attempts` 与 `fencing_token` |
| 工具报 `identity_in_args` | 模型把身份写进参数 | 身份必须从 capability 取，不要提示模型传 |
| 同一会话连续提交被拒 | 唯一索引只约束 workflow，不是这里 | 检查 `executor_kind` 是否为 `agent` |
| token 用了很久还"有效" | 忽略了 `exp` 过期检查 | `verify()` 里 `exp <= now` 即拒；它是一次性短令不是长期令牌 |
| 换代后旧 CLI 还能写 | 没带 `runtime_generation` | `append_event`/`settle` 会比对 ACK 时记下的代次 |

## 这些代码在真实项目里落在哪

- 协议：`contracts/runtime-jsonl-v1.methods.json` 的 `run.start`/`run.settled` 与事件种类；ADR 0003/0006/0010。
- 数据：`backend/app/runtime/agent/store.py` 的 `submit_turn`/结算；`backend/app/models/agent.py` 的会话、消息、审批表。
- 身份：`backend/app/runtime/agent/capability.py` 的 `issue()`/`verify()`；网关 `backend/app/api/routes/agent_internal.py`。
- 工具：`backend/app/runtime/agent/tools.py` 的只读工具与身份拒绝。

## 只改一个变量，再跑一次

上一节跑的是"正常三段 + 旧代拒绝"。这一节只改 `runtime_generation` 一个变量，看结算边界怎样挡住旧代 CLI。固定输入是同一条 Run、同一个 claim、同一段 `final answer`，只把传给 `append_event` 的代次从"ACK 时的代次"改成"代次 + 1"。

```bash
cd D:/work/career/careerlens/backend
./.venv/Scripts/python.exe -m pytest tests/test_agent_store.py::test_stale_claim_and_wrong_generation_are_rejected -q
```

macOS/Linux 换成 `./.venv/bin/python`。测试用独立夹具库，不需要真实账号或供应商密钥。

**先预测，再核对**：

| 只改的变量 | 先写下你的预测 | 预期结果 | 源码依据 |
| --- | --- | --- | --- |
| 基线：`generation == 2` 结算 | 写入成功 | `status=succeeded`，事件连续 | `test_submit_acks_and_commits_are_separate` |
| 改成 `generation = 2 + 1` 再追加事件 | 被拒 | 抛 `StaleClaim`，Run 仍 `running` | `store.append_event` 代次比对 |
| 结算完成后旧 claim 重放 | 被拒 | 抛 `StaleClaim`（Run 已终态） | `_append` 的 `status.not_in(TERMINAL)` 条件 |
| token 里 `att` 改成别的数 | 网关 409 | capability 与 Run 状态不匹配 | `agent_internal._capability` 校验 |

核对重点：`test_stale_claim_and_wrong_generation_are_rejected` 里对 `row2` 用 `generation2 + 1` 追加事件会抛 `StaleClaim`，随后查出该 Run 的 `status` 仍是 `running`——说明旧代没有写进任何新事实。

**为什么这个变量值得改**：代次是 fencing 的核心。把"我以为是这一代"改成"其实是下一代"，就能证明系统拒绝的是陈旧执行者，而不是靠 CLI 自觉退出。这是"业务库唯一权威"在结算边界上的落点。

**失败恢复**：若 `StaleClaim` 没抛出，先确认测试没有跳过 `bind_and_ack`（代次要在 ACK 时记下）；夹具库每次独立，重跑即可恢复。

## 换个输入检验一下

一个新情形，先作答再展开答案。

**新情形**：CLI 进程发完 `run.acknowledged` 后立刻崩溃，没有发出 `run.settled`。工作台会显示什么？过一会儿另一个 CLI 接手这一轮，它还能用旧 token 直接 `settle` 吗？助手消息会不会出现两条？

请先写下三条判断，再核对。

<details>
<summary>展开参考答案与推理</summary>

1. **工作台只看到 `run.acknowledged`，Run 停在 `running`。** 因为 `acknowledge()` 只写 ACK 事件和 `run.result`，不改 `status`。林澈那张"已确认却还在运行"的截图正是这个状态。
2. **新 CLI 不能用旧 token 直接 settle。** 租约过期后 `claim_agent_run` 会把 Run 标成 `interrupted` 并把 `fencing_token += 1`，重新领取时又是新 attempt。旧 token 里的 `att`/`gen` 与当前 Run 不匹配，`settle` 里的 `_lock_claim` 和代次比对都会拒绝。
3. **助手消息不会重复。** 只有 `settle()` 写助手消息，而旧代 CLI 的 `settle` 被拒；新 CLI 重新跑完才写一次。消息表还有 `uq_agent_message_seq` 唯一约束兜底。

**容易混淆的说法**："ACK 是成功信号"——错，它只表示 CLI 收到这一轮。"崩溃后消息会残留一半"——错，消息和终态在同一个事务里，回滚后都不存在。"旧 CLI 重连就能续跑"——错，换代后必须重新领取并用新 capability，旧 token 已失效。

</details>

## 能证明什么 / 不能证明什么

| 档位 | 本课能给出的东西 | 依据 |
| --- | --- | --- |
| 机器验证 | 三段事件按顺序落库且 `seq` 连续；ACK 后 Run 仍 `running`；旧代次追加事件抛 `StaleClaim` 且 Run 保持 `running`；模型在参数里写 `user_id` 被 `identity_in_args` 拒绝 | `tests/test_agent_store.py` 的 `test_submit_acks_and_commits_are_separate`、`test_stale_claim_and_wrong_generation_are_rejected`；`tests/test_agent_cli.py`、`tests/test_agent_gateway.py` 的工具测试；本机通过数随环境变化，换环境需重跑 |
| 源码规则推算 | capability 绑定六段载荷（`sub/sid/rid/att/gen/exp`），`verify()` 逐项校验；`settle()` 先写 settled、再写消息、再写 committed、最后改终态 | `backend/app/runtime/agent/capability.py`、`store.py` 的现读代码；这是阅读源码推出的行为，不是对真实故障注入的实测 |
| 真实用户 / 真实供应商未验证 | 真实 CLI 子进程在操作系统层面的崩溃恢复、真实调度器的租约超时时序、真实供应商在流式过程中断网的表现 | 测试用桩网关与夹具库，没有连真实供应商，也没有采集真实用户会话；**未验证**，不要写成已验收 |

一句话记法：测试能证明"结算边界按事件与代次判定"，源码能推算"capability 怎样锁定一次执行"，而真实故障与真实供应商行为本课**未验证**。

## 下一步

下一课 [42 模型网关与流式 SSE](42-模型网关与流式SSE.md) 讲 CLI 拿到的模型输出怎样从供应商流进来：逐字 delta、工具分片、usage 缺失、429/5xx 重试，以及为什么"模型客户端"不是"Agent SDK"。
