# 系统架构与设计取舍

CareerLens 把用户提供的内容变成可回查的 Evidence，再把它用于画像、JD 匹配、报告和对话。共享业务 API 同时服务浏览器与 Windows 桌面，应用有同步问答、结构化后台任务和持久 Agent 三条执行路径。

## 组件视图

```mermaid
flowchart LR
  Browser[Next.js Web 工作台] --> API[FastAPI]
  MCPClient[MCP 客户端] --> MCP[MCP Server]
  API --> Services[共享业务服务]
  MCP --> Services
  Services --> PG[(PostgreSQL<br/>业务、对话、Run/Event)]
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
| Web | 演示导入、画像、岗位、报告、对话与评测 | [`frontend/app/workspace/page.tsx`](../frontend/app/workspace/page.tsx) |
| API | 请求校验、鉴权、响应与 HTTP 路由 | [`backend/app/api/`](../backend/app/api/) |
| Domain Services | Evidence、画像修正、岗位分析、报告、隐私操作 | [`backend/app/services/`](../backend/app/services/) |
| Agent | 按意图分流：证据问答、已保存的岗位缺口、画像修正提示 | [`backend/app/graph/career.py`](../backend/app/graph/career.py) |
| Retrieval | 用户范围内的 Dense + Sparse 检索与本地降级 | [`backend/app/retrieval/`](../backend/app/retrieval/) |
| Runtime | Run/Step/Event、Worker 租约、幂等、SSE 与索引补偿 | [`backend/app/runtime/`](../backend/app/runtime/)、[`backend/app/api/routes/runs.py`](../backend/app/api/routes/runs.py) |
| Persistence | SQLAlchemy 模型、Alembic 迁移、Qdrant 索引 | [`backend/app/models/`](../backend/app/models/)、[`backend/migrations/`](../backend/migrations/) |
| MCP | 共享业务服务的工具、资源和提示模板 | [`backend/app/mcp/server.py`](../backend/app/mcp/server.py) |
| Observability | `GET /metrics` 的请求计数、延迟直方图与并发数；OpenTelemetry 追踪按需启用 | [`backend/app/observability/prometheus.py`](../backend/app/observability/prometheus.py)、[`backend/app/observability/tracing.py`](../backend/app/observability/tracing.py) |

## Windows 桌面进程拓扑

```mermaid
flowchart LR
  subgraph UI["Windows 桌面宿主"]
    Host["Tauri 2 · 窗口和托盘"]
    View["WebView2 · Next.js 静态页面"]
  end
  subgraph Local["本机 Python 服务"]
    Daemon["daemon"]
    Api["FastAPI · 页面和 API · 8123"]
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

源代码启动时，daemon 迁移本机 SQLite，再监督 API、Worker 与 scheduler。宿主通过命名管道核对自己启动的 daemon 和服务就绪状态。桌面静态页面、API 和 SSE 同源访问 `http://127.0.0.1:8123`。Windows 通知和自启命令只在对应桌面页面可用。Web 本机 API 默认使用 8000。 [桌面源码启动](../desktop/README.md) · [控制契约](../contracts/daemon-control-v1.json)

| 模块 | 负责的状态 | 源码 |
| --- | --- | --- |
| 宿主和本机监督 | 窗口、托盘、进程启动与退出 | [Tauri 宿主](../desktop/src-tauri/src/main.rs) · [Daemon](../backend/app/runtime/daemon/) |
| Scheduler | 计划触发、Run 领取、会话绑定与回收 | [Scheduler](../backend/app/runtime/agent/scheduler.py) |
| Agent CLI | 模型回合、工具请求与结果回传 | [Python CLI](../backend/app/runtime/agent/cli.py) · [Runtime 契约](../contracts/agent-runtime-v1.json) |
| 受信网关 | 模型钥匙、会话授权、工具范围、MCP 审核与执行 | [API 网关](../backend/app/api/routes/agent_internal.py) · [MCP 执行器](../backend/app/runtime/agent/mcp_execution.py) |

TypeScript [Agent Core](../agent-runtime/)提供独立的 Runner 和 JSONL 验证。当前持久 Agent 由 scheduler 启动 Python CLI。

## 一次完整请求如何流转

### 请求 A：上传文档到导入结果卡

```mermaid
sequenceDiagram
  participant U as 用户
  participant W as 工作台
  participant A as FastAPI
  participant P as PostgreSQL
  participant K as Worker
  participant Q as Qdrant
  U->>W: 选择文件 / 自述
  W->>A: POST /runs/uploads
  A->>P: 写入 Run + Step
  A-->>W: Run ID
  P->>K: 领取 Run
  K->>K: 解析、分块、去重
  K->>P: 写入 Evidence 与 Step/Event
  K->>Q: outbox 建立索引
  W->>A: GET /runs/{id}/stream（SSE）
  A-->>W: 推送事件、完成后给结果入口
  W->>A: GET /runs/{id}
  A-->>W: result.evidence_ids / 可读数 / 待 OCR
```

