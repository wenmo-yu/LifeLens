# 40 · 三阶段结算：ACK 不算成功，业务库才是事实

第 39 课讲完写工具的审批。这一课讲一个容易误解的边界：CLI 视角的 `run.settled` 事件**不等于**业务库已提交。契约里专门写了这句话："run.settled 事件是 CLI 视角的结算信号，不等于业务库已提交；业务事实以 FastAPI 事务为准。" 这一课把结算链讲清楚。 [上一课：39 写工具审批](39-写工具审批与幂等账本.md) · 下一课：41 capability 五元组

**对应版本**：按当前 `contracts/runtime-jsonl-v1.methods.json` 核对。
**对应源码**：`contracts/runtime-jsonl-v1.methods.json`、`backend/app/runtime/agent/cli.py`、`backend/app/runtime/worker.py`。
**前置**：第 39 课的 `state/approval.json`。
**本篇产出**：`state/settlement.json`——三阶段与事实归属。

---

## 先把上一课的产出接上

```bash
python3 -c "
import sys; sys.path.insert(0, 'examples/tutorials')
from course.state import read
a = read('approval')
print('接上第 39 课：账本键 =', a['key'])
"
```

## 第 1 块：为什么 ACK 不算成功

一次 Agent 轮次涉及两个进程边界：CLI（每会话独立进程）和 FastAPI（业务库唯一事实源）。CLI 说"我收到了、我要结算了"，只是它自己的视角——它没有业务库事务的最终话语权。

契约里的三阶段（以当前契约定义为准）：

| 阶段 | 含义 | 谁的事实 |
| --- | --- | --- |
| ACK | CLI 确认收到任务 | CLI 视角，不算成功 |
| SETTLED | CLI 视角结算完成 | 仍不是业务提交 |
| COMMITTED | FastAPI 事务提交 | **业务事实** |

契约原文（第 308 行）：

> run.settled 事件是 CLI 视角的结算信号，不等于业务库已提交；业务事实以 FastAPI 事务为准。

**为什么这样设计**：CLI 进程是每会话独立的，可能崩溃、被杀、重启。它说的话不能当最终事实。只有写进业务库、经过事务提交的结果才算数。这和整个 V4 架构"进程边界按状态权威划分"一致（ADR 0001）。

## 第 2 块：三阶段怎样配合

<details>
<summary>一张图（三阶段与进程边界）</summary>

```mermaid
%%{init: {"theme":"base","themeVariables":{"fontFamily":"system-ui, sans-serif","fontSize":"14px","lineColor":"#55746c","edgeLabelBackground":"#f4f8f6"},"flowchart":{"nodeSpacing":20,"rankSpacing":26,"curve":"basis"}}}%%
flowchart TB
    accTitle: ACK、SETTLED、COMMITTED 三阶段与事实归属
    accDescr: CLI 收到任务发 ACK，执行后发 run.settled 表示 CLI 视角结算完成；最终业务事实由 FastAPI 事务提交写进业务库，前两阶段都不是最终事实。
    S["调度器提交"] --> ACK["CLI: ACK 收到"]
    ACK --> EX["CLI 执行模型/工具"]
    EX --> SET["CLI: run.settled"]
    SET --> API["FastAPI 事务提交"]
    API --> COM["COMMITTED<br/>业务事实"]
    ACK -. "CLI 视角" .-> V1["不是成功"]
    SET -. "CLI 视角" .-> V2["不是业务提交"]
```

**文字版**：前两阶段是 CLI 进程自己的信号，第三阶段 FastAPI 事务提交才是业务事实——CLI 崩溃不影响已提交的事实，重启也不会把 SETTLED 误当成功。

</details>

## 第 3 块：这对用户意味着什么

页面显示 Run 成功，读的是业务库的 `status`（COMMITTED），不是 CLI 发的 settled 事件。所以：

- CLI 崩了但业务库没提交 → 页面不会显示成功，任务会被重试；
- CLI 说 settled 但事务提交失败 → 仍然不算成功；
- 反过来，业务库已提交 → 就算 CLI 进程没了，结果也在。

**先预测，再核对**：

| 情形 | 页面显示什么 | 为什么 |
| --- | --- | --- |
| CLI 发了 settled，事务未提交 | 不算成功 | settled 是 CLI 视角 |
| 事务提交，CLI 已退出 | 成功 | 业务事实在库里 |
| CLI 崩溃 | 重试或失败态 | 由业务库状态机决定 |

## 第 4 块：和结算相关的两个字段

- `run.fencing_token`（第 37 课）：旧代次的执行写不回来；
- `capability.attempt`（下一课）：旧 attempt 的令牌在新 attempt 后失效。

两者一起保证：结算时写库的是"当前合法执行者"，不是某个迟到的旧进程。

## 第 5 块：只改一个变量

**只改的变量**：把"以 settled 事件判断成功"改成"以业务库 status 判断"。

| 判断依据 | 后果 |
| --- | --- |
| settled 事件 | 可能误报成功（事务没提交） |
| 业务库 status | 准确，但要多一次查询 |

项目选后者——准确性优先。

## 第 6 块：诚实边界

- 三阶段语义是契约定义与源码事实；
- 真实 CLI 崩溃/恢复的端到端表现，本课没做真机验收；
- 这是架构级设计，不是"跑一次就能看到"的演示。

## 能证明什么 / 不能证明什么

| 档位 | 本课能给出的东西 | 依据 |
| --- | --- | --- |
| 契约事实 | settled ≠ 业务提交、业务事实以 FastAPI 为准 | `runtime-jsonl-v1.methods.json` |
| 源码事实 | CLI 与 worker 的分工 | `cli.py`、`worker.py` |
| 未验证 | 真实 CLI 崩溃恢复、真实进程边界行为 | 未实测 |

## 本篇产物 → 被谁用

```bash
python3 -c "
import sys; sys.path.insert(0, 'examples/tutorials')
from course.state import write
write('settlement', {
  'stages': ['ACK','SETTLED','COMMITTED'],
  'truth': 'FastAPI transaction',
  'settled_is_not_commit': True,
  'page_reads': 'business库 status'
})
print('已写入 state/settlement.json')
"
```

下一课 [41 capability 五元组与里程碑 M5](41-capability五元组与里程碑M5.md) 会把五元组怎样锁死一次执行讲清，并验收第六编。

## 下一步

第 41 课拆 `capability.py`：user_id/session_id/run_id/attempt/runtime_generation 怎样组成 HMAC 令牌，网关怎样校验，篡改/过期/换代为什么都被拒。
