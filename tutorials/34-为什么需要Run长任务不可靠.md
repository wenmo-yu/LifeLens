# 34 · 为什么需要 Run：同步请求为什么不够

第 33 课的助手能干活了，但如果一次分析要解析文档、检索、生成报告，可能要几十秒。同步请求会让页面卡住，网络一断就前功尽弃。这一课讲 Run 存在的理由——把"工作登记成业务事实"，让长任务可追踪、可恢复、可重放。 [上一课：33 里程碑 M4](33-里程碑M4能干活的Agent.md) · 下一课：35 Run/Step/Event 数据模型

**对应版本**：按当前 `backend/app/models/run.py` 与 `api/routes/runs.py` 核对。
**对应源码**：`backend/app/models/run.py`、`backend/app/api/routes/runs.py`、`backend/app/runtime/worker.py`。
**前置**：M4 Agent + 本机服务。
**本篇产出**：`state/run_basics.json`——同步 vs 后台的对照。

---

## 先把上一课的产出接上

```bash
python3 -c "
import sys; sys.path.insert(0, 'examples/tutorials')
from course.state import read
c = read('checks')
assert c['M4']['done'], '请先完成 M4'
print('接上 M4：Agent 就位，开始补可靠性')
"
```

## 第 1 块：同步请求的两个问题

假设分析接口是同步的，用户点"分析"后浏览器一直等：

1. **卡住**：几十秒无响应，用户以为死了；
2. **脆弱**：网络一断、页面一关，请求中断，工作白做（服务端可能还在跑，但用户拿不到结果）。

Run 的做法是：把这次工作**先登记成一条记录**（含 `request_key`），立刻返回 Run ID；真正的工作由 Worker 在后台做；结果写回同一个 Run。用户用 Run ID 随时查进度。

**先预测，再核对**：

| 问题 | 同步 | 用 Run |
| --- | --- | --- |
| 用户等多久 | 全程等 | 拿到 ID 就返回 |
| 关掉页面 | 可能丢结果 | Run 在库里，重开能查 |
| 网络中断 | 请求失败 | 后台继续，页面重连看进度 |

## 第 2 块：Run 是业务事实，不是队列消息

一个常见误解：Run 是消息队列里的临时任务。不是。系统里 Run 是一张**业务表**（`agent_runs` / `run`），带完整字段：

```python
class AgentRun(Base):
    executor_kind: ...      # workflow 或 agent
    request_key: ...        # 幂等键
    status: ...             # queued/running/succeeded/...
    fencing_token: ...      # 防旧执行写回
    attempts: ...           # 尝试次数
    lease_owner/lease_until # Worker 租约
    event_seq: ...          # 事件序号
```

它同时充当：任务登记、状态机、幂等锚点、事件游标。Worker 从这张表里"领"Run（`lease`），不是从临时队列里消费。

**为什么这样设计**：队列消息消费完就没了，出问题难追溯；业务表留痕，任何一次执行都能查、能重放、能审计。这和"事实在业务库"的总原则一致。

## 第 3 块：两条执行路径

`executor_kind` 有两个值（`ck_run_executor_kind` 约束）：

| 值 | 含义 | 执行者 |
| --- | --- | --- |
| `workflow` | 领域工作流（证据导入、岗位分析等） | Worker |
| `agent` | Agent 会话轮次 | 独立 CLI 进程 + daemon 调度 |

第 02 课讲过"岗位分析默认同步 API 不走 Worker"——那是指 `POST /jobs/analyze` 这条同步端点；而工作台里提交的分析走 Run + Worker。两条路并存，教程要分清。

<details>
<summary>一张图（同步 vs Run 两条路）</summary>

```mermaid
%%{init: {"theme":"base","themeVariables":{"fontFamily":"system-ui, sans-serif","fontSize":"14px","lineColor":"#55746c","edgeLabelBackground":"#f4f8f6"},"flowchart":{"nodeSpacing":20,"rankSpacing":26,"curve":"basis"}}}%%
flowchart TB
    accTitle: 同步请求与 Run 后台执行两条路
    accDescr: 同步接口当场计算并返回结果，适合短任务；工作台提交长任务时先写 Run 返回 ID，Worker 从业务库领租约执行并写回，用户用 SSE 看进度。
    U["用户请求"] --> Q{"任务长短"}
    Q -->|短| S["同步 API<br/>当场返回"]
    Q -->|长| R["写 Run + request_key"]
    R --> ID["返回 Run ID"]
    R --> W["Worker 领租约"]
    W --> EX["执行 + 写回 Run"]
    EX --> SSE["SSE 进度"]
    ID --> SSE
```

**文字版**：短任务同步返回；长任务登记 Run、返回 ID、Worker 后台执行、SSE 推进度——两条路适合不同场景。

</details>

## 第 4 块：先提交、后执行的语义

`submit_turn`（`store.py` 第 165 行）在一个事务里做三件事：

1. `append_message()` 写用户消息；
2. 建 `AgentRun`；
3. 写一条 `run.queued` 事件。

事务保证"消息和 Run 要么一起在、要么一起不在"。这就是第 02 课讲的"不会出现消息有了、Run 丢了"。

`request_key` 的唯一约束 `(user_id, request_key)`（`uq_run_user_request_key`）让同一个请求重放不会建第二条 Run——第 36 课展开。

## 第 5 块：诚实边界

- Run 让长任务**可追踪、可恢复**，但不等于"一定能成功"——失败、重试、超时都是正常状态；
- 本课的对照是源码与设计分析，真实并发和故障恢复的实测在第 36-37 课。

## 能证明什么 / 不能证明什么

| 档位 | 本课能给出的东西 | 依据 |
| --- | --- | --- |
| 源码事实 | Run 字段、两条 executor_kind、提交事务 | `models/run.py`、`store.py` |
| 你的推演 | 为什么 Run 比同步请求可靠 | 设计分析 |
| 未验证 | 真实长任务耗时、真实故障恢复率 | 未做实测 |

## 本篇产物 → 被谁用

```bash
python3 -c "
import sys; sys.path.insert(0, 'examples/tutorials')
from course.state import write
write('run_basics', {
  'run_is_business_fact': True,
  'executor_kinds': ['workflow','agent'],
  'submit_atomically': ['message','run','queued_event'],
  'idempotency_key': ['user_id','request_key']
})
print('已写入 state/run_basics.json')
"
```

下一课 [35 Run/Step/Event 数据模型](35-RunStepEvent数据模型.md) 会把一次执行拆成可追踪的单元，看 event_seq 为什么是持久游标。

## 下一步

第 35 课拆 Run / Step / Event 三层：一次执行怎样记录进度、事件怎样按序号存、为什么 SSE 用持久序号而不是内存计数。
