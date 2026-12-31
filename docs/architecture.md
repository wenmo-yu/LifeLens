# 系统架构与设计取舍

LifeLens 把手写记录、对话导入、目标与实际投入连成一条可回查的链路：**记录与导入 → 证据确认 → 可用时间与计划 → 实际投入 → 复盘与导出**。Web 与 Windows 桌面共享业务 API；应用同时提供同步问答、结构化后台任务与持久 Agent 三条执行路径，默认本地可用，外部模型调用按次预览授权。

## 组件视图

```mermaid
flowchart LR
  Browser[Next.js Web 工作台] --> API[FastAPI]
  MCPClient[MCP 客户端] --> MCP[MCP Server]
  API --> Services[共享业务服务]
  MCP --> Services
  Services --> PG[(PostgreSQL<br/>记录、陈述、计划、复盘、Run/Event)]
  Services --> R[检索服务]
  R --> Q[(Qdrant<br/>可重建索引)]
  API -->|写入 Run| PG
  PG -->|领取 Run| WK[Worker + Coordinator]
  WK --> Services
  WK --> PG
  WK -->|outbox| Q
  PG -->|Run/Event| API
  API -.->|SSE| Browser
  Browser -->|聊天| Graph[LangGraph Copilot]
  Graph --> R
  Graph --> Provider[Demo / API / 本地兼容模型]
  API -->|读写会话消息| PG
  WK -. 清理旧版快照 .-> CP[(历史 PostgreSQL Checkpoint)]
  Scraper[Prometheus / Grafana] -.->|GET /metrics| API
```

| 层 | 职责 | 代码入口 |
| --- | --- | --- |
| Web | 记录、导入、档案、本周可用时间、实际投入、复盘导出与个人助手 | [`frontend/app/`](../frontend/app/) · [`frontend/app/home/page.tsx`](../frontend/app/home/page.tsx) |
| API | 请求校验、鉴权、响应与 HTTP 路由 | [`backend/app/api/`](../backend/app/api/) |
| Domain Services | 证据口径、个人陈述与依赖、每周时间记录、规划、复盘、授权与隐私 | [`backend/app/services/`](../backend/app/services/) |
| Agent | 按意图分流：证据解释、范围守卫、画像引导、检索回答 | [`backend/app/graph/career.py`](../backend/app/graph/career.py) |
| Retrieval | 用户范围内的 Dense + Sparse 检索与本地降级 | [`backend/app/retrieval/`](../backend/app/retrieval/) |
| Runtime | Run/Step/Event、Worker 租约、幂等、SSE 与索引补偿 | [`backend/app/runtime/`](../backend/app/runtime/)、[`backend/app/api/routes/runs.py`](../backend/app/api/routes/runs.py) |
| Persistence | SQLAlchemy 模型、Alembic 迁移、Qdrant 索引 | [`backend/app/models/`](../backend/app/models/)、[`backend/migrations/`](../backend/migrations/) |
| MCP | 共享业务服务的工具、资源和提示模板 | [`backend/app/mcp/server.py`](../backend/app/mcp/server.py) |
| Observability | `GET /metrics` 的请求计数、延迟直方图与并发数；OpenTelemetry 追踪按需启用 | [`backend/app/observability/prometheus.py`](../backend/app/observability/prometheus.py)、[`backend/app/observability/tracing.py`](../backend/app/observability/tracing.py) |

个人工作台的核心业务路由集中在 `backend/app/api/routes/personal_*.py`、`chat_archive.py` 与 `intelligence.py`：`/personal/records`、`/personal/weeks`、`/personal/profile`、`/personal/insights`、`/personal/reviews`、`/personal/claims`、`/personal/goals`、`/personal/decisions` 与 `/personal/artifacts`。继承来的职业工作区（证据、岗位分析、报告、学习计划）继续共用同一套鉴权、检索与运行时，入口见[画像、推荐与自陈探索](profile-and-recommendations.md)与[评分与学习路线](job-matching-and-planning.md)。

## Windows 桌面进程拓扑

