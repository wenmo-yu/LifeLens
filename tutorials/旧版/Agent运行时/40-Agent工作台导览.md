# 40 · Agent 工作台导览：每个面板对应哪张表

林澈在工作台提交了一轮 Agent 会话，关掉网页去吃午饭。下午回来打开 `/agent`，上一轮消息还在，待审批也还在，后台 Run 的结果已经落库。他想知道：这个页面到底从哪读数据，为什么关窗口不会丢。

本课只做一件事：把工作台的每个面板和它背后的事实源对上号。不用写源码，浏览器打开页面就能跟做；要发真实请求时按第 11 课准备的账号与服务。阅读约 18 分钟，动手约 12 分钟。学完你能说清工作台为什么不另建一份事实、审批为什么必须回到页面处理、以及运行时状态从哪里判断"能不能提交新一轮"。 [上一课：真实模型与一致性服务器](../接入与边界/39-真实模型与一致性服务器.md) · [下一课：会话 Run 与三阶段结算](41-会话Run与三阶段结算.md)

**对应版本**：接口按当前 `main` 核对，页面为 `frontend/app/agent/page.tsx`。

**对应源码**：`frontend/app/agent/page.tsx`、`frontend/lib/api.ts`、`backend/app/api/routes/agent.py`、`backend/app/api/routes/agent_inbox.py`、`backend/app/api/routes/agent_multi.py`。

---

## 先把工作台放在整条链里看

前面几章里，证据、画像、岗位和报告都在工作台主页面 `/workspace` 上完成。Agent 工作台 `/agent` 是另一扇门：它面对的不是文档和岗位，而是**一轮轮 Agent 会话、待审批的工具调用、后台计划和通知**。

它们共用同一个后端和同一份业务库。工作台不保存自己的会话副本：页面上看到的消息、审批、Run 状态，都从 API 现读；提交一轮后，事实先写进数据库，再由页面刷新出来。这样关掉窗口不会中断后台 Run，换设备登录同一个账号也能接上。

<details>
<summary>一张图（文字版在下面）</summary>

```mermaid
%%{init: {"theme":"base","themeVariables":{"fontFamily":"system-ui, sans-serif","fontSize":"14px","lineColor":"#55746c","edgeLabelBackground":"#f4f8f6"},"flowchart":{"nodeSpacing":20,"rankSpacing":26,"curve":"basis"}}}%%
flowchart TB
    accTitle: Agent 工作台的面板与事实源
    accDescr: 用户在 /agent 的操作经 FastAPI 读写唯一业务库；会话消息、待审批、后台 Run、计划通知与运行时状态各自成表，页面从这些表现读现显示，通知只从真实事实派生。
    U["用户在 /agent 操作"] --> API["FastAPI + 业务库<br/>唯一事实源"]
    API --> S["会话与消息<br/>agent_sessions / messages"]
    API --> A["待审批<br/>agent_approvals"]
    API --> R["后台 Run<br/>agent_runs + SSE 事件"]
    API --> P["计划与通知<br/>schedules / notifications（派生）"]
    API --> H["运行时状态<br/>heartbeats + capabilities"]
    S --> UI["页面现读现显示"]
    A --> UI
    R --> UI
    P --> UI
    H --> UI
```

页面只是这些事实的视图：会话、审批、Run 和运行时状态来自业务库；通知从这些事实派生，只有已读回执单独落库。

</details>

## 一张地图：面板 ↔ API ↔ 事实

| 面板 | 页面里读到什么 | 调用的 API | 事实放在哪 |
| --- | --- | --- | --- |
| 连接与新建会话 | 用户标识、会话标题、会话列表 | `POST/GET /agent/sessions` | `agent_sessions` |
| 发送消息 | 一轮输入、Run 状态、消息历史 | `POST /agent/sessions/{id}/runs`、`GET .../messages` | `agent_session_messages`、`agent_runs` |
| 实时事件 | 提交后的事件流与终态 | `GET /runs/{id}/stream`（SSE） | `run_events`，带持久 `seq` |
| 待审批 | 等待批准的工具调用 | `GET /agent/approvals`、`POST /agent/approvals/{run_id}/decision` | `agent_approvals` + 审批账本 |
| 计划 | 周期任务与错过策略 | `GET/POST /agent/schedules` | `agent_schedules` |
| 任务树 | 父任务、子任务、预算与错误 | `GET /agent/tasks/...` | `agent_tasks` |
| 通知 | 未读、免打扰、点击加载 Run | `GET /agent/notifications`、`POST /agent/notifications/read` | 从真实事实派生 + 已读回执 |
| 只读检索 | 跨会话/任务/计划搜关键词 | `GET /agent/search` | 现查，不落第二份索引 |
| 运行时状态 | 能不能提交新一轮 | `GET /runtime/status`、`/runtime/capabilities` | 心跳表 + 配置 |

