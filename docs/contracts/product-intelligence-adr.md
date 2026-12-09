# ADR：产品级认知内核重构（M0 基线）

状态：Accepted（M0 冻结）｜基线：`70872b9418d557587f7d5e3155510027efdd6adc`｜分支：`stage/product-intelligence`

## 决策摘要

1. 采用模块化单体，不引入微服务、独立知识图谱服务或必需的新向量库。新认知内核位于 `backend/app/services/intelligence/`。
2. 有界重构认知生产权威：新增统一 `PersonalFinding`（候选/观察/假设）作为待审核认知的唯一权威；已确认知识仍以 `PersonalClaim/Version` 为唯一权威。旧的 `ChatInsight` 停止生产新候选，迁移为 Finding 并保留旧 ID/claim_id，旧表只读适配。
3. 分析任务优先复用现有 `ChatAnalysisJob/Run/Shard/Attempt/Coverage`；泛化无法消除单会话限制时一次性迁移到 `IntelligenceJob` 并封存旧 worker，不长期双写、不并行两套调度器。
4. 不重建原文权威：聊天、AI 导入、记录、访谈回答、实际行为仍在各自领域表。派生索引/检索视图可重建，不作为第二份事实。
5. 证据/权限/依赖统一到现有 `evidence_registry` + `personal_evidence_policy` + `personal_dependency`，重写其内部契约与版本判定，不新建第四套 Gate。
6. 能力等级 L0–L3 是运行协议：同一 `require_capability` 判定供 API/预览/派发/重试/结算/UI 使用；无报告不放行 L2/L3，L1 为隔离试验。
7. 本地优先；远程工作区在上传前显式提示。第三方正文、AI 回答、系统指令默认不进入本人自述。

## 唯一权威清单（实际路径）

| 概念 | 权威 | 现状→目标 |
|---|---|---|
| 聊天/AI 对话原文 | `app/models/chat_archive.py`（session/message/link）、`app/models/personal_profile.py`（PersonalImportMessage） | 保留；AI 导入适配共用解析协议 |
| 已确认个人知识 | `PersonalClaim` / `PersonalClaimVersion` | 保留为唯一已确认存储；新增公共确认事务 |
| 待审核认知 | `ChatInsight` → 目标 `PersonalFinding/Version` | 迁移 + 停旧写入 |
| 分析任务 | `ChatAnalysisJob/Run/Shard/Attempt/Coverage` → 目标 `Intelligence*` | 复用可泛化部分；必要时一次性迁移 |
| 证据引用 | `ChatInsightCitation` → 目标 `FindingCitation` | 保留精确 span/role/source_version |
| 依赖 | `app/models/personal_dependency.py` | 保留，重写版本契约 |
| 目标/计划/账本 | `personal_planning.py` / `personal_week.py` / `PersonalPlanLedger` | 保持原行为，只读统一 Gate |
| 复盘/产物 | `personal_reflection.py` / PersonalArtifact/Review | 保持权威，补精确输入版本 |
| 身份 | `ChatSourceAccount` / `ChatParticipantBinding` | 规范 scope、CAS、幂等 |

## 新旧入口迁移矩阵（目标）

| 旧入口 | 处理 |
|---|---|
| `services/chat_archive.py` 旧 scan 路径 | 兼容适配到持久 ImportJob；停止直接写入 |
| `services/personal_import.py` 各解析器 | 收敛为 `SourceAdapter`；保留 ChatGPT/通用/Markdown，新增 codex/claude/workbuddy |
| `services/chat_analysis.py` 抽取 | 委托统一内核；旧任务只读/迁移 |
| `services/personal_model.py` 旧 extraction | 委托统一内核；非提取任务保留 |
| `services/chat_insight_synthesis.py` | 降级为明确标注的 L0/L1 本地汇总 |
| 旧 REST 路由 | 适配统一服务，旧深链接可达 |

## 与规范的差异及原因

- M1-a（2026-12-09）已先完成 AI 聊天导入兼容 codex/claude/workbuddy，因用户明确强调且格式依据可本机核对；它属于 §5 / J1 的真实资料入口，不单独算产品完成。
- Claude Code 格式无本机真实样本，按公开约定实现并登记待校准；不冒充真实数据验证。
- 超大 WorkBuddy 单会话文件当前受 20 MB 上限拒绝，M4 提供拆分指引，不在 M1 静默截断。

## 里程碑与不变量

M0 基线 → M1 资料→自述 → M2 认知→访谈→变化 → M3 认知→建议→行动→复盘 → M4 完善与真实能力验证。
不变量 I01–I20 与验收 A01–Q08 以规范为准；每项须有可观察证据，`pass` 不从 collect-only 数量推断。
