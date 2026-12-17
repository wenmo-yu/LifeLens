# 业务权威与调用点矩阵（收敛实施记录）

基线：`baf6298`（PR #34 合并后），工作包 D 见第二 A 节，K12 派生副本擦除见第二 C 节，K01/F5 计划权威迁移见第二 D 节，K27/F9 owner 迁移状态门禁见第二 E 节，F8 备份恢复墓碑/epoch/授权保护见第二 F 节，F3 知识 provenance 分类迁移见第二 G 节，F6 旧 Advice 回执与 F7 旧授权审计退役见第二 H 节，K24 L3 综合独立性/发布前复核与 K25 本地召回池见第二 I 节，K26 访谈/反馈来源统一与 K29 账户清理/缓存/旧路由/桌面入口见第二 J 节，K12 目标/计划/决策生成文字字段级来源映射见第二 K 节，K12 导入暂存草稿 TTL 强制清理见第二 L 节，PR #36 全链路复核 R01/R05/R07/R08 整改见第二 M 节，R03/R04 计划权威整改见第二 N 节，R06/R10/R11 擦除血缘整改见第二 O 节，R13/R14 复盘周期与列表/Unicode 整改见第二 P 节，R12 建议回执证明整改见第二 Q 节。本文件记录《全系统业务契约与最终收敛实施总规范》K01–K29 各项的处置状态与真实调用点，作为唯一收敛台账，不再另建规范。

状态口径：**已修复并回归** = 代码改动 + 针对性/全量回归通过；**已核查保留** = 源码确认当前实现已满足，无需改动；**未完成** = 本轮未实施，按真实缺口如实列出，不宣称已闭合。

## 一、已完成（A 因果链 + B/C 关键项）

| 编号 | 处置 | 真实调用点 / 实现 |
|---|---|---|
| K03 | 已修复并回归 | `intelligence/adoption.py::decide` 现用 `versions[-1]`（本次新片段）登记 approved 证据，不再用 `versions[0]`（可能是保留片段）。 |
| K04 | 已修复并回归 | `personal_profile.py::upsert_from_finding` 对保留片段按 `src_revision` 调用 `personal_dependency.clone_edges` 继承合法边；`_supersede`、`decide_claim`、`flag_source_claims` 复制片段时同步克隆边并保留 `provenance`。 |
| K05 | 已修复并回归 | `personal_profile.py::_validate_sources` 的 `finding` 分支只接受 `confirmed`，`needs_revalidation` 不再通过确认。 |
| K06 | 已修复并回归 | `PersonalClaimVersion`/`PersonalFindingVersion` 新增持久化 `provenance` 列（迁移 `m6a1b2c3d4e5`，nullable 兼容旧行）。`provenance_of` 区分 `manual:`/`finding:`；`eligibility` 以对象持久化 provenance 为准，派生族（derived/model_derived/…）严格，`legacy_unknown` 仅对 NULL 旧行兼容。 |
| K07 | 已修复并回归 | 生产写入显式声明：`create_claim`→manual_independent/model_derived；`upsert_from_finding`→model_derived（独立自述 manual_independent）；`findings.create` 的 FindingVersion→model_derived。 |
| K09 | 已修复并回归 | `findings.invalidate_sources` 的 remaining 以 `~and_(kind, id)` 精确排除；并对**全部 revision** 的失效节点 citation 置 invalidated，避免历史 citation 残留 active。 |
| K10 | 已修复并回归 | `findings.erase_finding_bodies` 对**引用被擦来源的每个版本**无条件擦正文（不再以“还有其他 support”保留混合正文），符合 INV09 保守规则；独立自述与真实行动不经 Finding，天然保留。 |
| K11 | 已修复并回归 | `personal_profile.withdraw_source_claims` 只关闭引用该来源的**片段**并失效其下游边、保留历史；仅当 claim 无剩余 live 片段才软删；其他独立片段不受影响。 |
| K02 | 已修复并回归 | `personal_model.adopt_plan` 不再重置 `evidence_version="1"` 或整体覆盖 `input_revision_set`；保留稳定 evidence_version 并合并业务约束证据，避免覆盖内容编辑已继承的权威。 |
| K13 | 已修复并回归 | `action_drafts.verify_generation_receipt` 必须匹配本次采纳的 `manifest_fingerprint` 与任务记录的 fingerprint；缺 `generated_refs` 拒绝；建议版本以服务端记录为准（客户端仅作对照）。 |
| K14 | 已修复并回归 | `personal_model.adopt_plan` 清理 `saved_result` 前写入 body-free `generation_receipt`（task/operation/fingerprint/evidence/suggestion_revision），后续可核验。 |
| K08 | 已修复并回归 | `source_changes.propagate` 的 correct/reclassify 对任意非空精确版本 `invalidate_edge`（不再仅 decimal），非匹配即 0 行，不会过失效。 |

## 二、工作包 D（统一外发、任务、预算与发布）

| 编号 | 处置 | 真实调用点 / 实现 |
|---|---|---|
| K15 | 已修复并回归 | `operations.spec` 成为预览与派发共用的唯一 prompt/schema/版本定义；`analysis.preview` 每条 segment 返回 `shown`（遮盖后正文）、`evidence_digest`、`outbound_digest`、输入/输出/总上界；`JobPreviewRead`/路由完整透传；前端分析面板逐片段展示将发送/覆盖/不发送与真实文本。 |
| K16 | 已修复并回归 | `outbound.render` 产出两个摘要：`evidence_digest`（可见证据视图）与 `outbound_digest`（messages+schema+operation+prompt/schema/pipeline 版本+接收方+遮盖策略+预算上界）。`IntelligenceUnit` 冻结两者（迁移 `n7a1b2c3d4e5`），`Attempt.payload_hash` 记录真实 `outbound_digest`，coverage key 留在 Unit。 |
| K17 | 已修复并回归 | `extraction.validate` 改为在**遮盖后视图**定位引句：与 `[已遮盖]` 区间重叠即拒绝，再按 `redaction_map` 映射回原文码点并核对字符与 hash；来源解析改为 `require_current=True`。`worker._claim` 把 `redaction_map`/`shown_by_id` 传入校验。 |
| K18 | 已修复并回归 | `tokens` 提供保守输入上界（CJK 计 1 token、ASCII 2 字符 1 token + 消息开销）与输出上界 `min(模型上限, 剩余预算)`；`reserve = 输入上界 + 输出上界`，授权时冻结到 Unit；派发时再按剩余预算收紧，低于 `MIN_OUTPUT_TOKENS` 直接 `insufficient_budget`，不静默 clamp。 |
| K19 | 已修复并回归 | `worker._close_unit` 统一预派发终态（缺契约/预算不足/来源不可用/摘要变化），同步释放本租约与 Attempt 状态；`_refresh_job_state` 按当前授权版本聚合父状态；`_recover_leases` 恢复后同步聚合，避免长期 running。 |
| K20 | 已修复并回归 | `_aggregate_job_state` 穷举全部组合，未知混合一律 `partial_failed`，不再默认 `completed`；空集合显式 `failed`；`job_retry` 只重排 `failed/insufficient_budget`，`unknown` 需显式重新授权以防重复计费；`Attempt.reserved_upper_bound` 保留原始上界，实际 usage 单独记录。 |
| K23 | 已修复并回归 | `legacy_adapter.preview/job_preview/_authorize` 现在透传真实 `mode` 给 `analysis.preview`；预算超出 500–100000 明确报错而不是静默 clamp；`run_insights_page` 的 effect 改为读取 `FindingEffect` 回执（covered→reused、replayed→reused），不再由 status 猜测。 |
| §7 前端 | 已修复并回归 | L3 授权由 `window.confirm` 改为页内授权面板：展示接收方、输入/输出/总预算上界、有效期与逐条遮盖证据，未返回证据时明确提示“未预览不发送”；分析任务预览同样逐片段展示将发送文本与摘要。 |

