# CareerLens AI 上下文导航（AI 专用）

> 更新时间：2026-11-30。这个文件是给 AI 查阅用的代码与公开文档索引。
> 目标：让 AI 在回答「某个功能在哪、以前怎么做、现在怎么做、改它要读什么」时，不必重新遍历整个仓库。
> 入口规则见 [`AGENTS.md`](AGENTS.md)；仓库外的本地管理文档见 [`../AI查阅导航.md`](../AI查阅导航.md)。

---

## 0. 先看当前事实

| 维度 | 当前值 |
| --- | --- |
| 产品版本 | `v0.4.0` 是第三期运行时源码发布。`main` 包含其后的画像增强、Windows 源码版和持久 Agent，见 `CHANGELOG.md` |
| 仓库 | https://github.com/wenmo-yu/careerlens |
| 公开教程站 | https://wenmo-yu.github.io/careerlens/ |
| 最新公开提交 | 以远端 `main`、对应 GitHub Actions 和 Pages 部署记录为准 |
| 验证基线 | Quality Gate 七个 job，后端覆盖率门槛 78%。Desktop Host 和 Docsify Pages 独立运行，实时结果按对应提交查询 |
| 默认可运行方式 | Web 用 Docker Compose 和 Demo。Windows `desktop/scripts/start.ps1` 启动 Tauri、SQLite、API、Worker 和 scheduler |
| 交付边界 | Windows 有源码与独立安装预览流程。成熟度、签名及外部服务验收范围见 `ROADMAP.md` |
| 本地 git 状态 | 本地 `HEAD` 和 `ahead` 可能滞后；**远端 main + Actions + Pages 才是权威** |

Web 与 Desktop 共用业务 API。同步 Copilot 使用 LangGraph，Worker 跑结构化业务任务，scheduler 监督 Python Agent CLI。Windows 外部 MCP 工具在 AppContainer 内运行，普通会话从受信网关获取显式启用的只读工具。

---

## 1. 使用约定

### 1.1 真相优先级

从高到低：

1. **当前源码**与运行结果；
2. `CHANGELOG.md`（版本级权威变更记录）、`docs/README.md`（技术文档入口）、`README.md`（产品入口）；
3. `tutorials/`（公开教学材料，当前版本已按源码核对）；
4. 本地 `../CareerLens文档导航.md` 与 `../CareerLens教学项目台账/`（本地沟通真相源，不在仓库内）；
5. 三份验收报告（**当时快照**，不要改写其中数字）；
6. `../历史归档/` 与旧 commit（只用于追溯决策，不作为当前依据）。

### 1.2 不要读的目录

`.git/`、`.venv/`、`node_modules/`、`.next/`、`__pycache__/`、`.pytest_cache/`、`.ruff_cache/`、`.cache/`、`*.egg-info/` 都是依赖或缓存，不是项目源码。

工作区根目录下的 `app.asar.extracted/`、`weknora-source/` 是外部参考材料，不属于 CareerLens 仓库；只有明确要求做实现对照时才读取。

### 1.3 前端框架例外

`frontend/AGENTS.md` 由 `next dev` 生成并维护，写 Next.js 代码时仍须遵守；需要确认框架 API 时读 `frontend/node_modules/next/dist/docs/`。这和本导航不冲突。

---

## 2. 工作区与仓库边界

```text
D:/work/career/                     本地工作区，不是 Git 仓库
├── CareerLens文档导航.md           管理文档真相源（当前状态、有效/归档分层）
├── AI查阅导航.md                   工作区级 AI 入口（本文件的上级）
├── CareerLens教学项目台账/          本地执行台账，不上传、不发布
├── 历史归档/                       早期草案与已完成方案，理解来龙去脉时才读
├── CareerLens三阶段迭代方案.md      产品三期蓝图与验收结论
├── CareerLens零基础教程体系方案.md  教程设计原理与写作方法
├── CareerLens教程思考题集.md / CareerLens面试问答_清理重写版.md
├── CareerLens第一/二/三期验收报告.md
└── careerlens/                    公开 GitHub 仓库（本文件所在）
```

**关键规则**：本地台账和历史归档不在产品 Git 工作树内。不要把它们复制到公开 Issue、PR 或 Pages。

---

## 3. 顶层目录总览

| 路径 | 放的是什么 | AI 什么时候读 |
| --- | --- | --- |
| `README.md` | 产品定位、快速开始、架构图、技术栈、验证摘要 | 第一次理解项目；不要在这里找接口细节 |
| `CHANGELOG.md` | v0.1→v0.4 版本变更与破坏性修复 | 判断「以前/现在」、某行为何时引入 |
| `ROADMAP.md` | 维护顺序和待环境验证项 | 判断哪些是计划、哪些已完成 |
| `CONTRIBUTING.md` / `SECURITY.md` / `CODE_OF_CONDUCT.md` / `LICENSE` | 社区与法律文件 | 发布、贡献、安全相关任务 |
| `.env.example` / `.env.production.example` | 本地与生产配置模板 | 配置、模型、认证、部署问题 |
| `docker-compose*.yml` | 默认、生产、Qwen、多模态容器编排 | 启动、Worker 数量、端口、依赖服务 |
| `backend/` | FastAPI + SQLAlchemy + Alembic 后端 | 几乎所有业务机制 |
| `frontend/` | Next.js 工作台与公开页 | 界面、交互、SSE、截图 |
| `docs-site/` | Docsify 教程站壳、侧栏、构建脚本 | 改教程站、发布 Pages、链接/锚点 |
| `docs/` | 公开技术文档 | 架构、数据、Agent/检索、运维口径；`docs/adr/` 是 V4 决策记录 |
| `docs/product-capabilities.md` | 工作台输入、处理和导出格式 | 改入口、README 或产品功能时核对 |
| `contracts/` | V4 版本化机器可读契约：OpenAPI、API 基线、Runtime JSONL v1、daemon、agent runtime/multi/schedule/role/inbox/mcp-connector/wake/file broker | 改跨端/跨进程接口前先读；不要把 JSONL 日志当业务事实 |
| `agent-runtime/` | 自研 Agent Core M0 原型：ScriptedModel、内存端口、JSONL 双向 RPC | 只用于验证状态机/协议；不要当生产运行时或安全边界 |
| `desktop/` | Tauri 2 Host：daemon 自动启动、命名管道控制、托盘、关窗后台、NSIS 构建脚本 | 桌面壳与进程边界；不直连业务库、不替代 daemon |
| `frontend/app/agent/page.tsx` | Agent 工作台：会话、对话、任务进度、审批预览、证据以及专家任务 | 通过持久 API 与 SSE 恢复；窄窗口重排 |
| `frontend/components/agent-message-body.tsx` | Agent 结果中的安全 Markdown 子集，支持标题、表格、代码块及链接 |
| `frontend/lib/local-workspace.ts` | 本地访客在同一浏览器会话跨页面保留工作区选择 |
| `frontend/e2e/agent-history.spec.ts` | 在隔离 SQLite 上测试 151 条消息的向前和增量分页，以及安全排版 |
| `frontend/app/settings/page.tsx` | 桌面连接、本机模型、自启和托盘设置 | 服务器连接使用 HTTPS 和该服务的令牌 |
| `frontend/lib/desktop.ts` | Tauri 本机身份桥接、连接选择、自启和通知 | `desktop_session` 只授予内嵌前端 |
| `backend/app/runtime/daemon/` | 用户级 daemon：单实例、进程监督、Job Object、管道控制面 | 只管进程；不持业务事实，不跑 Agent Loop |
| `backend/app/runtime/agent/` | M3–M8 agent plane：会话、capability、CLI、预热池、调度器、模型网关、工具账本、任务树、计划 | 不生成业务事实；Run/事件/审批的唯一权威仍是数据库 |
| `tutorials/` | 零基础课程正文与练习 | 教学、概念解释、源码导读 |
| `examples/` | 跟做脚本和合成夹具 | 验证课程练习是否可复跑 |
| `eval/` | 评测数据集与基线 | 评测口径、回归基线 |
| `scripts/` | `docker-smoke.ps1`、`verify_agent_runtime_dependencies.py`（T27） | 本地验收、CI 复现、依赖边界审计 |
| `browser-helper/` | 浏览器采集扩展 | 授权采集流程、采集脚本 |
| `.github/` | Issue/PR 模板、dependabot、Actions | CI、发布、Pages、社区模板 |

---

## 4. backend/：业务源码地图

### 4.1 启动、配置、数据库

