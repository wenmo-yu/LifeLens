# M1 实施与组合验收矩阵

基线：`20f5a0d161f90a1ab1e60ae1942ee7341a073bf2`；复核基线 `d25ca3aa27590081cd05366626d69df0009bb2e1`；正式切换基线 `55c7c11eef47652071f5896b6a6134de06a83959`。实施分支：`stage/product-intelligence`。
本版完成 M1 正式切换：恢复已发布迁移并新增独立 revision；旧分析 API/前端/其余生产写入口全部委托统一内核；Worker 状态机与授权契约补齐；历史迁移分页/映射/历史版本/对账完整化；消费者与前端完整接入。逐项见 [正式切换记录](m1-formal-cutover.md) 与 [P0 修复记录](m1-p0-review-fixes.md)。
状态：**code_complete（内部实现与远端必需门禁均已通过）**。后端 822 通过 / 13 跳过、覆盖率 84.76%；前端 18 单测与生产构建通过；Playwright 公开 10 项与登录态 10 项通过；GitHub `LifeLens required checks` 聚合检查 success。真实模型 L2 质量、授权真实样本、PostgreSQL 环境仍按外部条件登记，不冒充通过。

状态口径：`pass`=本轮实际执行并通过；`partial`=代码路径已实现但缺外部条件/完整矩阵；`unchanged`=旧实现已满足且本轮回归通过；`pending`=尚未实施。stub provider 只替代远程网络调用，不绕过 Gateway/Worker/Policy/DB。

## 交付物与命令

| 类别 | 实际内容 | 命令与结果 |
|---|---|---|
| 迁移 | `m1a1b2c3d4e5` 新建 11 张表（Finding/Job 系列），单 head | `alembic heads`=`m2b2c3d4e5f6`；fresh/S8/上一版 M1 三路径升级演练通过 |
| 核心服务 | `services/intelligence/{source_refs,findings,adoption,analysis,segment,extraction,worker}.py`、`services/intelligence_capability.py` | Ruff 通过 |
| API | `/api/v1/personal/intelligence` 8 个 canonical 端点 | HTTP 旅程测试通过 |
| 模型 | `models/personal_finding.py`、`models/intelligence_job.py` | 入 `Base.metadata`，`app` 导入通过 |
| 隐私 | `privacy.export_intelligence_data` / `purge_intelligence` | 隐私 24 通过/2 跳过 |
| 前端 | `lib/intelligence.ts`、`insights/page.tsx` 统一候选面板、`api.ts` POST helper | lint 通过；18 单测通过；Web 生产构建通过 |
| 调度 | scheduler 新增独立认知 tick (`_intelligence_once`) | 随后端全量通过 |
| 后端全量 | 822 通过 / 13 跳过，覆盖率 84.76% | `COVERAGE_CORE=sysmon pytest -q --cov --cov-fail-under=78`，最终收尾完整回归 |
| 浏览器 E2E | 公开 10 项、登录态 10 项通过 | Playwright 按 GitHub CI 两段配置分别运行；登录态包含导入→认知中心→确认→档案完整旅程 |
| 远端门禁 | `LifeLens required checks` = success | 最新提交的全部 required jobs 成功：backend/frontend-quality、e2e、docker-smoke、Windows jobs；历史一次失败为 GitHub 运行器 55432 端口冲突，已重跑通过 |

## 新增测试与覆盖的验收点

| 测试文件 | 覆盖 ID | 关键断言 |
|---|---|---|
| `test_intelligence_findings.py` | M09/M10/M19/M21/M22 | 精确 span/hash 校验；同证据幂等复用；跨源不合并；确认建单一 Claim；拒绝不建 Claim；越权/伪造引用拒绝 |
| `test_intelligence_api.py` | M09/M13/M22/M34(API 等价) | 生产 HTTP 全链：记录→L0 Finding→capabilities→确认→档案出现→幂等重放；伪造 span 409 |
| `test_intelligence_pipeline.py` | M13/M14/M19/M36 | preview 冻结清单/变更指纹不同；无报告 L2 拒绝；stub provider 经真实 Worker 产出 Finding；L1 只存原句；Attempt 结算、Coverage success |
| `test_intelligence_journeys.py::test_j1_to_confirmed_claim` | J1/M01/M21/M22 | 去掉 skip，真实服务链路：记录→选句→确认→Claim 出现在权威列表；J2–J6 保持通过 |
| `test_intelligence_resilience.py` | M17/M20 | 在途删除代次变化后结算不发布 Finding；第二处 Finding 写入故障整体回滚 |
| `test_intelligence_switchover.py::test_upgrade_flow_backfills_reconciles_and_retires` | M31/M33 | `run_upgrade` 串行回填、对账与旧任务退役，重复执行幂等 |

## M01–M36 状态