最新补充（第六轮：K21/K22/K28）：

| 编号 | 处置 | 真实调用点 / 实现 |
|---|---|---|
| K21 | 已修复并回归 | `personal_evidence_policy.gate_model_evidence` 以同一 `resolve_ref` 门禁判定已解析来源；`analysis._verify_refs`、`verify_dispatch_live`、`synthesis.frozen_payload_view`、`publish_from_job` 均带 `action="model_context"`、真实 `purpose` 与接收方指纹调用它，不再有脱离统一策略的模型外发解析路径。 |
| K22 | 已修复并回归 | `personal_tools._manifest_refs` 按快照写入真实版本（record revision、goal/decision revision、claim version_revision、career dossier revision、ledger revision）；`action_drafts.create_draft` 以真实版本登记依赖边；`update_goal` / 决策决定与回访 / `write_dossier` / 每次 `_bump_ledger` 失效旧版本边并传播，使旧授权不再可用。 |
| K28 | 已修复并回归 | `analysis.authorize`、`synthesis.prepare_job`、`action_drafts.create_draft` 的 request_key 重放必须匹配 authorization fingerprint/level/purpose/budget、topic 与 manifest；不一致明确冲突，不再把旧对象当重放返回或覆盖既有草稿权威。 |

## 二 C、工作包 E（K12 隐私擦除派生副本核心已闭合，剩余边界见第三节）

| 编号 | 处置 | 真实调用点 / 实现 |
|---|---|---|
| K12 | 核心副本已修复并回归，剩余边界如实登记 | `findings.erase_finding_copies` 逐版本擦 `statement`/`limitation`/`scene_scope`（保留 citation 元数据与不可逆 hash），返回受影响 Finding；`personal_profile.erase_source_claim_fragments` 对所有引用被擦来源的 Claim 片段关闭并擦 `value`/`context_excerpt`，`manual_independent` 用户自述正文保留（引用来源片段仍关闭）；`source_changes.propagate(erase)` 对受影响 Finding 投影出的 Claim 片段同样关闭擦除，`forget_recoverable_source` 撤销匹配的 AgentRun/Task，并合并清理复盘/产物；`intelligence.erasure.erase_job_snapshots` 清除 L3 Job 冻结快照中受影响 findings 的正文、保留 refs/digest、将受影响在途 Job 标 `needs_reauthorize` 并把未终态 Unit 置 `superseded` 清租约（迟到结果不能发布、费用仍结算）；`personal_reflection.withdraw_projections` 对 `record_evidence`/`outcome_evidence`/`chat_insights` 命中也整体软删并清空快照/摘要/正文与关联产物；`chat_analysis.invalidate_messages(..., erase=True)` 由 `chat_archive._forget_messages` 在消息遗忘/删除或导入批次撤回时擦除混合来源 Finding/Claim 正文与 Job 快照，身份纠正路径保持仅失效不擦正文；`withdraw_evidence(erase=True)` 对部分来源被擦的 ChatInsight 清 statement/limitation/scope 并关闭派生 Claim。新增 `test_round7_erasure_copies.py` 3 项回归。 |

## 二 D、工作包 F（K01/F5 旧计划权威分类迁移，本轮已闭合）

| 编号 | 处置 | 真实调用点 / 实现 |
|---|---|---|
| K01 | 已修复并回归（F5 分类迁移 + 生产显式写入 + 对账） | `personal_planning.migrate_plan_authority` 对每个计划行分类：已有 `evidence_version` 的行只读校验真实依赖边与冻结 refs，不一致标 `authority_status=needs_review`（不重建 active 边）；无版本行仅在唯一、完整、一致的证据集合（冻结 refs 或唯一历史边组）下写稳定 `evidence_version`/`evidence_refs`，保留全部旧边状态，失效或混合边隔离待重核；多版本组、缺边、仅有 Advice/模型采纳痕迹、未知 provenance 一律隔离，不自动独立、不取最大值/默认 1 猜测；仅无引用、无边、无 advice、无模型任务 `applied_plan` 痕迹的计划显式 `manual_independent`；写 body-free `authority_migration` 标记保证幂等。`inputs_current` 对 `authority_status=needs_review` 直接 fail-closed；`plan_authority_summary` 只读汇总；`migration.reconcile` 增加 `plan_authority` 报告；`migration.run_upgrade` 串行执行计划分类并返回 `plan_authority`。生产写入显式：`save_draft` 新草稿声明 `manual_independent`/`evidence_version="1"`/`evidence_refs=[]`；`PlanRevisions` 容忍客户端回传 authority 元数据但忽略（服务端权威不接受客户端输入）；修复 `personal_model.adopt_plan` 与 `action_drafts.create_draft` 依赖边绑定草稿真实 `evidence_version`（原固定 `"1"`，继承版本 >1 时会错配）。新增 `test_round8_plan_authority_migration.py` 8 项回归（含非空旧库复用/失效边/多版本/模型痕迹/幂等）。 |

## 二 E、工作包 F（K27/F9 owner 迁移状态门禁，本轮已闭合）

| 编号 | 处置 | 真实调用点 / 实现 |
|---|---|---|
| K27/F9 | 已修复并回归（owner 级状态 + 启动对账 + 新生产门禁） | 新增 `OwnerMigrationState`（表 `owner_migration_states`，迁移 `o8a1b2c3d4e5`，additive）记录 `step`/`status`（ready/pending/failed）/`reason`/仅计数与计划摘要的 `report`，不存正文或凭据。`migration.py` 新增 `owner_migration_status`、`require_owner_ready`、`record_owner_state`、`reconcile_owner_state`、`reconcile_owner_states`、`mark_owner_upgrade_failed`：无状态行的新 owner 无旧资料时立即判 ready（不等其他 owner）；有未迁移旧 ChatInsight 或未分类旧 Plan 的 owner 判 pending 并持久化；旧 step 的 ready 行视为过期重算；pending/failed 行严格 fail-closed。策略选择**维护窗口（显式 `run_upgrade`） + 启动对账**：`Scheduler.startup` 改为调用 `reconcile_owner_states` 核对全部 owner 并落状态、只对 balanced 且计划无未分类的 owner 退役旧 run，pending owner 记警告并保持历史只读；不自动迁移不双写。新生产门禁统一调用 `require_owner_ready`：`analysis.preview/authorize/reauthorize_job/job_control(resume/retry/reauthorize)/job_retry`、`synthesis.build_authority/prepare_job/synthesize_local/synthesize_model`、`findings.create`、`planning.save_draft`、`action_drafts.create_draft`、`adoption.confirm_finding`、`personal_review_model._check`、Agent `store.submit_turn`（选材）与 `claim_agent_run`（已有带选材的旧 run 失败为 `owner_migration_required`）；`analysis.verify_dispatch_live` 对未 ready owner 返回 `owner_migration_required` 阻断派发。`run_upgrade` 成功写 ready 并返回 `owner_state`，不平衡写 failed 并抛错（CLI 捕获后在独立事务落 failed 状态）；CLI 新增 `--status` 与 `--reconcile-owners`。新增 `test_round9_owner_migration_gate.py` 6 项回归；两处旧测试按新规则先完成 owner 升级再发布。 |