| 文件 | 放的是什么代码 |
| --- | --- |
| `backend/pyproject.toml` | 依赖、脚本、Ruff/pytest 配置、版本号；`main.py` 从这里读版本 |
| `backend/app/main.py` | FastAPI `create_app()`、CORS、健康检查、路由、应用级聊天图与 telemetry 生命周期；启动时校验生产配置 |
| `backend/app/migration_runner.py` | 启动时执行 Alembic 迁移的辅助逻辑 |
| `backend/app/core/config.py` | `get_settings()`：认证模式、API 前缀、CORS、模型、检索、运行时的全部配置入口 |
| `backend/app/core/database.py` | 异步 engine / session / `create_schema()` |
| `backend/app/api/router.py` | 所有 `/api/v1/*` 路由汇总：`auth/evidence/profiles/jobs/chat/connectors/observability/evaluation/reports/runs/privacy/wiki/agent/agent_multi/agent_roles/agent_inbox/agent_mcp/agent_wake` |

### 4.2 API 路由（`backend/app/api/routes/`）

| 文件 | 放的是什么代码 |
| --- | --- |
| `auth.py` | 注册、令牌 scope、有效期/受众和 `/me` 身份入口。运维签发或恢复账号见 `backend/app/security/provision.py` |
| `health.py` | `/health/live` 与 `/health/ready`。数据库不可用返回 503，`auto` 遇到向量库失败时可降级并返回 200 |
| `evidence.py` | 证据导入、列表、来源、删除；上传文件与去重入口 |
| `profile.py` | 画像读取、重建、条目操作 |
| `jobs.py` | JD 分析入口 |
| `chat.py` | Copilot 同步对话入口，`rag/wiki/hybrid` 模式在这里进入 |
| `reports.py` | 报告生成、版本列表与下载 |
| `runs.py` | 后台 Run 提交、审批、取消、详情、事件/SSE 进度流 |
| `wiki.py` | Wiki 编译、页面读取、回滚、版本操作 |
| `connectors.py` | B站/微博导出与浏览器采集接入；画像推荐补充轮新增 `/connectors/registry`（来源清单）、`/connectors/public-link/import`（用户粘贴的证据卡，后端不访问 URL）与 `/connectors/github/import`（自备只读令牌，令牌不落库） |
| `privacy.py` | 导出、单条删除、账号清理 |
| `evaluation.py` | 评测运行与结果读取，鉴权部署使用实例运维凭证 |
| `observability.py` | 指标/追踪只读接口，鉴权部署使用实例运维凭证 |
| `catalog.py` | 画像推荐只读目录：`/catalog/roles`、`/catalog/courses` |
| `profile_extensions.py` | 自陈扩展入口：`/constraints/me`、`/profiles/{id}/dimensions`、`/profiles/{id}/view-preferences`（画像模式与模块开关）、`/profiles/{id}/interview-stories`（证据锚定故事库）。只改展示/过滤/软排序，不碰事实与匹配分 |
| `recommendations.py` | 画像推荐确定性推荐：`/recommendations/roles`、`/recommendations/learning-plan` |
| `learning.py` | 画像推荐：`/saved-jobs`（保存/对比 JD）、`/learning/plans/{id}/progress` |
| `assessment.py` | 自陈测评结果入口：旧版快测题与提交、三份量化表的清单/题目/提交、结果列表与删除。路由只做鉴权、参数校验和响应拼装，落库与 stale 标记统一走 `services/assessment.py` |
| `agent.py` | M3–M5 公开 agent API：会话/消息/turn、审批、artifact 读取、runtime status/capabilities |
| `agent_multi.py` | M6/M8：团队任务树、结果投影、团队邮箱、持久计划/occurrence/触发 |
| `agent_roles.py` | M8 持久角色：创建/列表/更新/状态/触发；服务端工具收窄边界 |
| `agent_inbox.py` | M8 应用内通知中心与用户隔离任务搜索；仅落库已读回执，通知从真实事实派生、不外发 |
| `agent_mcp.py` | M8 MCP connector 准入 API：注册/状态/撤销/准入体检；纯策略判定，不执行工具、不联网、不加载第三方代码 |
| `agent_internal.py` | CLI 专用内部网关（不在公开 OpenAPI）：模型流式补全与工具调用；由 HMAC capability 保护 |

### 4.3 数据模型与契约

| 路径 | 放的是什么代码 |
| --- | --- |
| `backend/app/models/evidence.py` | `Evidence` ORM：稳定证据 ID、内容 hash、来源元数据 |
| `backend/app/models/source_document.py` | `SourceDocument`：原始上传/导入记录，保留来源位置 |
| `backend/app/models/parsed_block.py` | `ParsedBlock`：结构感知解析后的页、表、行、段落块 |
| `backend/app/models/profile.py` | 画像条目、置信度、证据引用 |
| `backend/app/models/profile_suppression.py` | 用户移除条目的墓碑，防止重建后复活 |
| `backend/app/models/profile_update.py` | 长期画像修正提案与确认状态 |
| `backend/app/models/job_analysis.py` | JD 分析结果与要求条目 |
| `backend/app/models/career_report.py` | 版本化报告，`(user_id, version)` 唯一约束 |
| `backend/app/models/conversation.py` | 多轮对话消息持久化 |
| `backend/app/models/run.py` | `AgentRun` / `RunStep` / `RunEvent` / `RunScope`：后台运行、代次、租约、fencing、事件序号 |
| `backend/app/models/agent.py` | `AgentSession` / `AgentMessage` / `AgentRuntimeSlot` / `AgentApproval` / `AgentToolLedger` / `AgentArtifact`：会话语义、审批屏障、写工具幂等账本与产物 |
| `backend/app/models/multi.py` | `AgentTask` / `AgentTeamMessage` / `AgentTaskBudgetUse`：M6 任务树、邮箱去重、跨 attempt 预算 |
| `backend/app/models/schedule.py` | `AgentSchedule` / `AgentScheduleOccurrence`：M8 计划与 `(schedule_id,due_at)` 幂等 occurrence；可选 `role_id` 联动角色，occurrence 记录 `role_version` |
| `backend/app/models/role.py` | `AgentRole`：M8 持久角色，`(user_id,name)` 唯一、配置 version、工具 allowlist 与长会话绑定 |
| `backend/app/models/notification.py` | `AgentNotificationRead`：M8 通知已读回执；通知内容从 Run/审批/任务/计划派生，不落第二事实源 |
| `backend/app/models/mcp_connector.py` | `AgentMcpConnector`：M8 MCP 准入记录，命名空间/工具白名单/scope/配置指纹/撤销态 |
| `backend/app/models/wake.py` | `AgentWakeReport`：M8 唤醒对账诊断证据（窗口/错过/触发/跳过），不是业务事实 |
| `backend/app/models/wiki.py` | `WikiPage` / `WikiRevision`：页面、版本、引用、链接关系 |
| `backend/app/models/access_token.py` / `audit.py` / `evaluation.py` / `account_deletion.py` | 令牌、不含原文的审计、评测记录、账号删除回执 |
| `backend/app/models/learning.py` | 画像推荐 `SavedJob` / `LearningProgress`：用户保存的 JD 与学习计划进度 |
| `backend/app/models/assessment.py` | 画像推荐 `AssessmentResult` / `UserConstraint`：自陈测评与约束，独立于事实画像 |
| `backend/app/models/profile_extension.py` | 画像推荐 `DimensionDefinition` / `ProfileExtension`：用户可选画像维度 |
| `backend/app/schemas/*.py` | Pydantic 请求/响应契约：auth、chat、evidence、job、profile、report、run、wiki、evaluation、privacy；画像推荐新增 catalog、profile_overview、assessment（快测/量表/约束/维度/画像模式/故事） |
| `backend/migrations/versions/*.py` | Alembic 迁移：初始表、会话、SourceDocument/ParsedBlock、content_hash、report version 唯一、suppression、Wiki、Run、血缘保留；agent plane 链路 `a9b8c7d6e5f4`（M3）→ `b5c6d7e8f9a0`（M5 ledger/artifacts）→ `c7d8e9f0a1b2`（M6/M8 tasks/schedules）→ `d3e4f5a6b7c8`（心跳）→ `e7f8a9b0c1d2`（M8 roles）→ `f8a9b0c1d2e3`（M8 通知已读）→ `a9b0c1d2e3f4`（M8 MCP 准入）→ `b0c1d2e3f4a5`（M8 角色-计划联动）→ `c1d2e3f4a5b6`（M8 唤醒对账）→ `d2e3f4a5b6c7`（M8 MCP 启动配置纳入指纹）→ `e3f4a5b6c7d8`（计划重试与准入进度）→ `a4b5c6d7e8f9`（会话记忆、工具结果与多层委派）→ `b6c7d8e9f0a1`（补清已删除的 Agent 数据，当前 head） |

### 4.4 业务服务（`backend/app/services/`）