```mermaid
flowchart LR
  subgraph UI["Windows 桌面宿主"]
    Host["Tauri 2 · 窗口和托盘"]
    View["WebView2 · Next.js 静态页面"]
  end
  subgraph Local["本机 Python 服务"]
    Daemon["daemon"]
    Api["FastAPI · 页面和 API · 8223"]
    Worker["业务 Worker"]
    Scheduler["Agent scheduler"]
    Cli["每会话 Agent CLI"]
  end
  Db[("SQLite · 业务和运行记录")]
  Host -. "命名管道 v1" .-> Daemon
  View <-->|"HTTP 和 SSE"| Api
  Daemon -->|"监督"| Api
  Daemon -->|"监督"| Worker
  Daemon -->|"监督"| Scheduler
  Api <--> Db
  Worker <--> Db
  Scheduler <--> Db
  Scheduler <-->|"Runtime JSONL v1"| Cli
  Cli -->|"模型和工具网关"| Api
```

源代码启动时，daemon 迁移本机 SQLite，再监督 API、Worker 与 scheduler。宿主通过命名管道核对自己启动的 daemon 和服务就绪状态。桌面静态页面、API 和 SSE 同源访问 `http://127.0.0.1:8223`。Windows 通知和自启命令只在对应桌面页面可用。Web 本机 API 默认使用 8000。 [桌面源码启动](../desktop/README.md) · [控制契约](../contracts/daemon-control-v1.json)

| 模块 | 负责的状态 | 源码 |
| --- | --- | --- |
| 宿主和本机监督 | 窗口、托盘、进程启动与退出 | [Tauri 宿主](../desktop/src-tauri/src/main.rs) · [Daemon](../backend/app/runtime/daemon/) |
| Scheduler | 计划触发、Run 领取、会话绑定与回收 | [Scheduler](../backend/app/runtime/agent/scheduler.py) |
| Agent CLI | 模型回合、工具请求与结果回传 | [Python CLI](../backend/app/runtime/agent/cli.py) · [Runtime 契约](../contracts/agent-runtime-v1.json) |
| 受信网关 | 模型钥匙、会话授权、工具范围、MCP 审核与执行 | [API 网关](../backend/app/api/routes/agent_internal.py) · [MCP 执行器](../backend/app/runtime/agent/mcp_execution.py) |

TypeScript [Agent Core](../agent-runtime/)提供独立的 Runner 和 JSONL 验证。当前持久 Agent 由 scheduler 启动 Python CLI。

## 一次完整请求如何流转

### 请求 A：从记录到本周可用时间与实际投入

```mermaid
sequenceDiagram
  participant U as 用户
  participant W as 工作台
  participant A as FastAPI
  participant P as PostgreSQL / SQLite
  participant K as Worker
  participant Q as Qdrant
  U->>W: 手写记录 / 导入对话存档
  W->>A: POST /personal/records 或 /personal/conversations/import-jobs
  A->>P: 写入带 request_key 的版本化记录与待确认条目
  A-->>W: 记录 / 批次 ID
  U->>W: 确认本人的陈述与来源
  W->>A: POST /personal/claims 或 /personal/insights/{id}/decision
  A->>P: 保存已确认陈述与来源依赖
  U->>W: 设置本周可用时间、采纳行动、记录实际投入
  W->>A: PUT /personal/weeks/{week}/capacity · /plan · POST /actual
  A->>P: 按最新可用时间、目标与陈述版本校验余额后分别写入计划与实际投入
  K->>Q: outbox 建立或更新检索索引
  W->>A: GET /personal/weeks/{week} 与 /personal/reviews
  A-->>W: 还可安排、计划分钟、实际投入与复盘摘要
```

本周时间口径由 [`services/personal_week.py`](../backend/app/services/personal_week.py) 统一给出：`available_minutes = capacity_minutes - spent_minutes - reserved_minutes`。`spent_minutes`（实际投入）只来自本人记录或明确导入的真实事件，`reserved_minutes`（计划预留）是尚未完成的行动预留，两者不会重复扣减；采纳方案时服务重读可用时间、目标与认知版本，冲突时返回最新「还可安排」并要求重新选择。[产品能力与数据格式](product-capabilities.md) 列出了每类输入对应的入口与产出。

### 请求 B：Copilot 范围守卫与授权选材

```mermaid
sequenceDiagram
  participant U as 用户
  participant W as 工作台
  participant C as /chat 或 /personal/assistant/balanced-context
  participant G as LangGraph
  participant R as 检索服务
  participant P as PostgreSQL / SQLite
  participant Q as Qdrant / 本地回退
  U->>W: 提问或选择要外发的陈述
  W->>C: POST /chat（thread_id）· POST /personal/assistant/balanced-context
  C->>G: run_career_graph
  G->>G: understand_intent → 范围守卫或检索分支
  G->>R: retrieve_evidence(user_id, query)
  R->>Q: Dense + Sparse / RRF 或本地回退
  R->>P: 按租户和候选 ID 查当前原文
  R->>R: 对有效候选重排
  R-->>G: Evidence + 检索诊断
  G->>G: compose_answer / compose_gap_answer / unrelated_guidance
  G-->>C: answer + cited_evidence_ids
  C->>P: 保存 user / assistant 消息
  C-->>W: 回答、messages 与检索诊断
```