## 二 F、工作包 F（K29/F8 备份恢复墓碑、data epoch、令牌授权与已派发费用保护，本轮已闭合）

| 编号 | 处置 | 真实调用点 / 实现 |
|---|---|---|
| F8/K29 | 已修复并回归（恢复保护 + schema/epoch 校验） | 新增 `RuntimeEpoch`（表 `runtime_epochs`，迁移 `p9a1b2c3d4e5`，additive）与 `runtime/epochs.py`（`bump_epoch`/`read_epoch`，`data`/`restore` 单调计数），在隐私删除（来源删除、账户注销、聊天遗忘、撤回 Claim）、来源变更 `correct/reclassify/unlink/erase`、令牌撤销、模型任务撤销、复盘排程授权撤销路径递增 `data` epoch；`backup()` 写入 `_backup_meta`（format/schema_revision/data_epoch/created_at），`verify()` 返回 `backup_meta` 但不计入业务表数。`preview_restore()` 新增 `schema` 兼容性、`data_epoch` 对比与回退标记、`account_tombstones`、`authorization_conflicts`（tokens/model_tasks/review_grants/agent_runs/schedules/jobs）、`billing_conflicts`（`intelligence_attempts` 已派发/结算/unknown 差异、`personal_decision_model_tasks` 已发生 usage 差异），并保留原有 deleted_rows/sensitive/disclosure_conflicts。`restore_snapshot()`：schema revision 不一致（除非显式 `migration_rollback`）拒绝；披露冲突与已派发费用回滚拒绝；恢复时回放当前库不可逆状态——软删墓碑整行覆盖（保留 deleted_at 与已清正文）、账户注销墓碑保留 `run_scopes` 最大代号并从所有含 `user_id`/`owner_id` 表清除该账户快照数据、合并 `account_deletion_receipts`/`deletion_work`；凭证以当前目标 `access_tokens` 表为准（快照旧 token 不会复active，空白恢复时撤销/删除快照 token）；保留目标已撤销模型任务、已取消/失败撤销类 AgentRun、paused/disabled 调度（缺失则 disabled）、cancelled/expired/needs_reauthorize Job；恢复时对快照内 `intelligence_jobs/units` 非终态标 `needs_reauthorize`、`agent_schedules` 置 paused、非终态 AgentRun 取消（区分 personal_selection 与一般授权），不修改任何 Attempt 计费记录；合并 `runtime_epochs` 取最大值并同时递增 `data` 与 `restore`，最后移除 `_backup_meta`。CLI `--allow-deleted`/`--allow-sensitive` 仅作显式确认，不再能复活墓碑；schema/billing/disclosure 冲突始终阻断。新增 `test_round10_backup_tombstones.py` 6 项回归（schema 拒绝、data epoch 不回退、墓碑+当前 token 胜出、账户注销墓碑清除与回执保留、撤销授权与已派发费用阻断、来源变更递增 epoch），更新旧测试期望为墓碑保留；在真实迁移库（107 表、head `p9a1b2c3d4e5`）完成备份/预览/恢复演练。 |

## 二 G、工作包 F（F3 旧 Claim/Finding 知识 provenance 分类迁移，本轮已闭合）

| 编号 | 处置 | 真实调用点 / 实现 |
|---|---|---|
| F3/K06 数据分类 | 已修复并回归（分类迁移 + 隔离 + 生产显式写入） | `migration.migrate_knowledge_provenance(db, owner)` 对 owner 的全部 `PersonalClaimVersion` 与 `PersonalFindingVersion`（当前与历史）分类且幂等：有效显式值不覆盖；`finding:`/`chat-insight:` 引用或 Finding `claim_id` 血缘 → `model_derived`（严格派生，缺边即 `dependencies_invalid`）；原始来源引用（`record:`/`import:` 等）仅当每条引用都有精确匹配的既有依赖边（任意状态，不新建/不复活边）时 → `source_attested`，缺任一边 → `legacy_unknown`；纯 `manual:` 引用且无 Finding 血缘、或空引用且无血缘 → `manual_independent`；`manual:` + 来源混合只能是 `source_attested` 或 `legacy_unknown`，不得独立；Finding 版本仅在自身有持久化 `FindingCitation` 时 → `model_derived`，无精确 citation 的历史快照 → `legacy_unknown`；未知显式值归为 `legacy_unknown`。`migration._write_once` 对迁移生成的 Finding 版本显式写 `model_derived`（当前陈述）/`legacy_unknown`（无精确 citation 的历史快照）；`adoption.decide` 的 review 版本与 `chat_analysis.decide` 的 Claim 版本显式写 `model_derived`；`personal_profile._claim_provenance` 将 `chat-insight:` 亦判为 `model_derived`。运行时 `personal_dependency.eligibility` 对迁移持久化的 `legacy_unknown` 返回 `legacy_quarantined`（不再走 NULL 兼容分支），`selected_claims`/`personal_evidence_policy`（`evidence_registry._claim` 透传 `provenance`）均拒绝当前使用；`decide_claim` 对隔离片段确认明确报错并引导新建独立陈述/从认知中心重新确认（拒绝/撤回仍允许）；空引用+无血缘的新旧陈述仍按人工独立。`migration.knowledge_provenance_summary` 只读汇总；`reconcile` 增加 `knowledge_provenance`；owner 就绪与 `run_upgrade` 完整性要求 `knowledge_provenance.unclassified == 0`；启动对账 owner 范围增加 `PersonalClaim`/`PersonalFinding` owner；`OWNER_STATE_STEP` 升级为 `f3-knowledge-provenance-v1`；`run_upgrade` 串行执行分类并返回 `knowledge_provenance`。新增 `test_round11_knowledge_provenance.py` 4 项回归（分类/幂等/不造边、隔离与无假确认、失效边保留与派生缺边拒绝、迁移 Finding 历史显式 provenance）。 |

## 二 H、工作包 F（F6 旧 Advice 回执 + F7 旧授权审计与退役，本轮已闭合）