| 文件 | 放的是什么代码 |
| --- | --- |
| `evidence.py` | 证据写入、去重、来源追加、删除联动 |
| `backend/app/ingestion/claim_strength.py` | 粘贴文本的分句标注和历史纯收藏判断，导入、确定性画像、模型引用过滤共同使用 |
| `source_ingestion.py` | 标准化导入流程，把 SourceDocument/ParsedBlock 转成 Evidence |
| `profile.py` / `profile_updates.py` | 画像重建、条目抽取、修正提案的原子确认 |
| `jobs.py` / `job_requirements.py` / `learning_path.py` | JD 逐条匹配、权重评分、按每周小时排学习路线 |
| `reports.py` | 八章节报告生成、版本分配、过期标记 |
| `knowledge.py` | 知识模式切换的公共逻辑 |
| `wiki_pages.py` | Wiki 页面唯一写入口：版本、乐观并发、表格行守卫、回滚 |
| `citations.py` | 回答/页面的引用允许集与 ID 规整 |
| `privacy.py` | 导出、删除、账号清理、向量补偿 |
| `audit.py` / `connectors.py` / `evaluation.py` | 审计记录、连接器服务、评测服务封装 |
| `profile_overview.py` | 画像推荐只读画像聚合与 agent-manifest；覆盖度按有效 Evidence 计算，不用 `ProfileItem.id` 做锚点 |
| `profile_view_preferences.py` | 画像推荐补充轮：五种画像模式与模块开关的常量；只改展示/软排序，不碰事实与匹配分 |
| `recommendation.py` | 画像推荐确定性方向/课程推荐与 learning_path v2；不联网、不接人格测评 |
| `assessment.py` | 画像推荐自陈结果的唯一落库路径：`mark_reports_stale` 标记依赖报告、`record_assessment` 原子写入并提交、`delete_assessment_result` 删除后同步标 stale；旧快测与量表共用，避免两套逻辑漂移 |
| `backend/app/catalog/loader.py` + `roles.json` / `courses.json` | 画像推荐本地教学目录与校验（重复 ID、悬空先修、URL 白名单、日期）；坏数据直接报错 |

### 4.5 Agent、模型、检索、Wiki

| 文件 | 放的是什么代码 |
| --- | --- |
| `backend/app/graph/career.py` | LangGraph 状态图：意图判断、检索、回答、画像修正、结束条件；短对话同步路径 |
| `backend/app/graph/checkpoint.py` | 按线程清理旧版 PostgreSQL checkpoint。当前聊天图按请求运行，SQL 消息表提供历史 |
| `backend/app/llm/provider.py` | 模型 Provider 抽象与 Demo/DeepSeek/OpenAI-compatible/Qwen 路由；`MODEL_ROLE_BINDINGS` 按 answer/wiki/analysis/profile 分角色，`get_llm(role=...)` 是角色入口 |
| `backend/app/retrieval/providers.py` | Dense/Sparse Provider 抽象、Qdrant/本地降级、`MODEL_ROLE_BINDINGS` 之外的检索配置入口；两阶段重排由 `retrieval/reranker.py` 的 `build_reranker` 实现（coarse top-15 → fine top-5，失败降级到词法分） |
| `backend/app/retrieval/qdrant_store.py` | Qdrant 集合、upsert/delete、用户隔离、payload 过滤 |
| `backend/app/retrieval/hybrid.py` | 混合检索与 RRF 融合；`hybrid_search()` 和 `dense_only()` 已修复 content/evidence_id 错配 |
| `backend/app/retrieval/reranker.py` | 两阶段重排：`build_reranker()`、coarse top-15 → fine top-5、阶段失败降级词法分 |
| `backend/app/retrieval/service.py` | 检索服务门面：`RetrievalService.search()` / `get_evidence_by_id()` / `search_wiki()`，给 graph、API 与评测统一接口 |
| `backend/app/wiki/compiler.py` | 从证据编译 Wiki 主题页，带引用；调用短句柄表与守卫 |
| `backend/app/wiki/handles.py` | `c000` 短句柄注册/解析、未知句柄丢弃、页内标记清理 |
| `backend/app/wiki/tables.py` | 表格行身份守卫：重写若丢失源表行会被拒绝 |
| `backend/app/wiki/search.py` | Wiki 命中转换为可引用的检索结果 |
| `backend/app/profile/extractor.py` / `llm_extractor.py` / `alias_match.py` / `catalog.py` | 画像抽取、模型抽取、别名匹配、字段目录 |

### 4.6 导入、连接器、运行时、MCP