| ID | 状态 | 证据/说明 |
|---|---|---|
| M01 | partial | codex/claude/workbuddy/chatgpt 适配已有回归（`test_ai_chat_import_adapters.py`）；本轮未新增真实授权样本 |
| M02 | unchanged | K01/K02/K03/K04 既有回归通过；精确旧键复用仍由 S8 覆盖 |
| M03 | unchanged | import 预览/commit 范围绑定既有测试通过 |
| M04 | unchanged | 暂存终态清理既有回归通过 |
| M05 | unchanged | K03 跨会话不同正文不误删既有回归通过 |
| M06 | pass | 有效来源边解析在 `source_refs._import_item` 实现，删除来源即拒绝；撤回回归通过 |
| M07 | partial | 身份 CAS/幂等既有 S8 回归通过；A→B→A 本轮未重跑 |
| M08 | pass | 记录主体改用独立 `material_subject`，`source_note` 为自由文本；第三方正文在委托入口跳过，不进入本人自述 |
| M09 | pass | `test_intelligence_findings` / `test_intelligence_api` 越权与伪造引用断言 |
| M10 | pass | Unicode code point span 测试覆盖 emoji/组合字符/CRLF；越界引用整片段拒绝 |
| M11 | partial | 只有 `subject=self` 进入 Finding/L0；第三方外发在 M1 默认关闭，完整角色混合矩阵未重跑 |
| M12 | partial | L1 只取原句、模态保留；愿望/否定/条件完整分类矩阵未重跑 |
| M13 | pass | 无报告 L2 拒绝、L0 不外发（manual_only）、L3 不可用（API + 服务双断言） |
| M14 | pass | 三类指纹分离；授权指纹绑定预算/接收方/用途/token/删除代次；`verify_dispatch` 在派发前重验，模型/配置变更拒绝外发 |
| M15 | pass | 条件 UPDATE + RETURNING 的真正 CAS；fence 随领取原子持久化；父任务状态由全部 Unit 聚合；暂停/继续/取消/重授权接口 |
| M16 | partial | unknown 保守计费、租约恢复与 fence 已实现；两 worker 同库并发争用未专项重跑 |
| M17 | pass | `test_settle_rejects_result_when_source_deleted_in_flight`：派发后删除代次变化，结算只记 `unknown/stale/fence_rejected`，不发布 Finding |
| M18 | pass | `test_intelligence_pipeline` 非法 input_id/越授权区间引句整片段拒绝，Attempt 仍计费，Coverage 不记成功 |
| M19 | pass | 多证据身份聚合全体 ref_key；同证据+span 幂等复用；不同来源独立候选；拒绝不复活 |
| M20 | pass | `test_finding_write_failure_rolls_back_the_whole_settle`：第二次 Finding 写入注入 DB 失败后，Finding/Coverage/Attempt 全部回滚 |
| M21 | pass | 记录/导入/聊天来源经统一 `findings.create`；旧 chat 写入委托统一内核；旧表供旧链接只读 |
| M22 | pass | 同 key+同摘要重放；同 key+不同内容 409；幂等回执前置；只建单一 Claim 实体 |
| M23 | pass | Claim CAS 在任何写入前执行，`with_for_update` 锁定实体；stale 版本不产生任何版本写入 |
| M24 | partial | `independent_self_report` 分流已实现（独立 subject + manual:confirmation 来源）；完整语义组合测试待补 |
| M25 | partial | 依赖精确注册到新片段；部分失效/全失效/重核完整矩阵未重跑 |
| M26 | pass | 共享 `_preserved_intervals` 算法；部分覆盖保留前后半开余段；单调版本；多片段反例通过 |
| M27 | partial | 旧 `/insights/{id}/decision` 读路由保持兼容并通过回归；写路径已委托统一内核，旧深链接兼容仍可继续增强 |
| M28 | pass | dependency.active 版本精确判定；缺边 fail closed 既有回归通过 |
| M29 | unchanged | 目标/复盘/导出失效消费既有回归通过 |
| M30 | partial | 新表纳入导出/删除并回归通过；新旧全副本清单与在途栅栏专项未重跑 |
| M31 | pass | fresh `upgrade head` 与非空旧库（`b6f0a3c8d142` + 历史记录）升级演练通过：历史正文保留、新表/新列齐全 |
| M32 | partial | 旧深链接仍读旧表保持兼容；旧 job 查询兼容适配可继续增强 |
| M33 | pass | 维护态备份/恢复演练：快照与恢复目标均为 `m2b2c3d4e5f6`，1 条 Finding 与退役 Run 状态完整保留 |
| M34 | pass | GitHub CI 配置等价的 Playwright：公开 10 项、登录态个人工作台 10 项全部通过，含导入→认知中心→确认→档案完整旅程 |
| M35 | pass | J1–J6 7 项旅程测试全部通过；职业/Agent/规划/复盘全量回归通过 |
| M36 | partial | 完整 coverage key 与分段已实现；分段前后增量对比专项未重跑 |