| 编号 | 处置 | 真实调用点 / 实现 |
|---|---|---|
| F6 | 已修复并回归（回执追溯 + 显式隔离 + 生产显式契约） | `migration.migrate_advice_receipts` 与 `advice_receipt_summary`：对 owner 的计划 `advice` 和全部 `PersonalDecisionModelTask` 幂等分类。计划 Advice 的旧 `generation_receipt` 仅当能匹配真实服务端任务/运行（owner、状态、operation、manifest/选材指纹、实际证据列表）时才归一化为 `verified: true, source: server_task` 回执；无回执但可经模型任务 `applied_plan`/`adopted_plan_id` 唯一追溯时建立 verified 回执并补齐 `manifest_fingerprint`/`generation_source=model_task`；无任何可证明来源（含伪造 task_id、客户端自报 verified 字典）一律清空回执并标 `generation_source=legacy_unknown`，不冒充模型建议；已有 `generation_source=local_deterministic` 且无回执保留本地确定性；新生产写入 `receipt_contract=f6-advice-receipt-v1` 视为已契约行。任务侧：新任务在 `personal_model.authorize`/`personal_decision_model.authorize`/`personal_review_model.queue` 写 `receipt_contract` 标记；旧任务仅当自身 `saved_result` 的 `result_digest` 校验通过且能取得证据列表（`evidence_refs` 或 plan_options `revisions`+`week` 重建）或 `applied_plan` 指向计划证据、或既有回执绑定本任务 id/operation/fingerprint 与证据列表时，才归一化写 verified 回执；否则写入 body-free 的 `{verified:false, source:legacy_unknown}` 标记覆盖任意旧客户端字典；无输出证据的任务标记 `no_advice`。`verify_generation_receipt` 任务分支仅在 `saved_result` 摘要匹配时使用其结果，否则接受服务端归一化的 verified 回执（可跨越旧结果正文被清除），伪造/未验证回执仍拒绝；`_server_suggestion_revision` 同步支持已持久化回执；`personal_model.recover` 仅在 `saved_result` 与服务端 `result_digest` 匹配时返回结果；`adoption` 计划采纳回执补 `verified/source/fingerprint=task.fingerprint`。`reconcile` 增加 `advice_receipts`；owner 就绪与 `run_upgrade` 要求 `unclassified == 0`；`run_upgrade` 串行执行并返回 `advice_receipts`。新增 `test_round12_f6_f7_migration.py` 3 项回归（F6 两项分支/幂等/伪造拒绝/清除结果后仍可验证）。 |
| F7 | 已修复并回归（旧授权审计 + 未发退役 + 费用历史保留 + 运行时 fail-closed） | `migration.migrate_legacy_authorities` 与 `legacy_authority_summary`：对 owner 的 `IntelligenceJob`/`IntelligenceUnit`/`IntelligenceAttempt`/`AgentRun` 审计。Job 冻结契约完整性要求 `authorization_fingerprint`、`policy/prompt_version/schema_version/pipeline_version`、`authorization_expiry`、`target_snapshot.target_refs`、非 L3 的 `unit_digests`（L3 的 `payload_digest`），以及当前 revision 非终态 Unit 的 `outbound_digest`/`evidence_digest`/`input_upper_bound`/`output_upper_bound`/`reserve_upper_bound`。未具备契约的在途/可派发 Job 置 `needs_reauthorize` 并在 `selection.contract_migration` 落 body-free 标记，非终态 Unit 置 `needs_reauthorize` 并清租约/fence；未发送的 held Attempt 取消，已发送未结算的 held Attempt 保守置 `unknown/unknown_result`，已结算/已取消/已 unknown 的费用记录原样保留不篡改。终态旧 Job 保持状态与 Attempt 历史，仅落 `legacy_terminal_history` 标记，重复迁移幂等。AgentRun：活跃（queued/interrupted/running/waiting_confirmation）中带 `personal_selection` 但缺 `personal_snapshot` 或 `personal_history_confined` 的旧运行由 `runtime.store.end` 置 `failed`、`error_code=legacy_contract_required`（payload 清空），有效当前运行不动；`runtime/agent/store.claim_agent_run` 在领取时对同形旧选材运行同样 fail-closed，禁止重播。`runtime/agent/scheduler` 的 worker `_claim` 以 `_missing_contract` 完整校验 Job/Unit 契约（不再只查 `outbound_digest`），缺失即 `needs_reauthorize/missing_outbound_contract`。`reconcile` 增加 `legacy_authority`；owner 就绪与 `run_upgrade` 要求 `active_legacy == 0`；`run_upgrade` 串行执行并返回 `legacy_authority`。新增回归覆盖未发退役、已发费用保留、终态历史不动、幂等、调度领取与 Agent 领取双重 guard。 |

## 二 I、工作包 C（K24 L3 综合独立性与发布前复核 + K25 本地召回池，本轮已闭合）

| 编号 | 处置 | 真实调用点 / 实现 |
|---|---|---|
| K24 | 已修复并回归（来源族独立性 + 反例降级 + 发布前复核） | `source_refs.resolve` 返回服务端计算的 `origin_group`（聊天按逻辑会话 `session.source_key`、导入按消息 `identity`、记录/访谈/复盘按各实体，重复导入同身份归一族）与真实 `observed_at`；`synthesis.build_manifest` 对每条 citation 重新解析来源（`require_current=True`，解析失败不再猜测）并带出 `origin_group`/`observed_at`/`scene_scope`，主题记录 `topic_revision`。`_independent` 要求至少两个不同来源族、至少两个不同精确证据区间，且场景/时间不构成同一情形（同一小时内的真实事件时间仍视为同一情形），同一会话多条消息不再被当成独立来源。`validate_model_output`/`publish_from_job` 用实际采纳的支持子集重算独立性；缺独立支持或仅单条支持降级 `hypothesis` 并写入 `_INSUFFICIENT_LIMIT` 与待核对问题；快照存在反例但输出未采纳任何反例且未在 limitations/questions 说明时，降级 `hypothesis` 并写入 `_COUNTER_OMITTED_LIMIT` 与反例追问（`_apply_evidence_caveats`）；综合版本的 `limitation` 持久化待核对问题，结构化 `scope` 仍保存于 `scene_scope`。`synthesis_refs` 冻结 `origin_group`/`observed_at`/`scene_scope` 供任务发布复核。`publish_from_job` 发布前重验当前主题 active 且版本 `topic_revision` 未变、每条快照 Finding 仍为本人当前 revision 且未被拒绝/撤回、非派生综合来源、仍归属该主题，并继续经 `gate_model_evidence` 复核采纳来源；任一变化明确拒绝（旧综合仅可作为历史，不能写入当前结论）。已派生观察/假设（pipeline 为 L3/local synthesis）在 `build_manifest` 仍被排除，不能再次充当独立原始证据。前端候选列表补充作用域有效期与同内容其他来源数量。新增 `test_round13_k24_k25_synthesis_recall.py` 4 项 K24 回归。 |
| K25 | 已修复并回归（真实分页池 + 范围披露 + 作用域去重） | 修复 `personal_tools.search_personal_sources` 返回 `next_offset`/`limit`（此前缺失导致 `context.recommend` 第一页后即停止扫描的缺陷）；`context.recommend` 现在确实按有界页扫描当前可用来源池（`page_size=MAX_SEARCH`、`max_pool=page_size*8`），统计 `pages_scanned/scanned/available_total/truncated`。候选去重键纳入 label、有效期起止与隐私范围，同文不同时间作用域不再被折叠丢失；每个 label 保留上限提高到 4 条以保留不同作用域的相关项；每条候选带 `scope`（label/valid_from/valid_to/known_at/time_basis/purpose/privacy_scope）与 `duplicate_group`。返回 `search_scope` 明确 `mode=local_keyword`、`is_semantic_search=false`、来源类型、分页/上限、扫描量、截断标记、去重数、返回量、`excludes_pending_review` 与说明文本（本地关键词匹配、仅当前可用有权限来源、不代表全部历史或语义理解）。前端 `RecommendSearchScope`/`AssistantCandidate` 类型与 `app/agent/personal-briefing.tsx` 展示真实召回范围（扫描量/总量/页数/上限/截断提示/去重数）与候选作用域、同内容其他来源数量。新增 2 项 K25 回归（超过单页的来源池真实跨页扫描并披露范围与 `next_offset`；同文不同有效期作用域均保留）。 |