| 文件 | 放的是什么代码 |
| --- | --- |
| `backend/app/ingestion/contract.py` | `ParsedDocument` / `ParsedBlock` 解析契约 |
| `backend/app/ingestion/files.py` | PDF/DOCX/XLSX/TXT/MD/CSV 解析；扫描页标记待 OCR，不伪造文本 |
| `backend/app/ingestion/media.py` | 图片/音视频处理，OCR/ASR 可选接入 |
| `backend/app/ingestion/chunking.py` | 分块策略 |
| `backend/app/ingestion/html_export.py` | 画像推荐补充轮：用户另存 HTML 与导出 ZIP 的本地解析；标准库 HTMLParser，跳过 script/style，ZIP 拒绝路径穿越/超大成员；不联网、无 bs4/lxml 依赖 |
| `backend/app/connectors/bilibili.py` / `weibo.py` / `browser_capture.py` / `base.py` | 平台导出解析与浏览器采集连接器；画像推荐补充轮：采集平台扩到掘金/CSDN/知乎/小红书/GitHub，新增 `authored`/`merged` kind（按 `self_reported_published`），互动仍是 `preference_signal` |
| `backend/app/connectors/registry.py` | 画像推荐补充轮：来源注册表，按 A 用户导出 / B 当前页采集 / T 自备只读令牌 / C 需授权标注；OAuth 标为 `available: false`，不假装可用 |
| `backend/app/connectors/github.py` | 画像推荐补充轮：GitHub 自备只读令牌导入；`httpx` 直连 `api.github.com`，只读仓库元数据与 README（截断 6000 字符），令牌不写库/日志/证据，`external_id` 带 `pushed_at` 以便新推送才产生新证据 |
| `backend/app/assessment/` | 画像推荐补充轮：本地量表模块。`data/*.json` 放三份题库（32/48/20 题）与许可、免责声明；`loader.py` 校验 ID/维度/双极平衡/反向题并输出去掉计分键的公开视图；`scoring.py` 确定性计分（80% 门槛、接近中点、RIASEC 代码与一致性、大五反向题与分档），不引入第三方量表库 |
| `backend/app/connectors/public_link.py` | 画像推荐补充轮：用户粘贴公开链接生成待确认证据卡；**从不请求 URL**，清掉 query token，按自报处理 |
| `backend/app/runtime/store.py` | Run 存储核心：`submit/get_run/claim/decide/cancel/end/dispatch/event/step`；提交幂等、pending 配额、三代 scope（input/deletion/target）、租约、fencing token、终态清 payload/upload。运行时补充轮：`event()` 与 `end()` 改为 async，事件序号用 `UPDATE ... RETURNING` 在数据库层原子自增，避免并行 progress 丢号 |
| `backend/app/runtime/worker.py` | Worker 主循环：claim、执行、心跳、恢复、失败重试 |
| `backend/app/runtime/operations.py` | 长任务操作分发：导入、Wiki 编译、岗位分析、报告 |
| `backend/app/runtime/agents.py` | 结构化 specialist 工作流，把复杂任务拆成可恢复步骤。运行时补充轮：`Coordinator` 预算参数化（默认仍为 2）、失败补发 `step.failed`、记录 `duration_ms`；新增只读 `profile_cartographer`/`role_scout`/`curriculum_planner`，`delegate_many()` 仅用于 `PARALLEL_SAFE_ROLES` 的无依赖并行 |
| `backend/app/runtime/parse_input.py` | Run payload / upload 输入解析 |
| `backend/app/runtime/index_outbox.py` | 持久索引待办，PostgreSQL 行锁领取，SQLite 使用写事务串行；本地检索模式也消费删除 |
| `backend/app/runtime/deletion_work.py` | 跨存储删除任务的租约、重试和清理回执 |
| `backend/app/runtime/reindex.py` | 维护窗口内全量重建并核对 Qdrant 目标集合 |
| `backend/app/runtime/agent/model.py` | 自研模型网关：demo/scripted 兼容、OpenAI-compatible SSE、工具分片装配、重试与成本指标 |
| `backend/app/runtime/agent/tools.py` | 工具注册表与通用审批、指纹、账本校验 |
| `backend/app/runtime/agent/career_tools.py` | 默认职业工作区的证据、Wiki、岗位、学习和报告草稿工具，复用业务服务 |
| `backend/app/runtime/agent/continuation.py` / `context.py` | 审批与专家恢复、结构化结果压缩、会话约束和决策记忆 |
| `backend/app/runtime/agent/execution.py` | 角色模型与预算策略、结构化输出校验 |
| `backend/app/services/learning_progress.py` | Web 与 Agent 共用的学习进度保存、证据归属核验 |
| `backend/app/runtime/agent/privacy.py` | Agent 账户记录清理、旧证据代际脱敏与历史游标保留 |
| `backend/app/runtime/agent/pipe_gateway.py` | 安装版 AppContainer 的管道网关，仅转发模型、工具和检查点 |
| `backend/app/runtime/agent/cli.py` | 生产 Python Agent Core、JSONL v1、实时模型流、顺序工具调用和整轮审批续跑 |
| `backend/app/runtime/agent/scheduler.py` | 调度器：预热/准入/租约/代际、审批恢复、schedule tick 触发、启动时唤醒对账、心跳 |
| `backend/app/runtime/agent/multi.py` | M6 任务树、邮箱去重、预算累计、结果投影与父取消级联 |
| `backend/app/runtime/agent/schedule.py` | M8 计划创建、occurrence 幂等、错过策略、超额重试和授权失效暂停 |
| `backend/app/runtime/agent/roles.py` | M8 持久角色配置、版本快照、工具 allowlist 收窄与触发；权限取交集、不提权 |
| `backend/app/runtime/agent/inbox.py` | M8 通知派生（待审批/失败 Run/失败任务/跳过计划）+ 已读回执 + 用户隔离任务搜索 |
| `backend/app/runtime/agent/mcp_connectors.py` | M8 MCP 准入策略：默认禁用、命名空间、配置指纹、默认 deny；纯判定不执行 |
| `backend/app/runtime/agent/mcp_execution.py` | 外部只读工具的会话定义、指纹绑定、容器执行、超时与结果裁剪 |
| `backend/app/runtime/agent/wake.py` | M8 唤醒对账：`[last_seen,now]` 窗口内错过 due 交给普通 schedule 触发，写可解释报告 |
| `backend/app/runtime/heartbeat.py` | 心跳、过期判断和调度准入最近完成时间 | Run 终态仍由业务库记录 |
| `backend/app/runtime/sandbox.py` | AppContainer 启动、SID/ACL/loopback 豁免、一次性执行与 `popen()` 管道子进程 | 隔离由 OS 保证；日志泵每进程 2 线程 |
| `backend/tools/sandbox_probe.py` | T14/T16 攻击矩阵（系统 shell 子进程，无需解释器授权） | 需管理员做 loopback 豁免 |
| `backend/tests/test_agent_audit_regressions.py` | 第二轮审计回归，覆盖调度隔离、组合恢复、终态权限、职业工具与网关转发 |
| `backend/tests/test_agent_third_audit.py` | 第三轮回归，覆盖并发管道、多层专家、52 轮历史约束、配额与调度健康 |
| `backend/migrations/versions/a4b5c6d7e8f9_agent_memory_results.py` | 会话记忆、可分页工具结果和子团队所属专家 |
| `backend/migrations/versions/b6c7d8e9f0a1_prune_deleted_agent_data.py` | 补清升级前已注销账号的 Agent 记录及旧证据代际正文 |
| `backend/tools/sandbox_stage.py` | 暂存解释器本体 + site-packages + app 到 %LOCALAPPDATA% 并授权（非 venv） | 需提权做 loopback 豁免 |
| `backend/tools/sandbox_e2e.py` | 宿主 API + scheduler + 容器内 CLI 跑一轮 Run 的验收脚本 | 用 SQLite 与 demo 模型 |
| `docs/evidence/sandbox-run-e2e.json` | 容器内 Run 成功的证据（事件/消息/槽位） | 每次换机需重跑 |
| `backend/tools/sandbox_bootstrap.py` | 直接给运行时目录授权并验证 import | 大目录上不可用，只作对照 |
| `docs/evidence/appcontainer-attack-matrix.json` | 最近一次攻击矩阵实测报告（SID 脱敏） | 证据不是长期保证，换机/换系统要重跑 |
| `backend/app/runtime/logs.py` | 按进程挂旋转文件日志，幂等；`LOG_DIR` 为空回退 stdout | 不做日志聚合/上传 |
| `backend/app/runtime/backup.py` | SQLite `VACUUM INTO` 快照 + `integrity_check`/`alembic_version` 校验；PostgreSQL 明确拒绝 | 不是定时备份，也不是恢复演练 |
| `backend/app/runtime/windows_tasks.py` | `WakeToRun` 计划任务定义与显式注册；非 Windows/无确认即拒绝 | 本机未注册；真实睡眠未验证 |
| `backend/tools/openai_conformance_server.py` | OpenAI 兼容一致性服务器：真实 HTTP/SSE、工具分片、429/5xx/超时注入 | 只验证客户端，不是厂商验收 |
| `backend/app/runtime/agent/file_broker.py` | 工作区文件读写、路径白名单、符号链接拒绝、审批账本与原子写入 | 应用层边界，不是完整 OS 沙箱 |
| `desktop/src-tauri/src/autostart.rs` | 当前用户启动项读写（HKCU Run）、`--autostart` 解析，默认关闭 | 不写机器级启动项、不自动启用 |
| `desktop/src-tauri/src/notifications.rs` | Windows toast 投递（WinRT + 编码命令，XML 转义/限长） | 只投递，不做通知中心 |
| `desktop/src-tauri/src/daemon.rs` | Tauri Host 的 daemon 启动与命名管道 v1 客户端（同一连接完成 hello + 命令） |
| `backend/app/retrieval/generations.py` / `backend/app/models/index_generation.py` | 保存已使用的向量集合，隐私清理按登记范围处理 |
| `backend/migrations/versions/e1f2a3b4c5d6_*` → `14c5d6e7f8a9_*` | 本轮的令牌、运行时、隐私清理、向量世代与历史审计升级 |
| `backend/app/mcp/server.py` | MCP 工具与资源；`create_server()` 支持 stdio 与 Streamable HTTP；工具 list_generate_career_report/generate_career_report/list_profile/list_reports/get_report/list_jobs/analyze_job/get_job_analysis（共享 services），另有 `search_evidence` / `upsert_profile` 两个 local-only 便利工具；资源 careerlens://profile/reports/jobs/evidence；和 API 共用 scope 审计，不另起业务实现 |
| `backend/app/security/auth.py` | token/scope 校验、用户隔离、`required` 模式守卫 |

### 4.7 观测、评测

| 文件 | 放的是什么代码 |
| --- | --- |
| `backend/app/observability/tracing.py` / `metrics.py` | OpenTelemetry 配置；`metrics.py` 是工作台展示用的内存模型调用统计 |
| `backend/app/observability/prometheus.py` | `GET /metrics` 的计数器与延迟直方图；纯 ASGI 中间件（`BaseHTTPMiddleware` 会缓冲 SSE 流）。标签用路径模板，未知路径归为 `unmatched` |
| `backend/app/evaluation/runner.py` | 评测执行、微平均 F1 等指标 |
| `backend/app/evaluation/regression.py` | 回归门禁 |
| `backend/app/evaluation/cli.py` | 评测命令行 |
| `backend/app/evaluation/dev_benchmark*.json` / `sample_*.json` | 开发集与基线快照，不代表真实准确率 |
| `backend/tests/` | 50+ 个测试文件；`test_run_runtime.py`、`test_wiki_compile.py`、`test_knowledge_mode.py`、`test_source_dedup.py` 是核心回归；画像推荐有 `test_import_result_contract.py`、`test_profile_overview.py`、`test_catalog.py`、`test_recommendation.py`、`test_learning_progress.py`、`test_assessment.py`、`test_runtime_specialists.py`；V4 新增 `test_agent_store.py`、`test_agent_pool.py`、`test_agent_gateway.py`、`test_agent_api.py`、`test_agent_scheduler.py`、`test_agent_cli.py`、`test_agent_multi_schedule.py`、`test_daemon_*`；远程供应商与 GitHub 连接器均用 MockTransport，无真实网络 |

### 4.8 后端数据流

```text
HTTP/MCP 请求
  → api/routes/*（鉴权与 schema 校验）
  → services/*（业务事务）
  → models/* + core/database（PostgreSQL）
  → retrieval/*（Qdrant / 本地降级）+ llm/*（Demo/真实模型）
  → graph/career.py（Copilot 多轮）
长任务：
  api/routes/runs.py → runtime/store.py（Run/Step/Event/代次）
  → runtime/worker.py claim → operations.py → services/*
  → index_outbox.py 补偿 Qdrant
  → SSE/轮询把 RunEvent 推给前端 run-center.tsx
```

---

## 5. frontend/：界面源码地图

> 写前端代码前还要遵守 `frontend/AGENTS.md`（Next.js 自动生成规则）。

