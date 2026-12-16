# 业务权威与调用点矩阵（收敛实施记录）

基线：`b4b36d5`（PR #32 合并后），工作包 D 见第二 A 节，K12 派生副本擦除见第二 C 节，K01/F5 计划权威迁移见第二 D 节，K27/F9 owner 迁移状态门禁见第二 E 节，F8 备份恢复墓碑/epoch/授权保护见第二 F 节，F3 知识 provenance 分类迁移见第二 G 节，F6 旧 Advice 回执与 F7 旧授权审计退役见第二 H 节，K24 L3 综合独立性/发布前复核与 K25 本地召回池见第二 I 节。本文件记录《全系统业务契约与最终收敛实施总规范》K01–K29 各项的处置状态与真实调用点，作为唯一收敛台账，不再另建规范。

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

## 二 B、已核查保留（源码确认满足）

- `personal_dependency.invalidate/invalidate_edge`：按 `(kind,id,version)` 精确传播，已满足 INV08。
- `personal_dependency.assert_registered`：非空 manifest 逐条精确匹配 active 边，已满足。
- `analysis`/`synthesis` 已有 per-unit `unit_digests`、L3 `payload_digest` 与授权指纹绑定、授权版本 Unit 唯一约束（PR #19–#22）。

## 三、未完成（如实列出，未宣称闭合）

| 编号 | 现状 | 原因 |
|---|---|---|
| F6–F7（K27 剩余） | 原列旧回执迁移与旧授权审计已在本轮 F6/F7 完成（见第二 H 节），工作包 F 的 F1–F9 设计步骤均已落地；不宣称覆盖所有未来新数据形态。 | — |
| K12 | 核心副本已修（见第二 C 节），仍有以下未覆盖边界，未宣称全闭合：（1）导入/聊天暂存草稿是独立草稿，按 TTL 清理，不随正式消息删除联动；（2）Goal/Plan/Decision 的生成文字未做字段级来源映射，按规范不做字符串匹配擦除，依赖边失效后 `inputs_current` 为 false/`needs_review`，保留业务骨架；（3）职业档案生成版本（`CareerDocumentVersion`，来源为职业条目/旧 evidence 体系，已有 `forget_document` 与旧 evidence 删除路径）与访谈模型派生问题（归 K26）；（4）用户已下载到外部的本地备份无法远程删除（规范要求诚实说明，恢复墓碑归 K27/K29/F）。 | 需字段级来源追踪或跨工作包（K26/K27/K29）协同，本轮不扩大表结构。 |
| K15–K20 | 已在工作包 D 完成（见第二节），并如实保留边界：token 为保守上界而非 Provider 精确分词；Provider 内部隐式重试仍无法逐次观测，需按最坏上界授权。 | — |
| K26/K29 剩余 | 访谈/反馈来源统一、问题状态与复盘事实/假设分层（K26）未实施；K29 中备份恢复已按 F8 闭合（第二 F 节），账户恢复、旧路由与桌面入口仍待核查/整改。K24（L3 来源族独立性/反例降级/发布前复核）与 K25（本地召回有界分页池/诚实范围/作用域去重）已在本轮完成（见第二 I 节）。 | 未实施；K26 需访谈与复盘链路联动，K29 剩余属账户恢复与旧路由。 |

## 四、验证事实

最新一轮改动后：后端 900 通过 / 13 跳过、覆盖率 84.38%、Ruff 全绿、Alembic 单 head `p9a1b2c3d4e5`（K24/K25 无新增迁移）；前端 lint / 18 单测 / 构建通过。迁移 `m6a1b2c3d4e5`/`n7a1b2c3d4e5` 为 nullable 加列，`o8a1b2c3d4e5`/`p9a1b2c3d4e5` 为新增表（均幂等检查存在性），空库与旧库均可升级；真实迁移库完成备份恢复演练。

> 说明：本文件不把“测试通过”等同“规范全部闭合”。第三节为真实剩余缺口，后续按规范以完整业务调用链继续，不以弱化权限或恢复旧写入维持表面可用。