## 二 J、工作包 C/F 剩余（K26 访谈/反馈来源统一 + K29 账户恢复清理、缓存、旧路由与桌面入口，本轮已闭合）

| 编号 | 处置 | 真实调用点 / 实现 |
|---|---|---|
| K26 | 已修复并回归（访谈问题绑定/状态/版本 + 反馈修订撤回 + 复盘事实与假设分层） | `personal_interview.py`：问题新增显式 `status`（open/answered/skipped/superseded/withdrawn）、`origin`、`binding`（服务端由 `interview_policy.current_candidate_map` 复核后复制的 `candidate_id/topic_id/topic_revision/trigger/relations/finding_revisions/evidence_refs/pipeline`）、`answer_revision`、`state_history` 与 `question_contract=k26-interview-v1`；`InterviewInput.candidate_ids` 仅作为候选 id，绑定由服务端重算复制，未知/已失效候选 409；自定义问题标 `manual_independent`，模型追问标 `model_derived`。`answer_question` 把答案保存、`answer` 版本递增、状态转换与 `interview_policy.accept_answer` 放在同一事务与同一答案版本（路由不再二次调用）；相同内容重保存为幂等 no-op，不产生新版本/重复 Finding；答案修正继续经 `SourceChange(correct)` 标记旧 Finding `needs_revalidation`，清空答案经 `SourceChange(erase)` 擦除副本；新增 `DELETE /personal/interviews/{id}/questions/{qid}`（`withdraw_question`）删除问题并以 `interview_answer` erase 擦除派生 Finding/Claim/任务副本，保留 body-free 状态墓碑；`completed -> active` 为显式重新打开；`question_candidates` 只使用 `confirmed` Finding（`needs_revalidation` 旧候选自动消失），排除已回答候选并返回 `linked_question`；`refresh_interview_questions` 对绑定 Finding revision/状态或主题 revision 已变化的 open/skipped 问题持久标 `superseded` 并拒绝继续回答；候选生成与旧问题失效均带主题关系版本、触发条件、语义关系与精确证据引用。`reflection_loop.py`：新增 `revise_feedback`（同 `feedback_id` 生成 revision+1，旧 revision 经 `SourceChange(correct, review_feedback)` 使旧 Finding 待复核，新版本从同一 Finding 入口生成带精确 revision 的候选）与 `withdraw_feedback`（逐 revision 软删并 `SourceChange(erase)` 擦除派生副本）；`change_summary` 仅返回每个 feedback 当前 revision，并明确分层 `original_plan`/`actual_logs`（`is_fact=True`）/`user_feedback`/`model_inferred_causes`（`is_fact=False`, `enters_formal_knowledge=False`, 永不自动写 Finding）/`model_suggested_adjustments`/`user_suggested_adjustments`；API 增加 `POST /personal/intelligence/review-feedback/{id}/revision` 与 `DELETE /personal/intelligence/review-feedback/{id}`，前端复盘反馈支持修正与撤回并展示状态。`personal_reflection.py`：`_snapshot` 增加 `snapshot_meta`（`contract=k26-reflection-sources-v1`、`known_at`、`valid_from/valid_to`、五类来源 `layers`、`record_cutoff=recorded_at<=known_at`），`_record_evidence` 按 cutoff 过滤后来才录入的记录，历史周期不把后来知识冒充当时已知；`create_review/revise_review` 为当前 revision 登记精确 `review_input` 依赖边（claim/goal/decision/plan/record/finding）；`generate_artifact/create_analysis_artifact/edit_artifact` 写入 `source_contract`/`source_provenance`/`source_layers`/`model_inference` 并为每个输入登记 `artifact_input` 精确依赖边（编辑保留旧版本来源标记，失效来源不可被编辑洗白）；`require_review_sources` 对非当前契约或依赖失效 fail-closed；`check_artifact_export` 对非当前契约/历史来源不明/依赖边失效/继承失效 lineage 拒绝导出，不再仅凭 ID 集合判断有效；`review_freshness` 返回 `source_contract`/`dependencies_current`。`migration.py`：新增 `migrate_reflection_sources`/`reflection_source_summary`，旧访谈问题补显式状态与 `binding.provenance`（模型来源 `model_derived`/其余未知标 `legacy_unknown`）、旧复盘与旧产物落 `snapshot_meta.contract=legacy_unknown` / `source_contract=legacy_unknown` 且不造边，幂等返回终态计数；`reconcile` 增加 `reflection_sources`，owner 就绪与 `run_upgrade` 要求 `unclassified==0`，启动对账 owner 范围加入访谈/复盘/产物/反馈，`OWNER_STATE_STEP` 升为 `k26-reflection-sources-v1`，`run_upgrade` 串行执行并返回 `reflection_sources`。新增迁移 `q0a1b2c3d4e5` 将 `personal_dependencies.parent_id/child_id` 与 `finding_effects.effect_key` 加宽至 192（复合来源 id `<interview_id>:<question_id>` 超过原 64 字符，SQLite 未强制但 PostgreSQL 会拒绝；精确 id 不截断）。保留边界：旧 Goal/Decision/Plan 没有独立历史版本表时沿用既有 goals_before/created_at/周期窗口口径；旧复盘/产物迁移后标记来源不明，只能作为历史读取或重新生成新版本。 |
| K29 | 已修复并回归（账户注销清理、禁止缓存、旧 facade 委托与桌面启动对账；F8 备份恢复已在第二 F 节闭合） | 账户恢复/注销：`privacy.delete_user_account` 清理统一依赖图（`PersonalDependency`）与 `OwnerMigrationState` 并记入 `deleted_counts`，与既有 F8 墓碑/epoch/备份恢复保护共同确保注销后不可由备份复活；`legacy_adapter.project` 增加 owner-ready 门禁；桌面 daemon `lifecycle.py` 在 schema 迁移后、启动 API/worker/scheduler 前调用 `migration.reconcile_owner_states` 落 owner 状态并对 pending 记日志，桌面私有会话仍通过统一鉴权且生产写入门禁 fail-closed。缓存：`main.py` 为 `/api/` 全部响应（含旧 CareerLens 路由）缺省写入 `Cache-Control: no-store` 与 `Pragma: no-cache`；前端 `scopedFetch`/`upload` 统一 `cache: "no-store"`（此前仅 localPersonalFetch/连接验证带 no-store）。旧路由：检查 `/personal/insights/*`、`/personal/assistant/balanced-context` 可达旧 facade——`intelligence_interview.question_candidates` 委托 `interview_policy.question_candidates`（保留 `topic_key`/`cognition_revision` 兼容别名）、`intelligence_topics.topic_timeline` 委托统一 Finding/TopicMembership `topics.topic_timeline`；`intelligence_assistant.balanced_context` 实现移入 `intelligence/context.py`，旧模块只做委托；旧 CareerLens 职业兼容 API（`/profiles`、`/evidence`、`/jobs`、`/reports`、`/runs`、`/chat` 等）经核查保持既有独立职业域与鉴权，不写个人 Claim/Finding，新增全局 no-store 防止私人响应被缓存；对应旧测试迁移到统一 Finding 权威。新增 `test_round14_k26_k29_interview_reflection.py` 6 项回归（问题绑定/版本/失效/删除、未回答绑定问题失效、反馈修订撤回与五层来源、复盘/产物精确依赖/known_at/旧数据隔离、注销清理、旧路由 no-store），并更新 `test_intelligence_interview.py`/`test_intelligence_topics.py`/`test_intelligence_journeys.py`/`test_intelligence_switchover.py` 到新权威与返回字段。 |