| 路径 | 放的是什么代码 |
| --- | --- |
| `frontend/package.json` | Next.js 16 / React 19 / TypeScript 依赖与脚本 |
| `frontend/next.config.*` / `tsconfig.json` / `eslint.config.*` | 构建、类型与 lint 配置 |
| `frontend/app/layout.tsx` | 根布局、全局样式与站点壳 |
| `frontend/app/page.tsx` | 公开首页：左侧文案 + 右侧证据链卡片的两栏 Hero + 真实产品截图主视觉；暖白编辑风的入口 |
| `frontend/app/globals.css` | 只做 `@import` 入口，按层引入 `app/styles/` 下五个文件；不要再往这里加规则 |
| `frontend/app/styles/tokens.css` | **唯一**设计令牌层：暖纸 `--bg #f1ede1`、墨 `--ink #1b1912`、赤陶 `--brand #a3441d`、深青 `--pine #1d4f45`、字号阶、圆角（4–13px）、阴影、`--shell:1200px`。`--sans/--serif` 在 `base.css` 的 `body` 上重新声明，因为 next/font 把 `--font-*` 挂在 body，`:root` 里引用会解析成空值 |
| `frontend/app/styles/base.css` / `shell.css` / `landing.css` / `workspace.css` | 基础排版与控件、站点外壳、营销页、工作台；新增样式按归属放进对应层 |
| `frontend/app/start/page.tsx` | 新手开始页 |
| `frontend/app/demo/page.tsx` | 演示页 |
| `frontend/app/architecture/page.tsx` | 公开架构展示页 |
| `frontend/app/workspace/page.tsx` | 工作台渲染层（约 340 行）：工具头、五步流程条、各区块 JSX；不再持有业务状态 |
| `frontend/e2e/happy-path.spec.ts` | Playwright 端到端：导入证据 → 画像 → 岗位匹配（真实确认 + worker）→ 报告；另有首页跳转与 404。`PW_CHANNEL=msedge` 可复用本机浏览器 |
| `frontend/lib/use-workspace.ts` | 工作台全部状态与副作用（约 520 行）：32 个 state、26 个 handler、挂载时恢复已保存画像；改交互先看这里 |
| `frontend/app/error.tsx` / `loading.tsx` / `not-found.tsx` | 路由级错误、加载与 404 状态页；样式在 `styles/shell.css` 的 `state-*` 段 |
| `frontend/components/site-sidebar.tsx` | 全站左侧固定导航（概览 / 工作台分区 / 资源），按路径高亮；窄屏折叠为顶部条 |
| `frontend/components/site-chrome.tsx` | 共享顶部面包屑条与页脚 |
| `frontend/components/run-center.tsx` | 后台任务中心：进度、审批、取消、打开结果；消费 Run 事件；运行时补充轮 步名映射含 `profile_cartographer`/`role_scout`/`curriculum_planner` 与 `step.failed` |
| `frontend/components/import-result-card.tsx` | 导入结果卡 导入结果卡：可读/待 OCR/重复数、告警、证据定位与删除 |
| `frontend/components/profile-insights.tsx` | 画像概览 画像分布、技能矩阵、证据时间线、覆盖度，均带文字表格降级 |
| `frontend/components/score-breakdown.tsx` | 画像概览 分数构成与报告八章全览 |
| `frontend/components/learning-board.tsx` | 学习看板 职业方向卡、课程目录、按周学习看板与进度 |
| `frontend/components/assessment-card.tsx` | 测评区编排：加载量表清单与历史结果、切换量表、提交后回显、历史查看/删除；具体答题、结果渲染、约束与维度分别下沉到下面四个组件 |
| `frontend/components/assessment-quick-form.tsx` | 5 题工作方式快测（旧接口），自带题目加载与同意勾选 |
| `frontend/components/assessment-instrument-runner.tsx` | 单份量表分页答题：8 题/页、进度、80% 门槛、清空重答、许可说明；父级用 `key` 切换量表时重置 |
| `frontend/components/assessment-result-view.tsx` | 只读结果渲染：四维双极条、RIASEC 条形与方向线索、大五分档、方法/许可/免责声明 |
| `frontend/components/assessment-profile-tools.tsx` | 约束条件与自定义维度：只影响过滤与展示，不参与匹配分 |
| `frontend/components/profile-enhancements.tsx` | 画像推荐补充轮：画像模式选择、模块开关、能力证据卡、面试故事库 |
| `frontend/components/import-hub.tsx` | 画像推荐补充轮：来源注册表展示、公开链接证据卡表单、GitHub 自备令牌表单与最小权限创建教程 |
| `frontend/lib/assessment-format.ts` | 画像推荐补充轮：测评纯函数（分页、作答统计、80% 门槛、结果标题、分数裁剪、双极强侧、分档色调），Node 单测直接导入 |
| `frontend/lib/api.ts` | 后端 API 客户端、SSE 手动 `TextDecoder` 解码、请求封装；画像推荐新增 `EvidenceItem` 完整类型、`getProfileOverview`/`getAgentManifest`、目录/推荐/保存 JD/学习进度/测评/维度的类型与函数 |
| `frontend/lib/run-events.ts` | Run 事件解析与状态归并 |
| `frontend/lib/profile-views.ts` | 画像概览 纯函数：技能矩阵、能力卡、证据时间线、分数拆解、类别分布聚合 |
| `frontend/lib/browser-capture.ts` | 浏览器采集页通信 |
| `frontend/lib/demo-story.ts` | 工作台预填的虚构案例数据 |
| `frontend/lib/*.test.mjs` | 浏览器采集与 Run 事件的小范围回归 |
| `frontend/public/images/workspace-preview.jpg` | 首页真实产品截图主视觉（新版界面） |
| `frontend/AGENTS.md` | Next.js 生成的框架规则；不要删除，提交它可保持工作树干净 |

**视觉现状**：公开页与工作台都是暖白编辑风（象牙白底、墨黑字、黄铜强调色、克制动画），不再是深色改版。23 张产品截图已按新界面重拍，位于 `docs/assets/*.jpg`。

---

## 6. docs-site/：教程站地图

| 文件 | 放的是什么代码/资料 |
| --- | --- |
| `docs-site/index.html` | Docsify 壳：`homepage: 'tutorials/从这里开始.md'`、`basePath: '/careerlens/'`、`relativePath: true`、`loadSidebar: true`、`search: { paths: 'auto', placeholder: '搜索文档', depth: 3 }` |
| `docs-site/_sidebar.md` | 在线侧栏；中文文件名与 8 篇概念课、各章入口都在这里 |
| `docs-site/build.py` | 把 `docs/`、`tutorials/`、`README.md` 打包到输出目录（CI 用 `_site`），改写 Markdown 链接、复制 `docs/assets` 截图、校验路径和锚点；必须传 `<output_dir>`，CI 还传 commit SHA |
| `docs-site/test_build.py` | 3 项导航回归：首页链接、链接改写、坏链检测 |
| `docs-site/mermaid-docsify.js` | Mermaid 渲染插件 |
| `docs-site/vendor/` | 本地固定的 Docsify、搜索、copy-code、tabs、Mermaid、Prism、Vue 资源；不读源码，除非排查插件 |
| `docs-site/vendor/VERSIONS.md` | 固定资源版本说明 |
| `docs-site/foundations-lab.html` | 浏览器中做的阶段 0 证据练习页 |
| `docs-site/.nojekyll` | 阻止 Jekyll 处理下划线文件 |

**构建规则**：改教程文件名或链接后必须跑 `python docs-site/build.py` 和 `python docs-site/test_build.py`；0 坏链/坏锚点才算完成。

---

## 7. docs/：公开技术文档地图