### 请求 B：Copilot 带引用回答

```mermaid
sequenceDiagram
  participant U as 用户
  participant W as 工作台
  participant C as /chat 路由
  participant G as LangGraph
  participant R as 检索服务
  participant P as PostgreSQL
  participant Q as Qdrant / 本地回退
  U->>W: 提问
  W->>C: POST /chat（thread_id）
  C->>G: run_career_graph
  G->>R: retrieve_evidence(user_id, query)
  R->>Q: Dense + Sparse / RRF 或本地回退
  R->>P: 按租户和候选 ID 查当前原文
  R->>R: 对有效候选重排
  R-->>G: Evidence + 检索诊断
  G->>G: compose_answer / compose_gap_answer
  G-->>C: answer + cited_evidence_ids
  C->>P: 保存 user / assistant 消息
  C-->>W: 回答、messages 与检索诊断
```

这里有意区分两条证据路径：**JD 分析**将要求与已有 `ProfileItem` 对照，再通过画像上的 `evidence_ids` 追溯来源；**Career Copilot**会为问题实时检索 Evidence。同步 JD 服务没有针对每项要求独立查询 Qdrant，也没有复杂规划器或多个自主 Agent；后台运行时的专业角色、顺序依赖与受控并行见[后台任务与恢复](phase-3-runtime.md)。检索与路由细节见[Agent、检索与模型](agent-and-retrieval.md)。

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

Evidence 原文、画像、分析、报告、会话、Run 和审计保存在业务库。全栈默认采用 PostgreSQL，桌面源码版采用 SQLite。Qdrant 保存用于搜索的索引，可通过 `POST /api/v1/evidence/reindex/{user_id}` 从 Evidence 重建。数据库提交后索引更新由 outbox 补偿。`auto` 模式在 Qdrant 异常时可用本地检索继续运行，调用结果会标明降级状态。

## 状态、权限和模型边界

- `ConversationMessage` 保存对话历史，`ConversationThread` 绑定账号，LangGraph 在本次请求内运行。旧部署的数据库快照由清理 Worker 按线程处理。
- HTTP API 支持 `disabled`、`optional`、`required` 鉴权。MCP 使用绑定资源地址的独立 Bearer。实例级运维另有凭证。
- Demo 模型是确定性回退，方便无密钥演示。生成模型与检索模型分开配置；接入 DeepSeek、本地 Qwen 或 OCR/ASR 后必须各自验收效果。
- 模型输出被结构化 schema 和允许引用的 Evidence ID 约束；这减少无依据引用，但不能保证每一句自然语言结论都语义正确。

## 设计取舍

普通助手追求"说得顺"，CareerLens 追求"说得有据"。四个关键取舍及其原因：

- **检索与生成解耦**：生成模型可切换 API 或本地服务；检索后端从 Qdrant 自动降级到本地混合检索，并在响应中报告实际使用的 backend、fusion、reranker。这样换模型不必重建索引，降级也不会被伪装成正常检索。
- **知识组织有版本**：Wiki 页版本只在用户可见内容变化时递增，乐观并发防止过期写入覆盖，回滚是一次普通编辑而非删除历史。改动可追溯，误改可恢复。
- **运行时以数据库为队列**：不引入 Redis，用租约、fencing 代次与提交边界保证"提交即终态"，取消与过期都能恢复。少一个中间组件，就要在一致性上把边界写清楚。
- **隐私默认收敛**：审计不含原文，向量删除有补偿，账号删除返回匿名回执。清理动作本身不成为新的数据泄露面。

这些取舍与 WeKnora、WorkBuddy 的对照见[Agent、检索与模型](agent-and-retrieval.md#与-weknora-和-workbuddy-的实现对照)。

## 实现边界

1. JD Requirement 提取与匹配主要依赖技能别名目录及规则；长尾技能和跨领域语义映射不属于默认规则的保证范围。
2. 默认 Hash Embedding 与词法 Reranker 重视可复现和易启动，不能替代真实语义检索质量评估。
3. 生产 Compose 覆盖必要的密钥与鉴权校验；对公网使用还需由部署方提供 HTTPS 反向代理、数据库/向量库网络隔离、备份恢复与告警。
4. 合成回归集证明的是代码基线稳定性，不代表招聘场景的真实准确率。见[评测与运维](evaluation-and-operations.md)。