## 二 B、已核查保留（源码确认满足）

- `personal_dependency.invalidate/invalidate_edge`：按 `(kind,id,version)` 精确传播，已满足 INV08。
- `personal_dependency.assert_registered`：非空 manifest 逐条精确匹配 active 边，已满足。
- `analysis`/`synthesis` 已有 per-unit `unit_digests`、L3 `payload_digest` 与授权指纹绑定、授权版本 Unit 唯一约束（PR #19–#22）。

## 二 K、工作包 E（K12 剩余边界：Goal/Plan/Decision 生成文字字段级来源映射，本轮已闭合本项）

| 编号 | 处置 | 真实调用点 / 实现 |
|---|---|---|
| K12 边界（2） | 已修复并回归（字段级来源映射 + 精确擦除，不做字符串匹配） | 新增 `personal_text_provenance.py`（`CONTRACT=k12-field-provenance-v1`、`normalize_sources`/`field_entry`/`merge_fields`/`matching_sources`/`keep_unchanged`/`redact_matching`/`sources_from_inputs`/`candidate_source_ref`、固定占位 `REDACTED_TEXT`）：来源按擦除节点身份 `(kind,id,version?)` 记录，不保存正文。`PersonalGoal`/`PersonalDecision`/`PersonalPlan` 新增 nullable JSON 列 `field_provenance`（迁移 `r1a1b2c3d4e5`，additive nullable 加列，旧行为 NULL 不猜来源）；`personal_planning.py` 新增 `set_generated_fields`/`erase_generated_text`/`_drop_provenance_prefixes` 与各对象字段读取/擦除路径：写入点包括 `personal_model_adoption.apply_candidate`（模型提取采纳的 Goal `title`、Decision `question` 绑定真实来源节点）、`personal_model.adopt_plan`（新生成行动 `title`/`expected_outcome` 绑定 `request.preview.inputs` 各来源，pinned 用户行动不标）、`personal_model.adopt_stage_plan`（阶段路线行动文本绑定预览输入）、`action_drafts.create_draft`（按冻结 manifest `refs` 绑定行动文本来源与 `model_derived`/`adopted_derived` 区分）；`GoalRead` 对应历史快照 `PersonalGoalVersion.snapshot` 同步保存 `field_provenance` 并在设置来源时更新当前版本快照。用户编辑：`update_goal` 改动 `title`/`success_criteria`/`milestones` 时丢弃对应字段来源，仅改结构字段则保留；`update_draft` 用 `keep_unchanged` 只保留值未变的字段来源，用户改写字段即失去来源；`adopt_career_learning` 继承已有字段来源；`decide` 清除 `rationale` 来源；`forget_goal`/`forget_decision` 清空来源。擦除：`source_changes.propagate(erase)` 与 `personal_profile._withdraw_claims` 触发 `erase_generated_text`，对 owner 当前 Goal/Decision/Plan 与全部历史 Goal 快照按 kind+id 匹配（不共享场景/不做子串删除），匹配字段清为固定占位 `（原内容已随来源删除）` 并把字段条目移入 `redacted`（保留仅 ID/原因的审计元数据，重复调用幂等）；保留独立自述、用户改写文本、目标 id/domain/priority/date、决策 options、行动 id/planned_minutes/week_start/depends_on 等业务骨架；受影响计划 `feasibility` 置 `needs_input`。`_withdraw_claims` 同步对 Claim 依赖边调用 `dependency.invalidate`，使引用该 Claim 的计划/目标 `inputs_current` 失效。新增 `test_round15_k12_field_provenance.py` 4 项回归（候选 Goal/Decision 来源与擦除、计划用户编辑保留字段来源与 Claim 删除擦除历史版本、目标历史快照擦除与用户改写保留、行动草稿 manifest 来源与擦除）。保留边界：历史旧行无 `field_provenance` 无法判断字段是否生成，不清洗也不猜测（保持历史可读）；该映射仅覆盖已追踪的机器生成文本字段，不扩张为任意未来文字形态。 |

## 二 L、工作包 E（K12 剩余边界：导入/聊天暂存草稿 TTL 强制清理，本轮已闭合本项）

| 编号 | 处置 | 真实调用点 / 实现 |
|---|---|---|
| K12 边界（1） | 已修复并回归（TTL 不再依赖用户列举任务，独立草稿仍不按正文哈希误删） | `chat_archive.purge_expired_staged` 改为返回清理任务数并补充契约注释：只按 owner + 过期时间 + 非终态任务身份定位，清空 `StagedMessage.text`、任务置 `expired` 并写 body-free 错误说明，保留 receipt 元数据；新增 `purge_expired_staged_all(db)` 跨 owner 批量执行。所有暂存数据访问路径在读取/写入前调用：`create_import_job`（导入新草稿前）、`preview_import_selection`、`commit_import_selection`、`staged_page`、`cancel_import_job`、`export_archive`（避免导出已过期草稿正文），`job_page` 原有调用保留。`AgentScheduler.tick` 增加 60 秒节流的 `purge_expired_staged_all` 后台维护调用（失败仅记日志不影响调度），使长期运行且无人列举任务时 TTL 仍被强制；`last_staged_purge` 为调度器实例状态。`_forget_messages` 的 K03 语义不变：正式消息删除不得按相同正文哈希清除其他会话/任务的独立暂存草稿；本轮清理只针对已过期任务，不扩大删除范围。新增 `test_round16_staging_ttl.py` 2 项回归（不列举任务时 `staged_page`/`export_archive` 也清空过期正文并保留 receipt 元数据；调度器 tick 跨 owner 清理过期草稿而未过期草稿正文保留）。 |