| 文件 | 主题 |
| --- | --- |
| `docs/README.md` | 技术文档入口与阅读顺序；结尾声明「文档与代码不一致以代码为准」 |
| `docs/architecture.md` | 服务分层、请求链路、数据边界、设计取舍 |
| `docs/data-and-evidence.md` | Evidence、画像、JD、报告的生命周期与删除联动 |
| `docs/phase-1-2-validation.md` | 第一/二期 A–D 验收、工作台操作、迁移配置 |
| `docs/phase-3-runtime.md` | 第三期 Worker、Run/Step/Event、审批、取消、重放、索引补偿 |
| `docs/desktop-and-agent.md` | 桌面源码入口、持久会话、调度、审批、重连、通知及外部工具 |
| `docs/assets/agent-workbench.jpg` | Windows 源码运行的持久 Agent 页面，截图使用合成数据 |
| `docs/job-matching-and-planning.md` | 评分权重、算例、排期、历史分析失效 |
| `docs/profile-and-recommendations.md` | 画像推荐导入结果卡、证据类型统一、画像概览、Agent 清单、目录推荐、多 JD 对比、测评边界、多 Agent 并发边界 |
| `docs/agent-and-retrieval.md` | LangGraph、混合检索、模型切换与降级、与 WeKnora/WorkBuddy 的实现对照 |
| `docs/integrations-and-security.md` | 导入、MCP、用户隔离、权限、公网边界 |
| `docs/evaluation-and-operations.md` | 评测口径、本地验收、故障定位 |
| `docs/api-and-configuration.md` | 完整接口、非 Docker 启动、迁移、真实模型与生产配置 |
| `docs/showcase.md` | 页面截图展示 |
| `docs/adr/README.md` | V4 决策索引：进程拓扑、API 基线、JSONL 协议、M0 原型边界 |
| `docs/adr/0004-m0-scripted-runner-prototype.md` | 自研 Runner 原型的验证结论、测试 ID 与未做项 |
| `docs/adr/0005-m0-static-export-packaging-and-job-object.md` | Next.js 静态导出、PyInstaller 启动与 Job Object 原型的已验证边界 |
| `docs/adr/0006-runtime-jsonl-v1-method-registry.md` | Runtime JSONL v1 的方法集、错误码与校验顺序 |
| `docs/adr/0007-m1-daemon-supervision-prototype.md` | 用户级 daemon 原型的实例锁、Job Object、重启与管道控制面边界 |
| `docs/adr/0008-daemon-control-protocol-v1.md` | Daemon 控制协议的传输、握手、命令集与错误码 |
| `docs/adr/0009-daemon-implementation-step-one.md` | Daemon 在 `backend/` 的模块边界、契约加载与可测性 |
| `docs/adr/0010-m3-agent-runtime-contract.md` | 会话/Run 持久契约、ACK/settled/committed、capability 与只读工具 |
| `docs/adr/0011-m4-runtime-manager.md` | 预热池状态机、准入、租约、代际拒绝与诊断端点 |
| `docs/adr/0012-m5-model-gateway-provider.md` | 真实模型流式网关、事件、重试、成本与未验证边界 |
| `docs/adr/0013-m5-tool-ledger-and-approval.md` | 写工具审批、幂等账本、重启恢复与 OS 沙箱边界 |
| `docs/adr/0014-tauri-host-and-daemon-control.md` | Tauri Host、命名管道控制、托盘/关窗与静态导出 |
| `docs/adr/0015-m6-multi-agent-task-tree.md` | 独立子会话、角色范围、结果投影与邮箱去重 |
| `docs/adr/0016-m8-durable-schedules.md` | 计划 occurrence 幂等、错过策略与内部触发边界 |
| `docs/adr/0020-m8-role-lifecycle.md` | M8 持久角色、版本快照、工具收窄与防提权边界 |
| `docs/adr/0021-m8-inbox-and-search.md` | M8 应用内通知派生、已读回执与用户隔离任务搜索 |
| `docs/adr/0022-m8-mcp-connector-admission.md` | M8 MCP 受控接入准入策略层；执行部分见 ADR 0033 |
| `docs/adr/0023-m8-role-schedule-linkage.md` | M8 角色与计划联动：绑定触发继承角色会话/prompt/工具快照 |
| `docs/adr/0024-m8-wake-reconciliation.md` | M8 唤醒感知与错过策略对账；真实 OS 唤醒需真机 |
| `docs/adr/0017-m5-workspace-file-broker.md` | 工作区文件授权、路径白名单与原子写入边界 |
| `docs/adr/0018-runtime-heartbeat-health.md` | worker/scheduler liveness 与 readiness 语义边界 |
| `docs/adr/0019-agent-workbench-ui.md` | `/agent` 最小界面与轮询边界 |
| `docs/assets/*.jpg` | 23 张新版截图：页面总览、工作台各分区（导入/画像/匹配/报告/Copilot/测评/质量/数据）与公开页 |

---

## 8. tutorials/：公开课程地图

2026-11-30 重构为十章、课号 01–57 连续。课名统一为 `NN-主题.md`，章目录用中文主题命名；旧编号不再用作标题，仅用于检索，见 `tutorials/附/旧编号跳转表.md`。

### 8.1 入口与支撑文件

| 文件 | 用途 |
| --- | --- |
| `tutorials/README.md` | 十章学习路径总入口，标注浏览器 / Python / Docker / Windows 环境 |
| `tutorials/从这里开始.md` | Docsify 首页；3 分钟证据判断题 |
| `tutorials/<章>/README.md` | 每章定位、先修、课文表、环境、做完能检查什么与边界 |
| `tutorials/附/` | 术语表、常见问题、更新记录、结课模板、试学走查指南、试学模拟记录、旧编号跳转表 |

### 8.2 十章地图

| 章 | 课号 | 内容 | 环境 |
| --- | --- | --- | --- |
| `入门/` | 01–08 | 证据驱动 Agent、提示词、RAG、数据模型、LangGraph、LangChain、混合检索、Wiki | 浏览器 |
| `上手/` | 09–12 | 第一次跑起来、静态观察、环境与编号、Python 准备 | Docker / 浏览器 |
| `Agent基础/` | 13–24 | 从空目录写证据助手到请求、路由、工具、MCP、引用、会话、长期画像、子 Agent、模型配置、综合跟做 | Python |
| `数据与知识库/` | 25–34 | 数据模型、解析、去重、检索 Agent、检索源码、Wiki 编译、短句柄、表格守卫、版本、查询 | Python |
| `运行时/` | 35–37 | Run/幂等、匹配分与学习排期、评测与质量观测 | Python |
| `接入与边界/` | 38–39 | CareerLens 对外 MCP server 与 ACP 对照、真实模型与一致性服务器 | Python |
| `Agent运行时/` | 40–48 | 工作台、三阶段结算、模型网关与 SSE、审批账本、持久角色、持久计划、任务树与邮箱、通知与实时事件、搜索与唤醒对账 | Python |
| `受控执行/` | 49–52 | MCP 连接器准入、容器内 MCP 调用、AppContainer 与攻击矩阵、桌面 daemon 与托盘 | Windows |
| `画像与成长/` | 53–55 | 自陈测评与约束、导入结果卡与可回查画像、岗位对比与学习计划 | 浏览器 / Docker |
| `作品/` | 56–57 | 贡献与结课、做一个别人能复跑的练习 | 任选 |

第 7/8 章是 2026-11-30 新增，覆盖 V4 的持久 Agent 与受控执行；每课 19–22KB，含"只改一个变量""换个输入检验""能证明什么 / 不能证明什么"。`接入与边界/38` 讲的是 CareerLens 对外暴露 MCP server，`受控执行/49–50` 讲的是 Agent 调用外部 connector，方向相反。

### 8.3 实验脚本

| 路径 | 用途 |
| --- | --- |
| `tutorials/Agent基础/lab/practice.py` | Agent 源码课练习启动器（`new`/`open`/`check`/`serve`/`worker`），副本默认在 `.cache/agent-practice/` |
| `tutorials/Agent基础/lab/mcp_tool_check.py` | 第 18 课 MCP 工具注册与调用测试 |
| `tutorials/数据与知识库/lab/kb_practice.py` | 知识库七关练习启动器，副本默认在 `.cache/knowledge-practice/`，端口 8031 |

---

## 9. examples / eval / scripts / browser-helper / .github

| 路径 | 放的是什么 |
| --- | --- |
| `examples/tutorials/README.md` | 六个跟做脚本的依赖与命令索引 |
| `examples/tutorials/fixtures/hy4-lin-api.html` | 第 10、11 篇共用的合成 HTML 作业证据 |
| `examples/tutorials/read_mcp_report.py` | 用只读令牌从工具和资源两处读取第 07 篇的同一份报告 |
| `examples/tutorials/fixtures/{my_scale,work-style-neutral}.json` | 第 09 篇的量表包与可提交答案，原始数据在 assessment 目录 |
| `examples/tutorials/_client.py` | 教学脚本共用的轻量 API 客户端 |
| `examples/tutorials/lesson-01-evidence/` | 证据闭环练习 |
| `lesson-02-dedup/` | 去重预测练习 |
| `lesson-03-chat-modes/` | `rag/wiki/hybrid` 模式练习 |
| `lesson-04-events/` | 后台 Run/Event 练习 |
| `lesson-05-rrf/` | 离线 RRF 与自定义榜单练习 |
| `lesson-06-eval/` | 评测练习 |
| `examples/tutorials/fixtures/` | DOCX 合成夹具与生成脚本；共同正文复用同一证据 ID、两条来源 |
| `examples/bilibili-export.example.json` / `weibo-export.example.json` | 连接器示例导出 |
| `eval/README.md` / `eval/datasets/` / `eval/baselines/` | 评测说明、数据集、基线快照 |
| `scripts/docker-smoke.ps1` | 一次性合成资料全栈冒烟；覆盖导入→画像→岗位→报告→对话、双 Worker、SSE、Wiki、清理 |
| `scripts/verify_agent_runtime_dependencies.py` | T27 依赖边界：拒绝 Pi / OpenAI Agents SDK 依赖与 vendored 目录 |
| `browser-helper/` | 浏览器采集扩展：manifest、popup、采集与截图脚本、测试 |
| `.github/workflows/quality.yml` | PR/main 的后端、前端、Docker 冒烟质量门禁 |
| `.github/workflows/docs-pages.yml` | Docsify 打包与 GitHub Pages 部署 |
| `.github/workflows/release.yml` | Release 发布 |
| `.github/workflows/desktop-release.yml` | Desktop Host 在相关 PR 和 main 构建。检查静态导出、Rust 宿主、NSIS 与 SHA256 |
| `.github/dependabot.yml` / `ISSUE_TEMPLATE/` / `pull_request_template.md` | 依赖更新与社区模板 |

