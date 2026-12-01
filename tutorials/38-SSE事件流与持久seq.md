# 38 · SSE 事件流与持久 seq：断线了怎么续看

第 35 课知道 event_seq 是持久游标。这一课看它接到前端后怎样工作：服务端用 `Last-Event-ID` 续看，客户端用 `AbortSignal` 中断订阅，并用轮询兜底。你会在自己的项目里接一次 SSE，验证"断线重连不重复不漏"。 [上一课：37 Worker 租约与 fencing](37-Worker租约与fencing.md) · 下一课：39 写工具审批账本

**对应版本**：按当前 `backend/app/api/routes/runs.py` 与 `frontend/lib/api.ts` 核对。
**对应源码**：`backend/app/api/routes/runs.py`、`frontend/lib/api.ts::streamRun`、`backend/app/runtime/store.py::append_event`。
**前置**：第 37 课的 `state/lease.json`。
**本篇产出**：`state/sse.json`——SSE 订阅与续看的记录。

---

## 先把上一课的产出接上

```bash
python3 -c "
import sys; sys.path.insert(0, 'examples/tutorials')
from course.state import read
l = read('lease')
print('接上第 37 课：fencing 拒绝旧执行 =', l['fencing_rejects_stale'])
"
```

## 第 1 块：服务端——按 seq 推事件

`runs.py` 的 stream 端点（`GET /runs/{id}/stream`）做一件事：从客户端给的 `Last-Event-ID` 开始，把该 Run 之后的新事件按 `seq` 推给客户端。

事件存 `run_events` 表，每条带 `seq`。`append_event`（`store.py` 第 150 行）写事件时用 `generation=run.fencing_token`——事件也带代次，旧执行的事件能被识别。

**为什么不用 WebSocket**：SSE 是单向流（服务端→客户端），正好够用；浏览器原生支持重连与 Last-Event-ID；比 WebSocket 简单，不需要双向通道。项目选它是因为"进度推送"是单向需求。

## 第 2 块：客户端——游标、中断、兜底

`frontend/lib/api.ts::streamRun` 的核心：

```typescript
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
  ...
  await readRunEvents(response.body, (event) => onEvent(event as RunEvent));
}
```

三个细节：

1. **`after` 游标**：`Last-Event-ID` 带上次看到的 seq，续看不重不漏；
2. **`AbortSignal`**：切换 Run、关闭面板、超时都能中断订阅，不留挂起连接（页面用 `AbortSignal.any([...])` 合并多个信号）；
3. **轮询兜底**：SSE 断了，`refresh()` 还能从数据库把状态读回来。

**先预测，再核对**：

| 情形 | 预期 | 依据 |
| --- | --- | --- |
| 看到 seq=5 后断线 | 重连带 Last-Event-ID=5，从 6 续 | 持久 seq |
| 切换 Run | 旧订阅被 AbortSignal 中断 | AbortSignal.any |
| SSE 一直断 | 轮询仍能刷新状态 | refresh() 现读业务库 |

## 第 3 块：两条路指向同一份事实

SSE 推的是事件，轮询读的是业务库。它们看起来是两条数据通道，但都指向同一份事实——事件是业务库里的 `run_events`，轮询读的 Run 状态也在业务库。所以不会出现"SSE 说成功、轮询说失败"的分叉。

这是第 01 课"单一事实源"原则在实时层的延伸：可以有多个读取路径，但不能有多份事实。

<details>
<summary>一张图（SSE 主路 + 轮询兜底）</summary>

```mermaid
%%{init: {"theme":"base","themeVariables":{"fontFamily":"system-ui, sans-serif","fontSize":"14px","lineColor":"#55746c","edgeLabelBackground":"#f4f8f6"},"flowchart":{"nodeSpacing":20,"rankSpacing":26,"curve":"basis"}}}%%
flowchart TB
    accTitle: SSE 主路与轮询兜底都读同一事实源
    accDescr: 业务库里的 run_events 与 Run 状态是唯一事实；SSE 按 Last-Event-ID 推事件给页面，断了则由 refresh 轮询从业务库现读，两条路都指向同一份事实。
    DB[("业务库<br/>run_events + runs")]
    DB -->|"Last-Event-ID 续看"| SSE["SSE 流"]
    DB -->|"现读"| POLL["refresh 轮询"]
    SSE --> UI["页面"]
    POLL --> UI
    UI -. "断线" .-> POLL
```

**文字版**：SSE 和轮询都从业务库读，只是读取方式不同；断线时轮询兜底，不会分叉。

</details>

## 第 4 块：只改一个变量

**只改的变量**：`Last-Event-ID` 的值。

| 值 | 结果 |
| --- | --- |
| 0（从头） | 重放所有事件 |
| 5（续看） | 只推 seq>5 的 |
| 很大的数 | 无新事件，流保持打开等新的 |

这说明游标的作用：控制从哪看，而不是控制看什么内容。

## 第 5 块：诚实边界

- `streamRun` 代码是源码事实；
- 真实断网重连体验、真实浏览器的 SSE 行为，本课没有真人/真机验证；
- "轮询兜底"是代码里的设计，不等于实测过每一种网络故障。

## 能证明什么 / 不能证明什么

| 档位 | 本课能给出的东西 | 依据 |
| --- | --- | --- |
| 源码事实 | stream 端点、Last-Event-ID、AbortSignal、轮询 | `runs.py`、`api.ts` |
| 你的推演 | 为什么两条路不分叉 | 单一事实源原则 |
| 未验证 | 真实网络故障下的体验 | 未实测 |

## 本篇产物 → 被谁用

```bash
python3 -c "
import sys; sys.path.insert(0, 'examples/tutorials')
from course.state import write
write('sse', {
  'cursor': 'Last-Event-ID = event seq',
  'abort': 'AbortSignal.any merges cancel + timeout',
  'fallback': 'refresh polls business DB',
  'single_fact_source': True
})
print('已写入 state/sse.json')
"
```

下一课 [39 写工具审批与幂等账本](39-写工具审批与幂等账本.md) 会讲写工具为什么必须审批：`AgentApproval` 与 `AgentToolLedger` 两张表怎样保证"批准一次只写一次"。

## 下一步

第 39 课拆账本：`(run_id, invocation_id)` 唯一、`args_digest` 防参数被改、重复批准幂等返回、冲突返回 409。