## 二 M、PR #36 全链路复核整改（R01/R05/R07/R08，本轮已闭合本组）

| 编号 | 处置 | 真实调用点 / 实现 |
|---|---|---|
| R01/K12/K29/F8 | 已修复并回归（旧 epoch 恢复默认拒绝） | `runtime/backup.restore_snapshot` 在所有恢复路径（含 `migration_rollback`）先比较快照与目标 `data epoch`：目标较新且无显式 `allow_epoch_rollback=True` 时直接 `BackupError`，不允许用 `--allow-deleted`/`--allow-sensitive` 或只递增 epoch 绕过；`preview_restore` 明确标注禁止回退，`main()` CLI 把 epoch rollback 加入无条件阻断；空白目标库没有当前不可逆状态，仍不宣称全局防复活。新增 `test_round10_backup_tombstones.py` 反例：旧快照不能恢复已忘记聊天正文/已擦计划文字，迁移回滚也不能越权，目标库字节保持不变。 |
| R05/K16/K24 | 已修复并回归（角色进入 wire 且双摘要绑定） | `intelligence/outbound.build_render_items` 成为预览、领取、派发前复核共用的唯一输入构造器，白名单保留 `role` 及 kind/source_id/version/span/subject/category/modality 等精确元数据；`render` 用同一批 items 生成 messages、`evidence_digest` 与 `outbound_digest`，角色不再只出现在可见视图而被 wire 丢弃。`worker._claim` 与 `before_dispatch` 从完整 typed ref 重新构造相同输入；`analysis.preview` 与 `synthesis` 预览同样改用共享构造器。分析/综合的 pipeline/prompt/schema 版本升至 `m1-extraction-3`、`synthesis-prompt-2`/`synthesis-schema-2`，旧授权不会沿用旧契约。新增 `test_round17_outbound_role_contract.py` 验证 counter/context 角色真实进入 provider messages，改角色会改变两个摘要，派发重渲染与预览摘要一致；相关流水线回归通过。 |
| R07/K19/K20 | 已修复并回归（重试只有一套规则） | `analysis.job_control(..., "retry")` 直接委托 `job_retry`，不再用旧的 150–600 粗估把 `unknown` 当可重试；`job_retry` 只重排 `failed`/`insufficient_budget` 且限定 `authorized_revision == job.revision`，`unknown` 明确提示可能已产生费用并要求重新授权；旧 facade 同样经由统一端点。新增 `test_round17_retry_budget.py`：控制入口与 `job_retry` 同样拒绝 unknown，旧授权 revision 的 failed unit 不会被重新排队。 |
| R08/K18–K20 | 已修复并回归（预算上界与迟到结算） | `tokens.output_upper_bound` 对非正 `budget_remaining`/`model_max` 返回 0，不再把 0/-1 过滤掉后继承模型上限；派发前 `StaleInput` 把 Attempt 取消、Unit 置 `needs_reauthorize` 并同步聚合父 Job 状态；迟到但真实的 provider usage 即使被 fence 拒绝仍结算为 `settled` 并记录实际输入/输出，仅释放自己持有的 lease，结果永不发布。更新 `test_intelligence_resilience.py` 期望并新增 0/负数预算回归，全量后端 918 通过。 |

## 二 N、PR #36 全链路复核整改（R03/R04 计划权威，本轮已闭合本组）

| 编号 | 处置 | 真实调用点 / 实现 |
|---|---|---|
| R03/K02/K22 | 已修复并回归（冻结认知与可变账本约束分离） | `personal_planning.PLAN_CONSTRAINT_KINDS` 明确 `capacity`/`ledger` 是可变排期约束；`_cognition_refs` 只把其余精确引用视为不可变认知权威。`inputs_current`、`activate`、`change_status(resume)` 只校验认知依赖边的 active 状态，容量/账本继续由 `_validate` 以当前 revision 做资源 CAS；激活与暂停仍合法地 bump ledger，不再注销自己的认知授权。`activate` 对 `authority_status=needs_review` 无条件 fail-closed；派生计划若只有 capacity/ledger 而无认知引用不能激活。`_commit_activation` 在保留 evidence/provenance/advice/evidence_version 的同时保留 `authority_status`/`authority_migration`，隔离标记不因激活被洗白。新增 `test_round18_plan_authority_split.py`：模型方案保存→激活→实际投入→暂停→恢复在账本连续 bump 后成功；认知边失效仍阻断恢复但不阻断暂停；隔离计划不能激活。 |
| R04/K01/K02/K14/K27 | 已修复并回归（职业与阶段入口共用计划权威） | `adopt_career_learning` 纳入学习步骤前调用 `inputs_current`，隔离/失效来源不能借职业入口洗白；`activate_career_learning` 对已有计划先做同一 current-use 判定，全新计划不再写空 `input_revision_set={}`，而是显式 `manual_independent`/`evidence_version=1`/空 `evidence_refs`。`personal_model.adopt_stage_plan` 不再只写字段 provenance：按预览输入注册真实 goal/claim/decision/record/career 依赖边，写入 `evidence_refs`/`provenance`/`advice`，`generation_receipt` 只复用已 verified 的服务端回执，否则明确 `local_deterministic`，不伪造模型证明；生成行动文字继续绑定同一批来源。新增职业学习激活权威回归，计划/模型/行动草稿/迁移/字段 provenance 相关回归通过。 |

## 二 O、PR #36 全链路复核整改（R06/R10/R11 擦除血缘，本轮已闭合本组）

| 编号 | 处置 | 真实调用点 / 实现 |
|---|---|---|
| R06/K08–K12 | 已修复并回归（擦除按完整节点闭包传播） | `source_changes.propagate(erase)` 把原始 source 节点与被擦出的 `finding`/`claim` 中间节点合并为 `field_nodes`，再调用 `planning.erase_generated_text`；`personal_profile.withdraw_source_claims` 关闭片段时也调用同一字段擦除并把计数写回结果，再由 propagate 汇总，避免中间 Claim 删除留下生成计划文字。`personal_profile._withdraw_claims` 继续对 Claim 依赖边失效。新增 `test_round19_erasure_closure.py`：原始 record → Claim → Plan 字段在 one transaction 内清空，保留行动 id/分钟数；全量隐私与字段来源回归通过。 |
| R10/K08–K11 | 已修复并回归（历史引用不误伤当前版本） | `findings.invalidate_sources` 先收集所有含 active 命中的 Finding 以清理**每个 revision**的死节点 citation，再只用 `FindingCitation.finding_revision == PersonalFinding.current_revision` 的命中决定当前状态/撤回/下游投影；v1 引 A、v2 引 B 时删 A 只使历史 citation invalidated 且 v2 保持 confirmed，删 B 才撤回当前版本。新增同文件反例。 |
| R11/K12/K26 | 已修复并回归（生成问题正文随来源擦除） | `interview_policy.erase_generated_questions(db, owner, grouped)` 按 binding 的 `evidence_refs`/`finding_revisions` 精确匹配被擦节点，只清理 `origin=model` 或 `local_aggregation`/`model_derived` 生成问题的 `prompt`/`binding`，写 `prompt_erased` 与 `state_history.reason=source_erased` 并置 `superseded`；用户自写问题与已保存答案保留为独立来源。`source_changes.propagate(erase)` 调用该入口并汇总计数。新增生成问题/用户问题混合访谈反例。 |