---

## 10. 以前 → 现在：AI 必须知道的演进

Windows 源码启动通过 `desktop/scripts/start.ps1` 构建宿主并由 daemon 启动本地三服务。桌面静态页与 API 同源使用 `127.0.0.1:8123`。Agent 提交用 scheduler 心跳做前置判断。实时面板从持久 Run 判终态，SSE 从最后序号续订。普通会话通过网关调用同工作区已审核的只读 MCP 工具。

### 10.1 产品代码版本线（以 `CHANGELOG.md` 为准）

| 版本 | 以前新增/变化 | 现在应当怎么理解 |
| --- | --- | --- |
| v0.1.0 | 证据导入、画像、JD、报告、LangGraph 对话、PostgreSQL、Qdrant、Provider 抽象、MCP、评测 | 基础闭环仍在，但很多实现已被后续版本加固；不要只看最初设计描述 |
| v0.2.0 | `ParsedDocument/ParsedBlock`、SourceDocument、源级去重、多轮消息、报告版本唯一、删除墓碑；恢复被 `.gitignore` 误排除的 `models/` ORM 包；修复 `hybrid_search` 错配 evidence_id、画像批准孤儿证据 | 解析与去重以当前 `ingestion/` + `models/parsed_block.py` 为准；早期「直接文本切块」说法已过时；新克隆导入 `app.models` 失败是历史问题 |
| v0.3.0 | Wiki 编译/版本/短句柄/表格行守卫、查询期 `rag/wiki/hybrid`、模型角色绑定、两阶段 reranker；修复 Wiki 引用导致 fallback KeyError | 知识组织以 `wiki/` + `services/wiki_pages.py` 为准；模式切换是**建索引/页面时决定、查询时切换**，不是每次重建 |
| v0.4.0 | 持久后台 Run、Worker/Coordinator、SSE、审批取消、租约恢复、fencing、索引 outbox、任务中心 | 长任务以 `runtime/` + `api/routes/runs.py` + `components/run-center.tsx` 为准；不要把长任务当成请求线程里的同步调用 |
| 未发布整改 | 分离 API/MCP/实例运维身份，靠持久任务清理外部副本，聊天上下文改用关系表，向量集合检查指纹 | 升级先运行迁移，维护窗口内重建旧向量集合；生产配置和恢复命令以 `docs/api-and-configuration.md` 为准 |
| V4 M0–M8（未发布） | 自研 Runner/JSONL、daemon、预热池、模型网关、写工具审批账本、任务树、计划与 Tauri 宿主 | Agent 面以 `backend/app/runtime/agent/` + `contracts/agent-*` + `desktop/` 为准；M7 职业体验沿用既有业务层，不另起一套 |
| V4 生产运行时复核 | 验收直接运行 Python CLI。模型适配、整轮工具审批、最新历史和会话排队进入回归，网关核对租约与授权 | 旧 TypeScript Runner 仍是 M0 原型。生产行为以 `cli.py`、`model.py`、`scheduler.py`、Agent store 和内网网关为准 |

### 10.2 教程与站点（2026-11-24 → 2026-11-25）

| 事项 | 以前 | 现在 |
| --- | --- | --- |
| 阶段 0 | 4 篇零安装课，概念与源码之间有断层（T-16） | 8 篇概念课（00-1～00-8），每篇按 00-6 深度重写；00-6 是 LangChain 入门，不再写「项目没用 LangChain」 |
| 第三章 | 8–14KB，源码导读偏浅 | 10 课 + README，15–22KB/课，附 AST 练习闭环 |
| 第四章 | 8–11KB | 6 课 + README，17–22KB/课，按真实源码讲解析、去重、检索、Wiki |
| 第五至八章 | 部分 3.5–11KB | 按同深度加厚到 8.6–16KB；07 已够厚未改 |
| 首页视觉 | 深色改版被否定 | 暖白编辑风：象牙白、墨黑、黄铜、真实产品截图主视觉 |
| 截图 | 旧界面截图 | 23 张 `docs/assets/*.jpg` 按新界面重拍（1425×891），首页另有 `workspace-preview.jpg` |
| 文件名/链接 | 英文/混合命名、旧双目录地址、锚点未实校 | 中文文件名为主；兼容旧地址；build 校验 0 坏链/坏锚点 |
| 推送方式 | git HTTPS 502 / schannel 失败；本地 `git hash-object` 受 CRLF 影响产生假阴性 | 通过 Git Data API（blob→tree→commit→ref）推送，校验用原始字节算 SHA；本地 git 指针可能滞后，远端权威 |

### 10.3 本地管理文档

| 事项 | 以前 | 现在 |
| --- | --- | --- |
| 文档状态 | 早期草案、被裁剪设计、验收快照、当前计划混在根目录 | 当前有效文档在根目录，草案移入 `../历史归档/`，`../CareerLens文档导航.md` 是唯一状态真相源 |
| 教程方案 | 方案文档同时承担设计与执行状态 | `CareerLens零基础教程体系方案.md` 只讲设计原理；执行状态在台账 01/02/03/04 |
| 验收报告 | 过程记录很长 | 压缩为「留数据删过程」，作为当时快照保留，不改写历史数字 |
| AI 查阅 | 每次重新读目录、代码和管理文档 | 入口是 `AGENTS.md` → 本文件；工作区入口是 `../AI查阅导航.md` → `../CareerLens文档导航.md` |

---

## 11. 任务 → 先读什么

