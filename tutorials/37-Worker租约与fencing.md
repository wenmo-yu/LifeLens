# 37 · Worker 租约与 fencing：两个 Worker 抢同一任务怎么办

第 36 课解决了"重复提交"。这一课解决"重复执行"：如果一个 Worker 卡住，租约过期后另一个 Worker 接手，旧 Worker 醒来还想写结果——系统必须拒绝它。`lease_owner` / `lease_until` / `fencing_token` 三件套就是干这个的。 [上一课：36 幂等](36-幂等同键返回同任务.md) · 下一课：38 SSE 事件流

**对应版本**：按当前 `backend/app/runtime/store.py::claim_next` 与 `worker.py::keep_lease` 核对。
**对应源码**：`backend/app/runtime/store.py`、`backend/app/runtime/worker.py`、`backend/app/models/run.py`。
**前置**：第 36 课的 `state/idempotency.json`。
**本篇产出**：`state/lease.json`——租约与 fencing 的对照。

---

## 先把上一课的产出接上

```bash
python3 -c "
import sys; sys.path.insert(0, 'examples/tutorials')
from course.state import read
i = read('idempotency')
print('接上第 36 课：门禁顺序 =', i['check_before_gate'])
"
```

## 第 1 块：领取 Run 就是拿租约

`store.py::claim_next`（第 287 行）找可领取的 Run：

```python
where(
    AgentRun.lease_owner.is_(None),
    AgentRun.status == "queued",
    or_(AgentRun.lease_until.is_(None), AgentRun.lease_until <= now),
)
.order_by(AgentRun.lease_until)
```

领到后（`claim_next` 第 336-341 行）：

```python
run.fencing_token += 1
run.lease_owner = owner
run.lease_until = now_seconds() + settings.run_lease_seconds
return Claim(run.id, ..., run.fencing_token, ...)
```

三件事一起发生：**fencing token 递增、写入 owner、设定到期时间**。token 随每次领取递增，是判断"谁是当前合法执行者"的凭据。

## 第 2 块：续租——长任务不能让租约过期

`worker.py::keep_lease`（第 51 行）起一个后台任务定期续租：

```python
lease_seconds = get_settings().run_lease_seconds
interval = min(2, lease_seconds / 3)
...
if loop.time() - renewed >= lease_seconds - interval:
    await renew_lease(...)
```

每 2 秒（或租约期的 1/3）检查一次，快到期就续。这样正常运行的长任务不会因超时被别人抢走。

**注意**：租约过期不是"任务失败"，是"原执行者失联"的判定。如果原 Worker 还在正常跑，续租会一直续下去。

## 第 3 块：fencing——拒绝旧执行写回

关键场景：Worker A 持有 token=3，卡住了，租约过期。Worker B 领取，token 递增到 4。这时 A 醒来，拿着 token=3 想写结果。

系统在写事件/结算时检查 token：只有 `claim.fencing_token == run.fencing_token` 才允许写。A 的 3 ≠ 当前的 4，被拒。

`store.py` 里 `append_event`（第 150 行）用 `generation=run.fencing_token`，以及 `interrupt` / `release_lease`（第 275、346 行）都递增 token——确保旧代次的执行写不进来。

<details>
<summary>一张图（租约接管与 fencing）</summary>

```mermaid
%%{init: {"theme":"base","themeVariables":{"fontFamily":"system-ui, sans-serif","fontSize":"14px","lineColor":"#55746c","edgeLabelBackground":"#f4f8f6"},"flowchart":{"nodeSpacing":20,"rankSpacing":26,"curve":"basis"}}}%%
flowchart TB
    accTitle: 租约过期接管与 fencing token 拒绝旧执行
    accDescr: Worker A 领 Run 得 token=3 并续租，卡住后租约过期被标记中断，Worker B 领取后 token 递增为 4；A 醒来持 token=3 写回时被系统拒绝。
    A["Worker A 领取<br/>token=3, lease"] --> K["正常续租"]
    K --> S["A 卡住，租约到期"]
    S --> I["interrupt: lease_expired<br/>token 递增"]
    I --> B["Worker B 领取<br/>token=4"]
    B --> W["B 合法执行"]
    S -. "A 醒来" .-> OLD["A 持 token=3 写回"]
    OLD --> REJ["拒绝：token 不匹配"]
```

**文字版**：A 拿 token=3 并续租；卡住后租约过期，系统标记中断；B 领取 token=4 合法执行；A 醒来持旧 token 写回被拒。

</details>

## 第 4 块：数据库层约束兜底

`ck_running_has_lease` 约束（第 35 课讲过）保证 running 状态必须有租约。加上 fencing token，两层保护：

| 保护 | 防什么 |
| --- | --- |
| 租约 + 续租 | 正常任务不被误抢 |
| 租约过期 + 接管 | 卡死任务能被救活 |
| fencing token | 旧执行不能写回 |
| DB 约束 | 不允许无租约的 running |

**先预测，再核对**：

| 情形 | 预期 |
| --- | --- |
| A 正常续租 | 不会被 B 抢 |
| A 卡住，租约过期 | B 接管 |
| A 醒来写结果 | 被 fencing 拒绝 |
| 手动删掉租约但状态还是 running | DB 约束拒绝这种状态 |

## 第 5 块：只改一个变量

**只改的变量**：`run_lease_seconds` 设置得非常短（比如 1 秒）。

| 配置 | 后果 |
| --- | --- |
| 正常租约（如 30s） | 续租跟得上，任务稳定 |
| 过短租约 | 续租来不及，任务频繁被误判失联、反复接管 |

这解释了为什么续租间隔是 `min(2, lease_seconds/3)`——留足余量。

## 第 6 块：诚实边界

- 租约与 fencing 是**机制**，源码与测试证明它们按设计工作；
- 真实分布式环境下的时钟偏差、网络分区下的表现，本课没有真实验证；
- 这是单机/同进程多 Worker 项目的实现，不等于经过大规模分布式验证。

## 能证明什么 / 不能证明什么

| 档位 | 本课能给出的东西 | 依据 |
| --- | --- | --- |
| 源码事实 | 领取、续租、fencing 递增、DB 约束 | `store.py`、`worker.py`、`models/run.py` |
| 你的推演 | 为什么 token 能防旧执行 | 设计分析 |
| 未验证 | 真实网络分区、时钟偏差、大规模并发 | 未实测 |

## 本篇产物 → 被谁用

```bash
python3 -c "
import sys; sys.path.insert(0, 'examples/tutorials')
from course.state import write
write('lease', {
  'claim_sets': ['fencing_token++','lease_owner','lease_until'],
  'renew': 'min(2s, lease/3)',
  'fencing_rejects_stale': True,
  'db_constraint': 'ck_running_has_lease'
})
print('已写入 state/lease.json')
"
```

下一课 [38 SSE 事件流与持久 seq](38-SSE事件流与持久seq.md) 会把第 35 课的 event_seq 接到前端——断线怎样续看、AbortSignal 怎样中断订阅。

## 下一步

第 38 课拆 `api/routes/runs.py` 的 stream 端点与 `frontend/lib/api.ts::streamRun`：Last-Event-ID 游标、AbortSignal.any、轮询兜底。