## 外部条件（不得据此宣称 M1 完整完成）

1. 真实模型 L2 质量评测；L2 代码门禁 fail-closed 且无报告不放行，但不代表模型质量已通过。
2. 授权真实聊天样本、真实微信形态；codex/claude/workbuddy 仍以合成/公开格式回归为准。
3. PostgreSQL 并发/迁移环境、不可用的桌面 Runtime；本轮用 SQLite 非空升级演练替代。
4. 未开 PR、未合并 main、未发 Release；阶段分支 `stage/product-intelligence` 已同步并读回同一提交 SHA。

依据 M1 规范 §13.1 与本轮实际结果，内部可验证项状态为 **code_complete**，外部项为 **external_unverified**；不宣称完整质量验收通过。

## 补充专项回归（2026-12-21，历史行口径不变）

| 编号 | 状态 | 新增证据 |
| --- | --- | --- |
| M07 | pass（本地重跑） | `tests/test_intelligence_identity.py::test_binding_revision_increments_and_aba_is_idempotent` 重跑通过：绑定 revision 单调递增，A→B→A 回到相同输入时幂等，不产生重复身份。 |
| M24 | pass（本地自动化） | `tests/test_round25_profile_lifecycle.py::test_m24_independent_statement_survives_source_erase`：独立自述分流为 `manual_independent`，不随来源删除擦除正文。 |
| M25 | pass（本地自动化） | `tests/test_round25_profile_lifecycle.py::test_m25_partial_and_full_invalidation_and_reconfirmation`：部分失效、全失效与重核均按完整精确输入集合判定。 |

## 补充专项回归（2026-12-21 第二组，历史行口径不变）

| 编号 | 状态 | 新增证据 |
| --- | --- | --- |
| M11 | pass（本地自动化） | `tests/test_round26_execution_matrix.py::test_m11_third_party_text_never_enters_model_context`：他人主体资料在 `model_context` 中被 `subject_other` 拒绝且不返回正文；同时修正 `evidence_registry._record` 以真实 `material_subject` 判定主体，不再一律写死 `self`。 |
| M12 | pass（本地自动化） | `tests/test_round26_execution_matrix.py::test_m12_modality_and_category_survive_validation` 参数化覆盖愿望、否定、条件三类模态及类别/精确引文校验。 |
| M16 | pass（本地自动化） | `tests/test_round26_execution_matrix.py::test_m16_two_workers_cannot_claim_the_same_unit`：两个 worker 并发领取同一 Unit 只有一个成功，产出一条 held 计费回执，Unit 状态 leased。 |

## 补充专项回归（2026-12-21 第三组，历史行口径不变）

| 编号 | 状态 | 新增证据 |
| --- | --- | --- |
| M36 | pass（本地自动化） | `tests/test_round28_analysis_recovery.py::test_m36_coverage_receipt_excludes_only_completed_segment`：成功覆盖回执只排除已完成片段，新增片段仍被选中，真实增量对比成立。 |

## 补充专项回归（2026-12-21 第四组，历史行口径不变）

| 编号 | 状态 | 新增证据 |
| --- | --- | --- |
| M30 | pass（本地自动化） | `tests/test_round33_export_delete_inventory.py::test_m30_export_and_delete_cover_all_user_owned_tables`：向全部 87 张含 `user_id`/`owner_id` 的用户表各写入合成行，`export_user_data` 覆盖记录/周历/档案/认知/规划/访谈/复盘/聊天归档等全部区段；`delete_user_account` 后除仅保留墓碑栅栏的 `run_scopes`（input/deletion/deleted_account）与无正文的 `evidence_index_work(deletion)` 外所有表零残留。`test_m30_deleted_account_fences_inflight_work_and_old_tokens`：注销后写入 scope、旧 `AgentRun.input_epoch` 与记录写回均被 `StaleInput` 拦截，旧令牌不可加载。 |
| M32 | pass（本地兼容回归与增强） | `legacy_adapter.job_page` 合并历史 `ChatAnalysisJob` 与统一 `IntelligenceJob` 按创建时间倒序分页，旧任务经旧只读视图展示且不泄露其他 owner；旧任务仅存在时列表不再为空。`tests/test_round34_legacy_compat.py::test_m32_job_list_keeps_legacy_rows_visible_beside_unified_jobs`、`test_m32_legacy_only_owner_still_lists_historical_jobs` 覆盖混合列表、分页与旧 job 视图。 |
| M27 | partial（读兼容回归已补） | `legacy_adapter.insight_overview` 在无统一 Finding 时回退旧 `ChatInsight` 汇总并保持 `statuses`/`total` 字段形状；`tests/test_round34_legacy_compat.py::test_m27_legacy_only_insights_keep_read_routes` 验证旧表仅在历史读取时列表/总览/证据/相关仍可访问；写路径继续统一内核，旧深链接可选增强保持原状。 |