| 你要改/查什么 | 先读 | 然后读 |
| --- | --- | --- |
| 新增/修改 API | `api/router.py` → 对应 `api/routes/*.py` → `schemas/*.py` → `services/*.py` | `tests/` 对应测试、`docs/api-and-configuration.md` |
| 证据导入与去重 | `services/source_ingestion.py` → `services/evidence.py` → `models/evidence.py` → `ingestion/files.py` | `tests/test_source_dedup.py`、`tests/test_multiformat_parsing.py` |
| 档案、画像新鲜度、简介、简历与 STAR | `backend/app/api/routes/career_documents.py` → `services/career_documents.py` / `profile_state.py` → `models/career_documents.py`；STAR 草稿复用 `api/routes/profile_extensions.py` | `frontend/components/career-documents.tsx`、`backend/tests/test_career_documents.py`、`docs/product-capabilities.md` |
| 岗位收藏与分析历史 | `backend/app/api/routes/learning.py`、`api/routes/jobs.py`、`services/jobs.py` | `frontend/lib/use-workspace.ts`、`frontend/app/workspace/page.tsx`、`backend/tests/test_learning_progress.py` |
| Agent 外链 | `frontend/components/agent-message-body.tsx`、`frontend/lib/desktop.ts`、`desktop/src-tauri/src/main.rs` | `desktop/src-tauri/tauri.conf.json`、`desktop/scripts/test-install.ps1` |
| 画像与长期记忆 | `services/profile.py` → `profile_updates.py` → `graph/career.py` → `models/profile*.py` | `tests/test_atomic_profile_update.py`、`test_profile_correction_heuristics.py` |
| JD 匹配与排期 | `services/jobs.py` → `job_requirements.py` → `learning_path.py` → `models/job_analysis.py` | `docs/job-matching-and-planning.md`、`tests/test_job_intelligence.py` |
| Copilot / LangGraph | `graph/career.py` → `graph/checkpoint.py` → `services/citations.py` → `llm/provider.py` | `tests/test_profile_jobs_chat.py`、`docs/agent-and-retrieval.md` |
| 混合检索 / RRF / reranker | `retrieval/hybrid.py` → `retrieval/providers.py` → `retrieval/qdrant_store.py` → `retrieval/service.py` | `tests/test_qdrant_retrieval.py`、`examples/tutorials/lesson-05-rrf/` |
| Wiki 编译与版本 | `wiki/compiler.py` → `wiki/handles.py` → `wiki/tables.py` → `services/wiki_pages.py` | `tests/test_wiki_compile.py`、`tests/test_wiki_schema.py`、`05-Wiki知识组织.md` |
| 后台 Run / Worker / SSE | `runtime/store.py` → `runtime/worker.py` → `runtime/operations.py` → `api/routes/runs.py` | `models/run.py`、`components/run-center.tsx`、`tests/test_run_runtime.py` |
| Agent 会话 / CLI / 调度 | `runtime/agent/store.py` → `scheduler.py` → `cli.py` → `pool.py` → `api/routes/agent.py` | `contracts/agent-runtime-v1.json`、`tests/test_agent_*.py`、ADR 0010/0011 |
| Agent 上下文与安全断点 | `runtime/agent/context.py` → `cli.py` → `api/routes/agent_internal.py` | 配对压缩、累计预算、已提交断点与未知模型中断 |
| 真实模型与写工具 | `runtime/agent/model.py` → `tools.py` → `agent_internal.py` → `contracts/agent-runtime-v1.json` | ADR 0012/0013、`tests/test_agent_gateway.py` |
| 多任务 / 团队邮箱 / 计划 | `runtime/agent/multi.py` / `schedule.py` → `api/routes/agent_multi.py` → `models/multi.py` / `schedule.py` | ADR 0015/0016、`tests/test_agent_multi_schedule.py` |
| 持久角色 / 工具收窄 | `runtime/agent/roles.py` → `api/routes/agent_roles.py` → `models/role.py`；网关 `api/routes/agent_internal.py` | ADR 0020、`contracts/agent-role-v1.json`、`tests/test_agent_roles.py` |
| 通知中心 / 任务搜索 | `runtime/agent/inbox.py` → `api/routes/agent_inbox.py` → `models/notification.py` | ADR 0021、`contracts/agent-inbox-v1.json`、`tests/test_agent_inbox.py` |
| MCP 准入策略 / 受控执行 | `runtime/agent/mcp_connectors.py` + `mcp_client.py` + `mcp_execution.py` → 网关 `agent_internal.py` → `api/routes/agent_mcp.py` | ADR 0022/0033、`contracts/agent-mcp-connector-v1.json`、`tests/test_mcp_client.py`、`tests/test_agent_mcp_execution.py`、`tools/mcp_sandbox_e2e.py` |
| 角色-计划联动 / 唤醒对账 | `runtime/agent/schedule.py` + `wake.py` → `api/routes/agent_multi.py` + `agent_wake.py` | ADR 0023/0024、`contracts/agent-wake-v1.json`、`tests/test_agent_role_schedule.py`、`tests/test_agent_wake.py` |
| 工作区文件 broker | `runtime/agent/file_broker.py` → `tools.py` → `contracts/agent-file-broker-v1.json` | ADR 0017、`tests/test_agent_file_broker.py` |
| 后台健康语义 | `runtime/heartbeat.py` → `worker.py` / `scheduler.py` → `api/routes/agent.py` | ADR 0018、`tests/test_runtime_heartbeat.py` |
| Agent 工作台 | `frontend/app/agent/page.tsx` → `frontend/lib/api.ts` → `/api/v1/agent/*` + `/runs/{id}/stream` | ADR 0019/0028 |
| 桌面自启 / 唤醒 | `desktop/src-tauri/src/autostart.rs` → `/settings` → `lib/desktop.ts`；`runtime/windows_tasks.py` | ADR 0025、`tests/test_windows_tasks.py` |
| 本地日志 / 备份 | `runtime/logs.py` → `worker.py`/`scheduler.py`；`runtime/backup.py` → CLI | ADR 0027、`tests/test_runtime_ops.py` |
| 模型一致性验证 | `tools/openai_conformance_server.py` → `tests/test_agent_model_conformance.py` | ADR 0026 |
| 执行隔离 | `runtime/sandbox.py` → `tools/sandbox_probe.py` → `docs/evidence/` | ADR 0029、`tests/test_sandbox.py` |
| 沙箱执行接线 | `scheduler._spawn_in_container` + `sandbox.popen` + `tools/sandbox_stage.py` | ADR 0029/0031、`tests/test_scheduler_sandbox.py`、`docs/evidence/sandbox-run-e2e.json` |
| MCP 容器内执行验收 | `tools/mcp_sandbox_e2e.py` → `sandbox.popen` → fixture MCP server | ADR 0033、`docs/evidence/mcp-sandbox-e2e.json` |
| 任务重跑 | `runtime/agent/multi.retry_task` → `POST /agent/tasks/{id}/retry` → `/agent` 任务树 | ADR 0032、`tests/test_agent_multi_schedule.py` |
| 通知投递 | `desktop/src-tauri/src/notifications.rs` → `lib/desktop.ts` → `/agent` | ADR 0030 |
| 桌面宿主 / daemon 控制 | `desktop/scripts/start.ps1` → `desktop/src-tauri/src/daemon.rs` → `runtime/daemon/__main__.py` → `lifecycle.py` | `desktop/README.md`、`docs/desktop-and-agent.md`、`contracts/daemon-control-v1.json`、`desktop/scripts/build-frontend.mjs` |
| 安装版与私有设置 | `desktop/scripts/stage-runtime.py` → `desktop/src-tauri/tauri.bundle.conf.json` → `runtime/daemon/private_session.py` / `model_settings.py` | `.github/workflows/desktop-release.yml`、`desktop/scripts/test-install.ps1`、`desktop/scripts/test-installed-ui.mjs` |
| MCP 工具 | `mcp/server.py` → `services/*` → `security/auth.py` | `tests/test_mcp.py`、`07-A-MCP服务与ACP对照.md` |
| 隐私与删除 | `services/privacy.py` → `models/account_deletion.py` → `runtime/index_outbox.py` | `tests/test_auth_privacy.py`、`docs/integrations-and-security.md` |
| 测评题库与计分 | `backend/app/assessment/data/*.json` → `assessment/loader.py` → `assessment/scoring.py` → `api/routes/assessment.py` → `services/assessment.py` | `docs/assessments.md`、`tests/test_assessment_instruments.py`、`frontend/components/assessment-*.tsx` |
| GitHub 令牌导入 | `connectors/github.py` → `api/routes/connectors.py` → `connectors/registry.py` → `components/import-hub.tsx` | `docs/github-token-import.md`、`tests/test_github_connector.py` |
| 评测 | `evaluation/runner.py` → `evaluation/regression.py` → `eval/` | `docs/evaluation-and-operations.md`、`lesson-06-eval/` |
| 前端页面/样式 | `frontend/app/page.tsx` 或 `workspace/page.tsx` → `globals.css` → `components/` → `lib/api.ts` | `frontend/AGENTS.md`、Next 本地 docs |
| 教程站发布 | `docs-site/index.html` → `_sidebar.md` → `build.py` → `test_build.py` | `.github/workflows/docs-pages.yml` |
| 改教程正文 | `tutorials/README.md` → 对应篇章 → `tutorials/更新记录.md` → `docs-site/build.py` | `../CareerLens教学项目台账/06-教程写作与验收规范.md` |
| 找配合教程的思考题 | `../CareerLens教程思考题集.md`（62 题：47 技术题 + 15 道写进简历的表达题） | 对应篇章正文与源码 |
| 判断当前状态 | 本文件 §0 → `CHANGELOG.md` → `../CareerLens文档导航.md` | 台账 01/02/03、验收报告（仅历史数据） |

---

## 12. 不要先读 / 容易误判的地方

1. **不要从 `app.asar.extracted/` 或 `weknora-source/` 推断 CareerLens 实现**；它们是外部参考。
2. **不要把验收报告里的数字当当前值**；它们各自标注了当时版本。当前值看本文件 §0。
3. **不要把「Demo 默认可跑」理解成「真实模型已验收」**；真实模型/OCR/ASR 仍是 Issue #3 和 M-02。
4. **不要把 M5 写成工具账本当成完整沙箱**：`save_career_note` 只写数据库 artifact；OS 文件/网络 broker 与真实高风险工具仍未开放。
5. **不要把 M6/M8 当成已产品化**：多专家质量评测、系统级唤醒、通知与真实用户试学都未做；`skip/run_once` 只覆盖恢复后的策略，不覆盖睡眠唤醒本身。
4. **不要把「旧库迁移未验」写成「代码不支持迁移」**；迁移存在，但独立环境旧库验收待 Issue #2。
5. **不要把「加厚完成」写成「真人已学会」**；T-07/T-18 仍待独立试学。
6. **不要因为本地 `git status` ahead 就重推**；远端内容与 Actions 是权威，本地引用可能滞后。
7. **不要在教程里恢复「LangChain 项目没用」的说法**；00-6 已是 LangChain 入门，项目用 LangGraph 编排、LangChain 作为基础概念讲解。
8. **不要直接改 `docs-site/vendor/` 里的压缩资源**；除非先读 `VERSIONS.md` 并在 CI 验证。

---

## 13. 维护约定

- 新增/删除/重命名源码文件、教程篇章、文档或工作流时，更新本文件对应表格。
- 发生版本发布或行为变化时，更新 `CHANGELOG.md`，并在本文件 §10 写清「以前 → 现在」。
- 本地状态变化更新 `../CareerLens文档导航.md` 与台账；不要改历史归档和旧验收报告。
- 发现文档与代码不一致，先按 §1.1 定真相，再修导航，不把猜测写进文档。

---

## 14. 本导航的审计边界

- 本文件基于 2026-11-25 的本地工作树与远端公开交付记录整理；已排除 `.venv/`、`node_modules/`、`__pycache__/` 等缓存目录。
- 它描述的是**代码与文档在哪里、职责是什么**，不是运行时质量证明：真实模型、OCR/ASR、旧库迁移、真人试学的结论仍以台账 03 / Issue #2 / #3 为准。
- 若源码与本文件冲突，以源码为准并立即修正本文件；若状态与远端 Actions 冲突，以远端为准。