## 二 P、PR #36 全链路复核整改（R13/R14 复盘周期与用户价值边界，本轮已闭合本组）

| 编号 | 处置 | 真实调用点 / 实现 |
|---|---|---|
| R13/K26 | 已修复并回归（指定复盘按周期隔离，导出逐层披露校验） | `reflection_loop.change_summary` 在 `review_id` 存在时先读取该复盘并以其 `period_start`/`period_end` 为边界：`actual_logs` 只保留该周窗口的真实投入，`cognition_changes` 只保留 `changed_at` 落在该周期的认知变化，全局近期变化不再冒充复盘输入；`purpose=export` 对返回的所有复盘（包括无反馈的复盘）逐一执行 `require_review_disclosure`。新增 `test_round20_review_period_listing.py` 双周反例，验证指定 A 周不会混入 B 周日志与认知。 |
| R14/K15/K24/K25 | 已修复并回归（分页/等级/反例结构化/Unicode 跨度） | `synthesis.synthesize_page` 在 SQL 层只查询当前 revision 且 `pipeline_version` 属于 `PIPELINE`/`LOCAL_PIPELINE` 的 Finding，先算真实 `total` 再分页，`next_offset` 按总量判定；列表 `level` 由已存版本的 `category`/`modality` 派生，不再硬编码 `observation`。`_apply_evidence_caveats` 改为接收快照全部 counter id，只有包含所有遗漏 counter ID 的 `已核对反例：` 结构化说明才算已解释，任意自由文本不再抵消降级。前端 `insights/page.tsx` 用 `Array.from(record.body).length` 计算 Python code-point 跨度，emoji/星文字符不再因 UTF-16 `.length` 触发 span 超长。新增综合列表分页/等级、反例结构化确认与前端 lint/18 单测/构建通过。 |

## 二 Q、PR #36 全链路复核整改（R12 建议回执证明，本轮已闭合明确缺口）

| 编号 | 处置 | 真实调用点 / 实现 |
|---|---|---|
| R12/K13/K14/K28 | 已修复并回归（服务端指纹与 revision 不再由客户端补全） | `action_drafts.verify_generation_receipt` 对声称来自服务端任务的回执要求任务有可核验的选材指纹：缺失即拒绝，不再静默跳过比较；服务端未产生 `suggestion_revision` 时，客户端提交的任意 revision 明确拒绝，返回的 `suggestion_revision` 只取服务端值并附 `revision_verified`。仍然拒绝快照外证据与指纹不一致回执。新增 `test_round21_receipt_proof.py`：已验证任务回执可用但 revision 为 None/`revision_verified=False`，客户端伪造 revision 被拒绝。保留边界：回执与最终采纳行动文本的逐字内容摘要绑定、阶段路线采纳的完整 provenance 仍需结合 R04 后续验收，不把本次修复表述为所有建议来源均已证明。 |

## 三、未完成（如实列出，未宣称闭合）

| 编号 | 现状 | 原因 |
|---|---|---|
| F6–F7（K27 剩余） | 原列旧回执迁移与旧授权审计已在本轮 F6/F7 完成（见第二 H 节），工作包 F 的 F1–F9 设计步骤均已落地；不宣称覆盖所有未来新数据形态。 | — |
| K12 | 核心副本已修（见第二 C 节），Goal/Plan/Decision 生成文字字段级来源映射已在第二 K 节闭合，导入/聊天暂存草稿 TTL 强制清理已在第二 L 节闭合；仍有以下未覆盖边界，未宣称全闭合：（1）导入/聊天暂存草稿仍是与正式消息独立的草稿，只按任务 owner + 过期时间清理，不随正式消息删除联动（K03 明确独立暂存不得按正文哈希误删）；（2）职业档案生成版本（`CareerDocumentVersion`，来源为职业条目/旧 evidence 体系，删除 evidence 时 `privacy._redact_derived_data` 删除引用该 evidence/受影响分析的生成文档、移除档案条目来源引用，另有 `forget_document` 删除整套文档版本）；访谈模型派生问题已在 K26 绑定 `model_derived` 并随来源变更失效/删除擦除；（3）用户已下载到外部的本地备份无法远程删除（规范要求诚实说明，恢复墓碑归 K27/K29/F）；（4）无 `field_provenance` 的历史 Goal/Decision/Plan 旧行无法判断字段是否由模型复制，未做字符串匹配清洗、保持历史可读。 | 独立草稿生命周期、历史来源不明行与外部下载备份属规范明确保留边界；不宣称覆盖所有未来数据形态。 |
| K15–K20 | 已在工作包 D 完成（见第二节），并如实保留边界：token 为保守上界而非 Provider 精确分词；Provider 内部隐式重试仍无法逐次观测，需按最坏上界授权。 | — |
| K26/K29 剩余边界 | K26 访谈/反馈来源统一、问题状态/回答版本/跳过删除重开、复盘事实与假设分层已实施；K29 备份恢复（第二 F 节）、账户注销清理、缓存禁用、旧 facade 委托与桌面启动对账已实施（见第二 J 节）。剩余边界：旧复盘/产物迁移后标 `legacy_source_unknown`，不能直接作为当前模型/导出依据，需重新生成新版本；旧 career 兼容路由仍作为独立职业域保留，不并入个人 Claim/Finding；K12 外部下载备份不可远程删除与历史无 `field_provenance` 旧行无法判定来源仍如实保留。 | 历史数据隔离与域边界，不宣称所有历史数据可自动验证或所有未来数据形态已覆盖。 |

## 四、验证事实

最新一轮改动后：后端 929 通过 / 13 跳过、覆盖率 84.20%、Ruff 全绿、Alembic 单 head `r1a1b2c3d4e5`（R12 无新增迁移）；前端 lint / 18 单测 / 生产构建通过。迁移 `m6a1b2c3d4e5`/`n7a1b2c3d4e5` 为 nullable 加列，`o8a1b2c3d4e5`/`p9a1b2c3d4e5` 为新增表，`q0a1b2c3d4e5` 为加宽既有列，`r1a1b2c3d4e5` 为 nullable JSON 加列（均幂等检查存在性/可重复升版），空库与旧库均可升级（空库重复迁移验证通过）；真实迁移库完成备份恢复演练。

> 说明：本文件不把“测试通过”等同“规范全部闭合”。第三节为真实剩余缺口，后续按规范以完整业务调用链继续，不以弱化权限或恢复旧写入维持表面可用。
