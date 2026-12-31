# 数据模型与证据生命周期

核心原则：关于自己的结论不是一段独立生成的文字，而是能够回到用户授权来源的结构化记录。以下模型位于 [`backend/app/models/`](../backend/app/models/)，读者可以用来源 ID 从个人陈述、周计划、实际投入、复盘与导出追溯原始内容。

## 领域关系

```mermaid
flowchart LR
  U[User] --> R[PersonalRecord<br/>手写记录与版本]
  U --> B[ImportBatch / ImportMessage<br/>对话与微信存档]
  R --> E[Evidence<br/>来源与正文]
  B --> E
  E --> CL[PersonalClaim<br/>已确认个人陈述与版本]
  CL --> W[PersonalWeek<br/>可用时间 / 计划 / 实际投入]
  CL --> G[PersonalGoal / PersonalDecision]
  W --> RV[PersonalReview<br/>周期复盘]
  CL --> F[PersonalFinding<br/>认知条目与主题]
  RV --> AR[PersonalArtifact<br/>导出与草稿]
  E --> Q[Qdrant 索引]
  U --> T[ConversationThread]
  T --> C[ConversationMessage]
  CL -. 来源与用途 .-> D[PersonalDependency]
  W -. 来源与用途 .-> D
  RV -. 来源与用途 .-> D
```

这张图表达业务引用关系，不表示所有关联都由数据库外键直接约束。陈述正文、周行动清单与复盘输入快照中包含结构化数据，因此调用方仍须校验引用是否属于当前用户、是否仍有效。

| 对象 | 主要内容 | 作用 |
| --- | --- | --- |
| `Evidence` | 用户、来源类型/名称/外部 ID、正文、元数据、时间 | 唯一原始证据单元；长内容会分块 |
| `PersonalRecord` / `PersonalRecordVersion` | 正文、发生日期、来源说明、主体（`self` / `other`）、请求键与版本 | 手写记录的历史版本；修改不覆盖旧版本 |
| `PersonalImportBatch` / `PersonalImportMessage` | 批次、身份、内容版本、角色、分支、时间与正文 | AI 对话导出与微信存档的可回查条目；同名身份不自动合并 |
| `PersonalClaim` / `PersonalClaimVersion` | 主体键、值、适用范围、有效时间、隐私范围与允许用途 | 只有本人确认的内容才成为可被引用的个人事实 |
| `PersonalFinding` / `PersonalFindingVersion` | 陈述、类别、模态、立场、主题、支持/反例、来源清单与版本 | 个人认知条目；逐条确认、修订、拒绝或撤回 |
| `PersonalWeek` / `PersonalWeekVersion` / `PersonalWeekLog` | 本周可用时间、每日分钟、目标、行动、实际投入、完成项与结果 | 计划与实际投入分开保存，可回看当时依据 |
| `PersonalGoal` / `PersonalGoalVersion` / `PersonalDecision` | 目标优先级、成功标准、里程碑、选项、理由与决定时间 | 目标版本与决策上下文，参与计划采纳校验 |
| `PersonalReview` / `PersonalArtifact` | 周期快照、观察、下周调整；导出报告标题、内容、输入清单与来源引用 | 周/月/年复盘与可导出的个人说明书、规划报告、决策备忘录 |
| `PersonalDependency` | 父/子对象与版本、边类型、来源、角色、状态与失效时间 | 删除或撤回来源后立即沿依赖链传播，标记受影响的当前用途 |
| `AccessToken` / `AuditEvent` | Token 哈希/Scope、操作审计 | 权限与隐私操作追踪；不存明文 Token |

继承来的职业工作区对象（`ProfileItem`、`JobAnalysis`、`CareerReport`、`AssessmentResult` 等）与上述个人工作台数据共用同一账号、鉴权与隐私导出流程；其字段与规则见[画像、推荐与自陈探索](profile-and-recommendations.md)、[评分与学习路线](job-matching-and-planning.md)与[测评题库与许可](assessments.md)。

## 写入与派生

1. 文本、文件、平台导出或多模态转录先在 [`ingestion/`](../backend/app/ingestion/) 与 [`services/source_ingestion.py`](../backend/app/services/source_ingestion.py) 中解析，再由 [`services/evidence.py`](../backend/app/services/evidence.py) 标准化、分块并写入 Evidence。相同正文可共用一条 Evidence，同时保留多个来源定位；只有用户主动提供或授权导出的内容才应进入系统。
2. Evidence 数据库提交后建立 Qdrant 索引。两者不是分布式事务；若向量写入失败，数据库记录仍可能存在，可检查导入诊断并调用 reindex 修复。
3. [`services/personal_profile.py`](../backend/app/services/personal_profile.py) 与 [`services/personal_text_provenance.py`](../backend/app/services/personal_text_provenance.py) 区分本人、他人、AI 建议、系统指令与引用内容；只有用户确认的本人陈述才进入候选事实，每条候选都带来源引用、支持与反例、适用范围和未知项。
4. [`services/personal_week.py`](../backend/app/services/personal_week.py) 按 `capacity_minutes - spent_minutes - reserved_minutes` 计算「还可安排」。本周可用时间可与来源记录关联并保留版本；采纳行动时重读最新可用时间、目标与陈述版本，冲突时返回最新「还可安排」并要求重新选择。
5. [`services/personal_reflection.py`](../backend/app/services/personal_reflection.py) 在周期复盘时固定输入快照，生成可编辑的观察与下周调整；「导出与报告」从已确认内容生成草稿，导出 Markdown / JSON 时仍校验输入有效性。

## 用户纠正与依赖传播

用户在对话或复盘中表达偏好变化，不会直接覆盖已确认陈述。系统先生成待核对的认知候选或变更草案；批准后在同一个数据库事务内写入新版本并失效旧版本，拒绝则不改变档案。[`services/personal_dependency.py`](../backend/app/services/personal_dependency.py) 记录 `source_support`、`claim_projection`、`adopted_target`、`review_input`、`artifact_input` 等依赖边；来源撤回或删除时，依赖它的当前用途立即进入待重核状态，而真实已发生的投入日志不会被无差别删除。

删除 Evidence 或记录会清除受影响的过期派生正文与聊天回复。普通过期的历史复盘与导出报告可以继续查阅。整账号删除提交后停用账号并撤销全部 Token，回执报告向量和旧检查点清理进度。部署侧的备份和外部服务保留期使用各自的清理机制。 [接入、MCP 与安全](integrations-and-security.md)

## 可复现性与检查点

- 数据库 schema 由 [Alembic 迁移](../backend/migrations/)管理；Docker 的独立 migration job 先于 API/MCP 启动。
- Qdrant 索引是派生状态；变更 Embedding 维度或模型后，应使用新 collection 或重建索引，避免混合不同向量空间。
- `ConversationMessage` 是对话历史的来源。LangGraph 在本次请求中运行，旧版保存的 checkpoint 由隐私清理任务处理。
- 想检查某条个人陈述，按 `PersonalClaim → source_refs → Evidence` 路径核对原文与适用范围；想检查某项周计划，查看该周可用时间版本、计划预留与实际投入日志；想检查对话答案，则展开回答中引用的 Evidence 并查看检索诊断。