**为什么通知单独一行标"派生"**：待审批、失败 Run、失败任务、跳过计划都能从各自表里查出来。通知中心没有再存一份这些内容，只保存"哪条已读"。这样不会出现通知说失败、Run 实际已成功的分叉（ADR 0021）。

## 第 1 块：进页面先读三样东西

打开 `/agent`，先别急着发消息。页面加载时会同时取三样基础信息：

1. **会话列表**：`GET /agent/sessions?user_id=...`。这里的用户标识要和工作台其他页面一致；切换账号时页面会清空当前卡片，避免把 A 的消息显示在 B 的会话里。
2. **运行时能力**：`GET /runtime/capabilities`。返回 `protocol`、`agent_runtime_enabled`、`executor_kinds`（`workflow` 与 `agent`）和池的限额。如果 `agent_runtime_enabled=false`，Agent 执行没有启用，提交按钮不会亮。
3. **运行时状态**：`GET /runtime/status`。里面有 scheduler 与 worker 的心跳。页面只用 `heartbeats.scheduler.healthy` 判断"能不能提交新一轮"——进程存在不等于健康，心跳过期就不接受新 turn。

```python
# backend/app/api/routes/agent.py（提交前的门禁，精简）
settings = get_settings()
accept_new = False
if settings.agent_runtime_enabled:
    heartbeats = await heartbeat.read_status(
        session, stale_after_seconds=settings.agent_lease_seconds * 3,
    )
    accept_new = heartbeats["scheduler"]["healthy"]

run, created = await store.submit_turn(..., accept_new=accept_new)
```

这段是服务端门禁，不是前端把按钮藏起来就算数。直接调 API 也一样会被拒：scheduler 心跳不健康时返回 `503 Agent scheduler is unavailable`。这条规则防止把任务提交进一个没人消费的队列。

## 第 2 块：提交一轮，看消息与 Run 分开存在

在"发送消息"面板输入一段话并提交，会发生两件事：

- `POST /agent/sessions/{id}/runs` 在同一事务里写入一条用户消息和一个 `agent` 类型的 Run；
- 页面拿到 Run ID 后开始订阅事件流，Run 的状态从 `queued` 走到 `succeeded`。

消息和 Run 是两类事实：消息是会话内容，Run 是一次执行。一个会话可以有很多轮 Run，一轮 Run 可能产生多条消息。这个区别在第 41 课展开；现在只要记住"消息历史"面板读消息表，"实时事件"面板读 Run 事件。

两条事实源在 `backend/app/models/agent.py` 与 `backend/app/models/run.py` 里各有一张表，关键字段如下。

| 事实 | 表 | 关键字段 | 面板里怎么用 |
| --- | --- | --- | --- |
| 会话 | `agent_sessions` | `id`、`user_id`、`status`、`head_revision`、`runtime_generation` | 会话列表按 `user_id` 过滤；`runtime_generation` 换代后旧执行写不进 |
| 消息 | `agent_session_messages` | `session_id`、`message_seq`、`role`、`run_id`、`citations` | 消息历史按 `message_seq` 升序读，`message_seq` 是稳定游标 |
| Run | `agent_runs` | `executor_kind`、`session_id`、`status`、`fencing_token`、`event_seq` | 实时面板按 `event_seq` 订阅事件，终态从 `status` 读 |

一次提交在 `backend/app/runtime/agent/store.py` 的 `submit_turn()` 里被写成一个事务：先 `append_message()` 写用户消息，再建 `AgentRun`，最后写一条 `run.queued` 事件。所以刷新页面时消息和 Run 要么一起在，要么一起不在，不会出现"消息有了、Run 丢了"的分叉。

**先预测，再核对**：

| 要观察什么 | 预期 | 依据 |
| --- | --- | --- |
| 提交后刷新页面，消息还在吗 | 在，消息已落库 | `agent_sessions/{id}/messages` |
| 关掉网页时 Run 会停吗 | 不会，CLI 进程在后台跑，Run 状态在业务库 | ADR 0010/0019 |
| scheduler 心跳过期后再提交 | 503，不创建 Run | `accept_new` 服务端门禁 |
| 换一个 user_id 看同一会话 | 读不到，会话按用户隔离 | `agent_sessions.user_id` |

## 第 3 块：待审批为什么必须在页面处理

