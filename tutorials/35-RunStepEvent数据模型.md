# 35 · Run / Step / Event 数据模型：一次执行怎样被追踪

第 34 课知道 Run 是业务事实。这一课看一次执行怎样被拆成可追踪的单元：Run 是整体，Step 是阶段，Event 是过程事件。重点是 `event_seq`——它为什么必须是持久的，以及前端怎样用它断点续看。 [上一课：34 为什么需要 Run](34-为什么需要Run长任务不可靠.md) · 下一课：36 幂等

**对应版本**：按当前 `backend/app/models/run.py` 核对。
**对应源码**：`backend/app/models/run.py`、`backend/app/runtime/store.py`、`backend/app/api/routes/runs.py`。
**前置**：第 34 课的 `state/run_basics.json`。
**本篇产出**：`state/run_model.json`——三层关系与关键字段。

---

## 先把上一课的产出接上

```bash
python3 -c "
import sys; sys.path.insert(0, 'examples/tutorials')
from course.state import read
r = read('run_basics')
print('接上第 34 课：提交原子三件事 =', r['submit_atomically'])
"
```

## 第 1 块：三层关系

| 层 | 回答什么 | 关键字段 |
| --- | --- | --- |
| Run | 这次执行整体状态如何 | `status`、`fencing_token`、`attempts`、`event_seq` |
| Step | 执行到哪个阶段 | 步骤名、开始/结束、结果 |
| Event | 过程中发生了什么 | `seq`、`type`、`payload` |

Run 上的 `event_seq`（第 50 行）是事件计数器。每写一条事件就递增，保证序号连续、持久。

**为什么三层都要**：只看 Run 状态，你不知道卡在哪一步；只看 Event，你没有整体结论；Step 填补中间。三者一起构成可诊断的执行记录。

## 第 2 块：event_seq 为什么必须持久

第 02 课讲过 SSE 用持久序号。现在看它在数据层的实现：

- 事件写进 `run_events` 表，每条带 `seq`；
- Run 上的 `event_seq` 记录当前最大序号；
- 前端订阅时带 `Last-Event-ID`（上次看到的 seq），服务端从那之后推。

**如果序号只在内存里**：进程重启就归零，前端重连时不知道从哪续，要么从头重放、要么漏事件。持久 seq 让"续看"可靠。

**先预测，再核对**：

| 情形 | 预期 |
| --- | --- |
| 前端看到 seq=5 后断线 | 重连带 Last-Event-ID=5，从 6 续 |
| 服务重启 | seq 从库里读，不归零 |
| 重复事件 | 按 seq 去重 |

## 第 3 块：fencing_token 与租约字段

Run 上还有两个可靠性字段：

```python
fencing_token: Mapped[int]        # 防旧执行写回
lease_owner: Mapped[str | None]   # 哪个 Worker 持有
lease_until: Mapped[int | None]   # 租约到什么时候
```

以及约束：

```python
CheckConstraint("status <> 'running' OR (lease_owner IS NOT NULL AND lease_until IS NOT NULL)",
    name="ck_running_has_lease")
```

**running 状态必须有租约**——这是数据库层的硬约束。防止出现"状态是 running 却没人持有"的僵尸任务。第 37 课讲 Worker 怎样领取和续租。

## 第 4 块：attempts 与 max_attempts

```python
attempts: Mapped[int] = 0
max_attempts: Mapped[int] = 3
```

一次 Run 最多尝试 3 次。每次尝试对应一个 capability 的 `attempt`（第 41 课）——旧 attempt 的令牌在新 attempt 开始后失效，防止重试时旧执行"复活"。

## 第 5 块：查一次 Run 的三层

用 `GET /api/v1/runs/{id}` 或 SSE 流：

| 观察 | 从哪读 |
| --- | --- |
| 整体结论 | Run 的 status 与 result |
| 卡在哪步 | Step 列表 |
| 过程细节 | Event 列表（按 seq） |

## 能证明什么 / 不能证明什么

| 档位 | 本课能给出的东西 | 依据 |
| --- | --- | --- |
| 源码事实 | 三层字段、event_seq、租约约束、attempts | `models/run.py` |
| 你的推演 | 为什么序号要持久、为什么要租约 | 设计分析 |
| 未验证 | 真实断线重连、真实并发租约争用 | 未实测 |

## 本篇产物 → 被谁用

```bash
python3 -c "
import sys; sys.path.insert(0, 'examples/tutorials')
from course.state import write
write('run_model', {
  'layers': ['Run','Step','Event'],
  'cursor': 'event_seq (persistent)',
  'running_requires_lease': True,
  'max_attempts': 3
})
print('已写入 state/run_model.json')
"
```

下一课 [36 幂等：同键返回同任务](36-幂等同键返回同任务.md) 会验证 `(user_id, request_key)` 唯一约束怎样让重试不重复建 Run。

## 下一步

第 36 课用同一个 request_key 提交两次，看是否返回同一 Run；换键则新建。这是 agent_api 测试覆盖的真实行为。
