# 01 · 一张图看懂 CareerLens：谁跟谁说话，数据存在哪

林澈打开 CareerLens 的工作台，导入一段自述，等一会儿拿到岗位分析。他看到页面上写着"证据""画像""缺口""可重建索引"这些词，但不清楚它们分别是系统里的什么东西，也不确定结论存在了哪里。这一课先不写代码，只回答一个问题：**这个系统由哪几块组成，数据存在哪，谁跟谁说话。**

阅读约 14 分钟，动手约 8 分钟。学完你能画出一张四层结构图，说清两个存储的分工，并判断"索引坏了"和"业务数据坏了"哪个更严重。 [下一课：一条请求走完全链](02-一条请求走完全链.md)

**对应版本**：结构按当前仓库 `docs/architecture.md` 与 `frontend/app/architecture/page.tsx` 核对。
**对应源码**：`docs/architecture.md`、`frontend/app/architecture/page.tsx`。
**前置**：无。这是全书第一课。
**本篇产出**：`state/overview.json`——你自己填的一份"四层 + 两存储"对照表。

---

## 先看成品：系统长什么样

CareerLens 是一个**个人职业画像与求职决策应用**，不是自主执行的多智能体平台。它把你授权的材料变成可追溯的 Evidence，再分别服务于画像、岗位匹配、报告和对话。官网也有一页专门讲这件事：[系统设计](https://wenmo-yu.github.io/careerlens/#/architecture)。

<details>
<summary>看一眼系统设计页面</summary>

![CareerLens 系统设计页面：从证据、检索到报告与对话的分层结构](../docs/assets/architecture.jpg)

图上把系统分成四层。先记住这四个名字，下面逐层拆开：交互层（Next.js）、服务层（FastAPI + MCP）、决策层（Domain + LangGraph）、数据层（PostgreSQL + Qdrant）。

</details>

## 一张地图：四层 + 两个存储

| 层 | 它负责什么 | 代码入口 | 一句话记忆 |
| --- | --- | --- | --- |
| Web 交互 | 导入、画像、岗位、报告、对话、评测的页面 | `frontend/app/workspace/page.tsx` | 用户看到和点到的地方 |
| API 服务 | 请求校验、鉴权、HTTP 路由 | `backend/app/api/` | 门禁与入口，不装业务规则 |
| Domain 决策 | Evidence、画像修正、岗位分析、报告、隐私 | `backend/app/services/` | 真正干活的规则在这里 |
| Agent 对话 | 按意图分流到证据问答、岗位缺口、画像提示 | `backend/app/graph/career.py` | 有限分支，不是自由发挥 |
| Retrieval 检索 | 用户范围内的 Dense + Sparse 检索与本地降级 | `backend/app/retrieval/` | 找原文，不替你下结论 |
| Runtime 运行时 | Run/Step/Event、Worker 租约、幂等、SSE、索引补偿 | `backend/app/runtime/` | 让长任务可靠地跑完 |
| Persistence 存储 | 业务模型与向量索引 | `backend/app/models/`、`backend/migrations/` | 两个存储，一个真相源 |

<details>
<summary>一张图（文字版在下面）</summary>

```mermaid
%%{init: {"theme":"base","themeVariables":{"fontFamily":"system-ui, sans-serif","fontSize":"14px","lineColor":"#55746c","edgeLabelBackground":"#f4f8f6"},"flowchart":{"nodeSpacing":20,"rankSpacing":26,"curve":"basis"}}}%%
flowchart TB
    accTitle: CareerLens 四层结构与两个存储
    accDescr: 浏览器工作台经 FastAPI 与 MCP 调用共享业务服务，业务服务读写 PostgreSQL 与 Qdrant；LangGraph 走意图分流，Worker 执行后台 Run 并写回业务库，索引通过 outbox 从 Evidence 重建。
    W["Web 工作台<br/>Next.js"] --> API["API 服务<br/>FastAPI + MCP"]
    API --> D["Domain 决策<br/>services + LangGraph"]
    D --> PG[("PostgreSQL<br/>业务真相源")]
    D --> R["Retrieval 检索"]
    R --> Q[("Qdrant<br/>可重建索引")]
    PG --> RT["Runtime<br/>Run / Worker / SSE"]
    RT --> PG
    PG -. "outbox 重建" .-> Q
```

**文字版**：浏览器工作台把请求交给 FastAPI 和 MCP，两者共用同一套业务服务；业务服务读写 PostgreSQL（业务真相源）和 Qdrant（可重建的检索索引）；LangGraph 在对话里做意图分流；后台 Run 由 Worker 执行并写回业务库；索引通过 outbox 从 Evidence 重建。

</details>

## 第 1 块：两个存储，只有一个是真相源

这是整门课最重要的一条边界，先在这里立住，后面每一章都会回到它。

| 存储 | 存什么 | 坏了会怎样 | 能不能重建 |
| --- | --- | --- | --- |
| **PostgreSQL** | Evidence、画像、岗位分析、报告、Run/Event、会话、审批 | 业务事实丢失，系统无法工作 | **不能简单重建**——这是真相源 |
| **Qdrant** | 证据的向量索引（Dense + Sparse） | 检索结果为空或变差 | **能**——从 PostgreSQL 的 Evidence 通过 outbox 重建 |

`docs/architecture.md` 的原话是："PostgreSQL 是业务数据源，Qdrant 是可从 Evidence 重建的检索索引。" 这个分离带来两个性质：索引坏了能重建；业务数据只有一个真相来源，不会出现两份数据互相打架。

**先预测，再核对**：

| 要判断什么 | 先写下你的答案 | 核对 |
| --- | --- | --- |
| 删掉 Qdrant 集合，证据还在吗 | 在，Evidence 在 PostgreSQL | `docs/architecture.md` 数据与索引分离 |
| 删掉 PostgreSQL 的 Evidence，索引能自己补回来吗 | 不能，索引是从 Evidence 派生的 | outbox 方向是 PG → Qdrant，不是反向 |
| 岗位分析的结论存在哪 | 业务库，不是页面内存、不是向量库 | `backend/app/models/job_analysis.py` |

## 第 2 块：四条信任边界

系统架构页把边界写成四条，它们决定了后面很多课的设计：

1. **按用户隔离**：检索用 `user_id` 过滤，HTTP 与 MCP 令牌限制资源归属与 scope。
2. **变更要人工确认**：长期画像的修正先生成草案，用户批准后才写入，对话不直接改长期画像。
3. **数据可带走也可删除**：提供数据导出、单条 Evidence 删除、账号清理与审计。
4. **诚实标注基线**：默认 Hash Embedding 与 Demo Provider 是为了可复现；合成评测不等于真实业务准确率。

第 4 条会反复出现：这门课里"机器验证通过"和"真人/真实模型已验收"是两回事，教程不会混着说。

## 只改一个变量，再跑一次

这一课没有服务调用，只做一个"换视角"的小实验：把系统图换成从数据流动方向看，而不是从技术分层看。

**固定输入**：上面那张四层图。
**只改的变量**：观察角度——从"哪层调哪层"改成"一条结论从哪来"。

| 观察角度 | 你看到的东西 | 说明 |
| --- | --- | --- |
| 分层视角 | Web → API → Domain → Storage | 适合理解代码放在哪 |
| 数据流视角 | 授权材料 → Evidence → 画像/检索 → 结论 | 适合理解"结论能追回原文" |

两种视角都对，但不能混：说"结论存在 Qdrant"就是把分层和存储搞混了。

## 能证明什么 / 不能证明什么

| 档位 | 本课能给出的东西 | 依据 |
| --- | --- | --- |
| 源码与文档事实 | 四层结构、两个存储分工、四条信任边界 | `docs/architecture.md`、架构页源码 |
| 你的推演 | 索引可重建、业务数据不可简单重建 | 从 outbox 方向推导，不是本机实测 |
| 未验证 | 真实部署形态、真实模型质量、真人是否看得懂这张图 | 本课没有连服务、没有真人试学，**未验证** |

## 本篇产物 → 被谁用

把你的四层对照表写入 `state/overview.json`：

```bash
python3 -c "
import sys; sys.path.insert(0, 'examples/tutorials')
from course.state import write
write('overview', {
  'layers': ['Web', 'API', 'Domain+Agent', 'Persistence'],
  'truth_source': 'PostgreSQL',
  'rebuildable_index': 'Qdrant',
  'boundaries': ['user isolation','manual confirmation','export & delete','honest baseline']
})
print('已写入 state/overview.json')
"
```

下一课 [02 一条请求走完全链](02-一条请求走完全链.md) 会读这份 overview，把静态的四层图变成"一条请求实际经过哪些步骤"。

## 下一步

第 02 课沿一条真实请求——上传自述到拿到结果——走一遍全链，标出每一步的 HTTP 方法、写入的表和事件。你会第一次看到"为什么要有 outbox"和"为什么 SSE 用持久序号"。