写工具（例如保存职业笔记）不是模型说了就算。`requires_confirmation` 的任务会进入 `waiting_confirmation`，页面"待审批"面板列出这些调用；点批准或拒绝，才走 `POST /agent/approvals/{run_id}/decision`。

这套闭环的细节在第 43 课展开。这里只建立直觉：**审批不是 UI 装饰，而是写工具能否执行的前提**。页面只是把数据库里的审批记录呈现出来，并让你做一个服务端会验证的决定。批准时还要校验 `digest`——同一个调用重放不会写第二遍（ADR 0013）。

`backend/app/models/agent.py` 里 `AgentApproval` 的关键字段能解释"待审批列表为什么不会凭空多出一条"：

| 字段 | 作用 | 工作台里的表现 |
| --- | --- | --- |
| `run_id` + `invocation_id` | 联合唯一（`uq_agent_approval_invocation`） | 同一轮同一工具调用只显示一条待审批 |
| `args_digest` | 规范化参数的 SHA256 | 批准时核对内容没被改过 |
| `status` | `pending`/`approved`/`denied`/`expired` | 决定这条审批是否还留在待审批列表 |
| `scope` | 工具需要的权限范围 | 让网关按角色收窄，页面按它解释风险 |

服务端门禁在 `backend/app/api/routes/agent.py` 的 `decide_approval()`：它调用 `store.decide_approval()`，重复点"批准"时若结果一致就幂等返回，结果冲突则 `409`。所以林澈连点两下不会生成第二条审批，也不会执行两次写工具。

## 第 4 块：通知、计划、任务树都是"现读"

工作台下半部分的计划、任务树和通知面板，读的是各自的事实表：

- **计划**面板列出 `agent_schedules`，能看到启用状态、`next_due` 和错过策略；
- **任务树**面板列出父任务与子任务，能看到预算、错误和取消/重跑按钮；
- **通知**面板从待审批、失败 Run、失败任务、跳过计划派生，只把"已读"存回后端。

**免打扰**是个前端偏好，存在浏览器本地：打开后不再弹 Windows 通知，但应用内列表照常更新。这是有意的——通知可能被错过，列表不该跟着消失。

点一条通知会加载对应 Run 到实时面板。之所以能这样做，是因为通知的 `fact_key` 指向真实 Run，而不是另存一份快照。

`backend/app/runtime/agent/inbox.py` 把通知从真实事实派生出来，页面只按 `fact_key` 做去重和跳转。常见来源与字段对应关系如下。

| 派生来源 | 事实表里的条件 | 页面里的用途 |
| --- | --- | --- |
| 待审批 | `agent_approvals.status = pending` | 提醒去处理写工具审批 |
| 失败 Run | `agent_runs.status IN (failed, interrupted, cancelled)` | 点击后用 `ref_id` 加载该 Run |
| 失败任务 | 任务表里的失败态 | 点击加载任务树 |
| 跳过计划 | occurrence 被跳过 | 提醒错过了一次计划触发 |

`fact_key` 是同一事实的稳定标识：同一条失败 Run 反复刷新不会产生新通知，只有已读回执单独落库（ADR 0021）。这正是"通知不是第二事实源"的具体含义。

## 第 5 块：实时事件订阅与轮询兜底

页面的 `watchRun()` 在提交后启动，走的是 SSE 流：

```typescript
// frontend/lib/api.ts（原文）
export async function streamRun(
  userId: string, id: string, after: number,
  signal: AbortSignal, onEvent: (event: RunEvent) => void,
) {
  const response = await scopedFetch(runPath(userId, id, "/stream"), {
    headers: {
      Accept: "text/event-stream", "Last-Event-ID": String(after),
    },
    signal, cache: "no-store",
  });
  if (!response.ok) throw await responseError(response);
  if (!response.body) throw new Error("任务进度响应缺少事件流。");
  await readRunEvents(response.body, (event) => onEvent(event as RunEvent));
}
```

两个细节值得记住。第一，`Last-Event-ID` 带的是 `after` 游标：断电或断线重连时从上次事件序号续看，不会从头重放也不会漏掉中间。`run_events` 的 `seq` 是持久的，这正是第 35 课讲过的"事件序号交给数据库"在页面上的用法。

第二，`AbortSignal.any([...])` 把用户取消和超时信号合并：切换 Run、关闭面板或超时都能中断订阅，不会留下挂起的连接。

`refresh()` 则是一次性把会话、审批、capabilities、status、消息、计划、通知一起拉取，用 `Promise.all` 并行：