对话路由与范围守卫在 [`graph/career.py`](../backend/app/graph/career.py) 中完成，越界问题直接返回 `scope_guard`，不调用检索或生成模型。需要外部模型时，[`services/personal_evidence_policy.py`](../backend/app/services/personal_evidence_policy.py) 先按用途核对来源授权，[`services/intelligence/synthesis.py`](../backend/app/services/intelligence/synthesis.py) 生成待确认的选材清单、预览与任务授权，模型产出只落成可编辑草稿，不会自动写入事实或激活计划。检索与路由细节见[Agent、检索与模型](agent-and-retrieval.md)。

### 请求 C：持久 Agent、审批与恢复

```mermaid
sequenceDiagram
  participant W as Agent 工作台
  participant A as FastAPI
  participant D as 业务库
  participant S as Scheduler
  participant C as Agent CLI
  W->>A: 提交消息与 Idempotency-Key
  A->>D: 检查心跳后保存消息和 Run
  A-->>W: 返回 Run ID
  S->>D: 领取 Run 和 fencing token
  S->>C: 绑定会话并启动回合
  C->>A: 请求模型或工具
  opt 内置写工具需要确认
    C-->>S: 回传审批请求
    S->>D: 持久化审批与恢复状态
    W->>A: 批准或拒绝
    S->>C: 读取决定并继续
  end
  S->>D: 提交终态和消息
  W->>A: SSE 续订与 Run 详情
  A-->>W: 事件和持久终态
```

普通会话可调用同工作区已启用的只读 MCP 连接器。网关提供模型工具名、核对准入并在 Windows AppContainer 内启动服务，模型接收限长文本。角色会话使用冻结的工具清单。 [持久 Agent 指南](desktop-and-agent.md)

## 为什么业务库是事实源

记录版本、已确认陈述、本周可用时间与实际投入、复盘与导出报告、会话、Run 和依赖图都保存在业务库。全栈默认采用 PostgreSQL，桌面源码版采用 SQLite。Qdrant 保存用于搜索的索引，可通过 `POST /api/v1/evidence/reindex/{user_id}` 从 Evidence 重建。数据库提交后索引更新由 outbox 补偿。`auto` 模式在 Qdrant 异常时可用本地检索继续运行，调用结果会标明降级状态。

## 状态、权限与模型选型

- `ConversationMessage` 保存对话历史，`ConversationThread` 绑定账号，LangGraph 在本次请求内运行。旧部署的数据库快照由清理 Worker 按线程处理。
- HTTP API 支持 `disabled`、`optional`、`required` 鉴权。MCP 使用绑定资源地址的独立 Bearer。实例级运维另有凭证。
- Demo 模型是确定性回退，方便无密钥演示。生成模型与检索模型分开配置；外部 API 或本地模型按需接入，输出仍受来源引用与用途校验约束。
- 模型输出被结构化 schema 和允许引用的来源 ID 约束；`AI_FAILURE_POLICY` 决定模型调用失败时返回错误还是降级结果。

## 设计取舍

- **检索与生成解耦**：生成模型可切换 API 或本地服务；检索后端从 Qdrant 自动降级到本地混合检索，并在响应中报告实际使用的 backend、fusion、reranker。换模型不必重建索引，降级也不会被伪装成正常检索。
- **计划与实际投入分开**：本周可用时间、计划预留与实际投入分别以版本化记录保存，采纳方案时重读最新「还可安排」，模型不能代写「已完成」；删除来源时沿依赖图标记受影响的当前用途，历史实际投入仍保留。
- **运行时以数据库为队列**：不引入 Redis，用租约、fencing 代次与提交边界保证「提交即终态」，取消与过期都能恢复。
- **授权才外发与本地优先**：L0 归档、搜索、人工确认、规划与复盘默认本地可用；任何外部模型调用先预览选材、用途与接收方，结果只落成可编辑草稿。审计不含原文，向量删除有补偿，账号删除返回匿名回执。

生产 Compose 覆盖必要的密钥与鉴权校验；对公网使用还需由部署方提供 HTTPS 反向代理、数据库/向量库网络隔离、备份恢复与告警。
