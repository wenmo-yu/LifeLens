# M1 旧认知生产入口调用点矩阵

核查基线：`20f5a0d161f90a1ab1e60ae1942ee7341a073bf2`（树 `0719940246192326eaf842a907d92dfaf3be2ff9`）。
核查命令：`rg -n 'ChatInsight|ChatAnalysisRunInsight|ChatInsightCitation|chat-insight:|create_proposals|adopt_extraction|apply_candidate|import-item:|withdraw_source_claims|flag_source_claims|PersonalImportMessageSource|require_capability' backend frontend desktop`。
本矩阵登记每个旧入口的读/写/外发/清理/兼容/测试角色及 M1 最终去向。目标列中的“统一内核”指 `services/intelligence/*` + `PersonalFinding` + `PersonalClaim` 单一权威，不新增第二套业务逻辑。

## 生产写入口（必须停止旧写入）

| 文件:位置 | 角色 | 当前行为 | M1 目标 |
|---|---|---|---|
| `backend/app/services/chat_analysis.py::_store_candidates` | 写候选 | 按 kind+quote 归并后直接写 `ChatInsight`，并构造 Claim | 委托统一 Finding 服务；候选写 `PersonalFinding/Version/Citation/Effect`，旧 `ChatInsight` 不再新生产 |
| `backend/app/services/personal_model.py::adopt_extraction` | 写+采纳 | 按客户端 result digest/index 调 `apply_candidate` | extraction 分支转统一审核；非抽取任务保留 ModelTask |
| `backend/app/services/personal_model_adoption.py::apply_candidate` | 写业务实体 | preference/reflection 直接建 Claim；event/goal/decision/career/capacity 直接写业务实体 | 拆成 `confirm_finding`（只建知识）+ 显式 `project_finding`；兼容适配器保持旧按钮体验但委托同一事务 |
| `backend/app/services/personal_import.py::commit_source` (`create_proposals`) | 写候选 | 直接建 proposed Claim（第三条生产路径） | 转人工待核对 Finding，默认不自动建候选；原 proposed Claim 迁移封存 |
| `backend/app/services/chat_insight_synthesis.py` | 写综合 | 主题综合写 ChatInsight | 降级为标注 L0/L1 的只读本地汇总，M2 才接 L3 |

## 旧任务/执行器（保留历史回执，不再新生产）

| 文件 | 角色 | M1 目标 |
|---|---|---|
| `backend/app/models/chat_archive.py::ChatAnalysisJob/Run/Shard/Attempt/Coverage` | 执行+计费 | 历史只读；旧活动任务 cancel + requires_reauthorize，fence 推进；同一 Scheduler 只跑新认知 worker |
| `backend/app/runtime/agent/scheduler.py::_review_model_once` | 调度 | 增加独立认知 tick，与 review tick 分离；`chat_analysis.process_one` 旧 worker 停用 |
| `backend/app/services/chat_analysis.py::process_one` | worker | 停止生产新认知，历史任务保留只读 |

## 读/外发/消费端（必须接入新 Gate 与新权威）

| 文件:位置 | 角色 | M1 目标 |
|---|---|---|
| `backend/app/services/personal_inbox.py` | 读候选 | 改读 Finding；pending Claim 合并单一审核入口，独立人工 proposed Claim 仍显示 |
| `backend/app/services/personal_reflection.py::_chat_insight_snapshot` | 读外发 | 读 canonical refs 与 Claim fragments，修订前后校验版本/用途/依赖 |
| `backend/app/services/personal_profile.py::_validate_sources` | 校验 | `chat-insight:` 兼容解析迁移后的 Finding，不要求 Finding 已 confirmed 才能建 Claim（内部 proof 消除循环） |
| `backend/app/services/evidence_registry.py::_insight/_import_item` | 解析 | `chat-insight:<id>:<number>` 用真实映射（number 可能是 evidence_revision）；import 复合身份用有效来源边唯一定位 |
| `backend/app/services/personal_evidence_policy.py` | Gate | deny 不返回正文（K08 已实现），补 confirm_evidence 内部动作 |
| `backend/app/services/personal_dependency.py` | 依赖 | 按真实 `(owner,kind,id,version)` 传播，缺边 fail closed，不用 all([]) 猜测 |
| `runtime/agent/personal_tools.py`、timeline/assistant/interview | 消费 | 接入同一 Gate，删除原文/失效陈述不能当现行支持 |

## 清理/隐私（必须覆盖新旧副本）

| 文件 | 角色 | M1 目标 |
|---|---|---|
| `backend/app/services/privacy.py::export_user_data/delete_user_account` | 导出/删除 | 纳入 Finding/Job/Unit/Attempt/Coverage/decision receipt、旧兼容历史和依赖 |
| `backend/app/services/chat_archive.py::export_archive/purge` | 清理 | fence/锁账户，精确 source_changed/source_deleted 失效 Finding→Claim→派生 |
| `backend/app/services/personal_import.py::forget_batch/purge_batches` | 清理 | 以有效来源边为权威，最后一边删除才清正文/派生；不再用 content_hash 跨会话误删（K03 已修） |
| `backend/app/services/personal_record.py::edit_record/forget_record` | 清理 | 单题/单版本失效，不误伤独立事实 |
| `backend/app/services/personal_interview.py::answer_question/forget_interview` | 清理 | 单题 answer_revision 失效 |

## 测试引用（验证同一行为与新权威，不改失败断言）

`test_intelligence_journeys.py`、`test_intelligence_identity.py`、`test_intelligence_gate.py`、`test_intelligence_topics.py`、`test_intelligence_interview.py`、`test_intelligence_assistant.py`、`test_ai_chat_import_adapters.py`、`test_s8_c1_migration.py`–`test_s8_c5_capability.py`、`test_chat_lifecycle_s8.py`、`test_remediation_privacy.py`。

## 迁移不变量

- 单一权威：新候选只写 Finding，旧表历史只读/清理，route adapter 共同事务。
- 双时间：一个稳定 Claim 实体多个 fragment revisions，依赖精确到片段，不关闭全部历史区间。
- 循环消除：确认事务内先验原文，用事务内 typed proof 写 Claim，外部 API 不可构造 bypass。
- 删除语义：隐私删除不承诺无损降级，恢复旧授权不可继续，不复活已删除数据。