```typescript
const [nextSessions, nextApprovals, nextCaps, nextStatus] = await Promise.all([
  listAgentSessions(id), listAgentApprovals(id),
  getRuntimeCapabilities(id), getRuntimeStatus(id),
]);
```

SSE 是主路径，轮询是兜底：网络不稳时流断了，`refresh()` 还能从数据库把当前状态读回来。两条路都指向同一份事实，不会分叉。

**先预测，再核对**：

| 要观察什么 | 预期 | 依据 |
| --- | --- | --- |
| 断网后重连事件流 | 从 `Last-Event-ID` 续看，不重复不漏 | 持久 `seq` + 游标 |
| 切换 Run | 旧订阅被 AbortSignal 中断 | `AbortSignal.any` |
| 刷新页面 | 会话/消息/审批都在 | 事实在业务库，不在页面内存 |
| 免打扰开关 | 影响 toast，不影响应用内通知列表 | `useSyncExternalStore` 读本地偏好 |

## 常见坑，提前绕开

| 现象 | 原因 | 怎么判断 |
| --- | --- | --- |
| 提交按钮是灰的 | `agent_runtime_enabled=false` 或 scheduler 心跳不健康 | 看 `/runtime/capabilities` 与 `/runtime/status` |
| 刷新后消息不见了 | 换了 user_id 或选错会话 | 会话按用户隔离，先核对当前用户标识 |
| 页面显示通知但 Run 查不到 | 通知来自跨用户数据，或该 Run 已被清理 | 用通知里的 `fact_key` 回查 Run ID |
| 批准后又出现同一待审批 | 用的是旧 Run 的 invocation | 检查 digest 与 invocation 是否新鲜 |
| 事件流断开后画面停住 | 只订阅了 SSE，没走轮询兜底 | 看 `page.tsx` 的 `poll`（每 2500ms `sync()`）是否在跑 |

## 这些面板在真实项目里落在哪

- 页面组件：`frontend/app/agent/page.tsx`；API 封装在 `frontend/lib/api.ts` 的 `createAgentSession`/`listAgentSessions`/`submitAgentRun`/`listApprovals` 等函数。
- 服务端路由：`backend/app/api/routes/agent.py`（会话/消息/审批/运行时）、`agent_multi.py`（会话/任务/计划/搜索）、`agent_inbox.py`（通知）、`agent_mcp.py`（连接器）、`agent_wake.py`（唤醒对账）。
- 设计基线：ADR 0019（最小工作台）、ADR 0021（通知派生）、ADR 0028（实时事件）、ADR 0001（进程边界与事实所有权）。

## 只改一个变量，再跑一次

前面建立的是"面板 ↔ API ↔ 事实"的静态对应。这一节只改一个变量，看工作台的门禁怎样随事实变化。变量选 `user_id` 和 scheduler 心跳——它们正好对应"刷新后消息还在吗"和"提交按钮为什么是灰的"两个高频疑问。

**固定输入**（合成，测试夹具已备好）：一个会话 `agent-user`，一段文本 `Docker 证据`，一个 `Idempotency-Key`。命令用仓库里现成的 API 测试：

```bash
cd D:/work/career/careerlens/backend
./.venv/Scripts/python.exe -m pytest tests/test_agent_api.py::test_session_turn_and_history tests/test_agent_api.py::test_unavailable_scheduler_rejects_new_turn_without_losing_idempotent_retry -q
```

macOS/Linux 把 `./.venv/Scripts/python.exe` 换成 `./.venv/bin/python`。这组测试用应用内测试客户端驱动真实路由与 SQLite 测试库，**不需要真实供应商密钥**，也不需要先把前端跑起来。第一次在本机跑若报依赖缺失，按第 11 课补 `backend/.venv` 的 dev 依赖（`pip install -e '.[dev]'`）。

**先预测，再核对**：

| 只改的变量 | 先写下你的预测 | 预期结果 | 源码依据 |
| --- | --- | --- | --- |
| 基线：`user_id=agent-user` 读自己会话 | 能读到 1 条消息 | 200，`[(user, "Docker 证据")]` | `test_agent_api.py::test_session_turn_and_history` |
| 改成 `user_id=someone-else` 读同一会话 | 读不到 | 404 | `store.get_session` 带 `user_id` 条件 |
| 删掉 scheduler 心跳行后再提交 | 不接受新一轮 | 503，且不新建 Run | `submit_turn` 的 `accept_new` 门禁 |
| 同一 Idempotency-Key 重放 | 返回原 Run，不重复 | 200，`id` 与首次相同 | `store.submit_turn` 的 `request_key` 唯一 |

