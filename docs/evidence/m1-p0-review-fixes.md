# M1 复核 P0 问题修复记录（基于 d25ca3aa）

对复核报告 3.1–3.6 的逐项处理。每项均先在源码核对属实，再修改实现并补充反例测试；不以“代码存在”充当通过。

| 编号 | 复核问题 | 源码核对 | 修复 | 反例测试 |
|---|---|---|---|---|
| 3.1 | 单 Unit 结算把整个 Job 置终态 | 属实：`worker._settle` 直接写 `job.execution_state=completed` | 新增 `_aggregate_job_state`，从全部 Unit 状态聚合；失败/未知 Unit 不阻断其余 Unit；新增 `paused/completed_with_exceptions` 状态 | `test_job_state_aggregation_all_units` |
| 3.1 | `_claim` 无真正 CAS、无租约恢复 | 属实：普通 SELECT + 对象修改 | 改为带 `WHERE status='queued'` 的条件 UPDATE + `RETURNING`，rowcount 决定是否领取；fence 在同一 UPDATE 内持久化；`_recover_leases` 归还过期租约并取消迟到 attempt | `test_worker_l1_produces_finding_and_settles`（端到端领取/结算），worker 全链路 |
| 3.1 | 暂停/继续/取消/重新授权缺失 | 属实 | 新增 `analysis.job_control` 与 `POST /jobs/{id}/control`，带状态转换白名单与 revision fence | 接口就绪；组合测试待 M1.5 |
| 3.2 | 派发前未重验模型接收方，预算未绑定授权 | 属实：`gateway.model_target()` 直接调用 | 三种指纹分离（`fingerprints.py`）：coverage / authorization（含预算、接收方、用途、token、删除代次）/ attempt fence；`verify_dispatch` 在**任何网络调用前**重验，任何不符即 `recipient_changed`/`authorization_changed` 中止；新增列 `authorization_fingerprint` | `test_authorization_fingerprint_binds_budget_and_recipient`、`test_dispatch_verification_model_change` |
| 3.2 | L0 可调外部模型 | 属实 | `DISPATCHABLE_LEVELS={L1,L2}`；L0 job/unit 建为 `manual_only`，worker 返回 `l0_manual_only` 不派发 | 状态机测试覆盖 |
| 3.3 | 引用可越出授权区间 | 属实：`_quote_offsets` 搜索完整原文 | `extraction.validate` 只在 `text[auth_start:auth_end]` 内搜索，并断言 `auth_start <= start < end <= auth_end`，重算 span hash | `test_quote_outside_authorized_span_rejected` |
| 3.3 | 解析失败降级 `_ref_text` 外发 | 属实 | 删除 `_ref_text`；任一授权 span 解析失败即取消 attempt、不调用模型 | worker 全链路 |
| 3.3 | 验证与写入非原子 | 属实 | 先完整验证整个 Unit，全通过后再在同一事务写 Finding/Attempt/Coverage；非法候选整片段拒绝 | `test_intelligence_pipeline` |
| 3.4 | 多引用身份用循环末值 | 属实：`_resolve_refs` 用循环变量 `item` | 身份基于**全部** evidence 的有序 ref_key 清单 + category/modality 计算 | `test_finding_identity_exact_and_rejection` |
| 3.4 | `effect_key` 写入后才查 | 属实 | 幂等前置：在任何 Finding/Version/Citation 写入前检查回执键 | `test_confirmation_idempotency_and_conflict` |
| 3.4 | 拒绝/撤回可复活 | 属实 | `create` 对 `rejected/withdrawn/deleted` Finding 提前阻断 | 同上 |
| 3.4 | 已有版本直接加引用、改 `evidence_revision` | 属实 | 版本不可变：陈述或证据清单变化即关旧版、建新版本；确认态变化进入 `needs_revalidation` | `test_multifragment_claim_preserved` 等 |
| 3.4 | Finding 状态与 Version 状态分离 | 属实 | `create` 同步设置 `existing.status` 与 `version.status_snapshot` | 同上 |
| 3.5 | Claim CAS 在写入之后 | 属实 | `upsert_from_finding` 增加 `expected_entity_revision`，在**任何写入前** CAS；adoption 用 `with_for_update` 读实体并前置校验；删除写入后的事后检查 | `test_stale_entity_revision_aborts_before_write` |
| 3.5 | 未复用双时间区间分割 | 属实 | 抽取 `_preserved_intervals` 作为唯一算法，`_supersede` 与 `upsert_from_finding` 共用；被部分覆盖的旧片段按半开区间保留前后余段 | `test_partial_interval_preserves_remainder` |
| 3.5 | `independent_self_report` 未实现 | 属实 | 确认事务按 edit_mode 分流：独立自述使用独立 subject_key 与 `manual:confirmation` 来源，不伪装旧证据修改 | 状态机代码；组合测试待 M1.5 |
| 3.5 | 拒绝/撤回已确认 Finding 未关闭 Claim | 属实 | 确认事务对 `finding:<id>` 投影的 Claim 调用 `withdraw_source_claims` | 拒绝路径测试 |
| 3.6 | record 用 `source_note` 判主体 | 属实 | 新增 `material_subject` 列（默认 self），`source_note` 恢复为自由文本；schema/service/迁移同步 | 记录导入 API 回归 |
| 3.6 | 旧 record revision 缺资格判定 | 属实 | resolver 只接受存在的具体 revision；删除记录与主体为 other 均拒绝 | `test_bad_span_and_cross_owner_denied` |
| 3.6 | 访谈 answer.revision 未维护 | 属实 | `answer_question` 写入单调 `revision`，resolver 读取它 | 访谈回归 |
| 3.6 | `finding:` 引用不被证据协议识别 | 属实 | `EvidenceRef.kind` 增加 `finding`；`evidence_registry._finding` 经精确 citation 回到权威原文并按 Claim 判用途；policy `_reference` 与 `_validate_sources` 同步 | `test_evidence_api`、隐私/证据回归 |

## 迁移与正式切换（M1.4）

- `services/intelligence/migration.py`：`migrate_chat_insights` 幂等回填 ChatInsight/Citation/claim_id，不伪造缺失证据；`retire_legacy_runs` 撤销旧活动任务授权，历史只读。
- CLI：`python -m app.services.intelligence.migration --owner <id>`，供非空测试库或授权维护窗口执行。
- 非空库升级演练：从 `b6f0a3c8d142` 建库、插入历史记录、升级到 `m1a1b2c3d4e5`，核对历史正文保留、11 张新表与新增列齐全。
- 旧写入口：`chat_analysis._store_unified_findings` 在同一事务委托 Finding 权威（受 `m1_unified_writes` 控制），旧行保留供旧链接；调度器不再运行旧 `chat_analysis.process_one`，新任务进入统一 worker。
- 消费者：`find:` 引用已接入统一 Gate；Inbox/复盘/助手继续经 Claim 与依赖 Gate 消费。

## 仍须单独登记的外部条件

真实浏览器操作、真实模型 L2 评测、授权真实聊天样本、PostgreSQL 并发环境；这些不是上述代码缺口的替代项。