核对时重点看两处断言：`response.status_code == 404` 证明会话按用户隔离；`new.status_code == 503` 配合 `len(history) == 1` 证明心跳不可用时拒绝新 turn、但幂等重放不重复写消息。

**为什么这两个变量值得改**：它们都不是前端能"藏起来"的开关——`user_id` 来自已校验的请求上下文，心跳来自业务库里的 `runtime_heartbeats`。改它们直接影响服务端判定，正好印证第 1 块说的"门禁在服务端，不在按钮"。命令列的是真实 pytest 节点；本机通过数受依赖与版本影响，属于机器验证项，换环境后要重新核对。

**失败恢复**：若 404/503 断言不符，先确认测试在 `backend/` 目录、用的是 `.venv` 解释器；再确认没有并行跑过同一测试库留下脏行。测试用独立夹具库，重跑即可恢复，不涉及真实账号数据。

## 换个输入检验一下

给你一个没在课文里出现过的新情形，先用自己的话作答，再展开答案。

**新情形**：林澈把页面停在 `/agent`，同事用另一个账号在同一台机器打开同一个会话链接（URL 里带着同一个 `session_id`）。同事能看到林澈的消息吗？如果这时 scheduler 心跳刚好过期，同事点"提交一轮"会得到什么？页面能不能靠"刷新"把消息变出来？

请先写下三条判断，再核对。

<details>
<summary>展开参考答案与推理</summary>

1. **同事看不到林澈的消息。** 消息历史走 `GET /agent/sessions/{id}/messages`，服务端 `read_messages` 带 `AgentMessage.user_id == user_id` 条件；会话本身走 `store.get_session(session, user_id, session_id)`，换用户查同一 `session_id` 返回 `None`，API 转 404。证据是 `test_agent_api.py::test_session_turn_and_history` 里 `someone-else` 读同一会话拿到 404。
2. **心跳过期时提交得到 503，不会新建 Run。** 页面按钮是否变灰只是提示，真正的门禁在 `submit_turn`：`accept_new = heartbeats["scheduler"]["healthy"]`，不健康时 `store.submit_turn` 抛 `AgentRuntimeUnavailable`，路由转 503。测试 `test_unavailable_scheduler_rejects_new_turn_without_losing_idempotent_retry` 用删心跳行的方式覆盖了这条。
3. **刷新变不出消息。** 消息只存在于业务库，`refresh()` 是从数据库现读。换用户后现读的结果是 404，不是"本地缓存里还有"。要恢复只能切回有权限的账号。

**容易混淆的说法**："页面是第二份事实源"——错。页面只是视图，关掉窗口不删除任何消息或审批。"刷新能修复权限问题"——错，刷新只会重新执行同一段带 `user_id` 的查询。"提交按钮灰了就是没权限"——错，按钮灰还可能是 scheduler 心跳不健康，和权限是两回事。

</details>

## 能证明什么 / 不能证明什么

把本课的结论按证据强度分三档，避免把"看起来对"当成"已验证"。

| 档位 | 本课能给出的东西 | 依据 |
| --- | --- | --- |
| 机器验证 | 会话按 `user_id` 隔离（换用户 404）；心跳不健康时新 turn 返回 503 且不新建 Run；幂等重放返回原 Run | `tests/test_agent_api.py` 的 `test_session_turn_and_history`、`test_unavailable_scheduler_rejects_new_turn_without_losing_idempotent_retry`；本机通过数随环境变化，换环境需重跑 |
| 源码规则推算 | `refresh()` 用 `Promise.all` 并行拉会话/审批/capabilities/status，再拉消息/计划/通知；`streamRun` 带 `Last-Event-ID` 游标；`AbortSignal.any` 合并取消与超时 | `frontend/app/agent/page.tsx`、`frontend/lib/api.ts` 的现读代码；这是阅读源码推出的行为，不是浏览器端的实测记录 |
| 真实用户 / 真实供应商未验证 | 真实桌面通知能否弹出、多设备同时登录的体验、真实调度器的心跳时序与故障恢复 | 这些依赖桌面宿主、真实账号体系和在线服务，本课没有采集真实用户数据，也没有连真实供应商；**未验证**，不要当作已验收 |

一句话记法：测试能证明"服务端门禁按事实判定"，源码能推算"页面怎样现读现显示"，而真实桌面通知与跨设备体验本课**未验证**。

## 下一步

下一课 [41 会话 Run 与三阶段结算](41-会话Run与三阶段结算.md) 拆开"消息"与"Run"：为什么 `acknowledged` 不等于成功，为什么还要 `settled` 和 `committed`，以及 capability 怎样把一次执行限定在指定用户、会话、Run 和代次里。
