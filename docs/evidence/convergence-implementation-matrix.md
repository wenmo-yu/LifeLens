# 整体架构与业务链路收敛实施矩阵

基线：`stage/product-intelligence` / `7af5ac182e4b9774c120d429ff0b4c592ffc4892`。
依据：《LifeLens 整体架构与业务链路收敛实施规范》与本地《收敛实施统一契约》《收敛权威调用点清单》。
口径：本轮按 A–E 五包完成内部可实施的设计与代码建设；真实模型测评、真实用户试用、性能/发布验收不在本轮，按外部条件登记。

## A：来源、版本、身份、依赖、失效

| 条目 | 状态 | 实现与证据 |
|---|---|---|
| A1 原文生命周期断点 | 完成（本地） | 新增 `intelligence/source_changes.py` 统一 `SourceChange(append/correct/reclassify/unlink/erase)`，在原业务事务协调 Claim/Finding/依赖/ModelTask；`personal_record.edit_record/forget_record`、`personal_interview.answer/forget` 均迁移。修 `edit_record` 无变化判断漏 `material_subject`。 |
| A2 导入批次与正文删除 | 完成（本地） | `forget_batch` 以有效 `PersonalImportMessageSource` 边为权威，先移本批边与标记批次再算剩余有效边；删除批次按 erase 清派生，两批任意顺序一致。 |
| A3 引用解析与权限统一 | 完成（本地） | `source_refs.resolve` 返回 typed Ref 并加 `require_current`（历史版本仅本地回查）；`evidence_registry` 兼容 facade 绑定 citation.identity_revision、业务 action 拒绝历史；`personal_evidence_policy` 唯一资格入口，拒绝不返回正文；`review_feedback` 接入解析/用途/导出/删除。 |
| A4 依赖图语义 | 完成（本地） | `personal_dependency` 增加 provenance/role（迁移 `m4a1b2c3d4e5`）、`invalidate_edge` 精确版本失效、`assert_required`；`findings.invalidate_sources` 当前 revision + role=support + kind 区分；manual 独立无边合法、derived 无输入拒绝。 |

## B：外发、任务、预算、恢复

| 条目 | 状态 | 实现与证据 |
|---|---|---|
| B1 外发规则统一 | 完成（本地） | 抽取统一 Manifest/Grant/DispatchGuard/BudgetLedger；L3 改为 `IntelligenceJob(operation=synthesis)` 的 operation handler；`POST /synthesis/prepare` 只读授权预览 + `POST /synthesis` 凭 fingerprint 创建任务，API 不再直连 Provider；L2/L3 门禁仍关闭。 |
| B2 遮盖与实发一致 | 完成（本地） | 新增 `intelligence/outbound.py::render`，预览与实发同一 payload + digest + redaction_map；worker 派发前重渲染比对 digest，失配不发送；旧 adapter 不参与渲染。 |
| B3 重授权 Unit 冻结 | 完成（本地） | Unit 增加 `authorized_revision`（迁移）；reauthorize 作废旧 revision 未执行 Unit、按新 manifest 建新 Unit；`before_dispatch` 校验 unit revision/refs 子集/payload hash/当前授权；旧 Attempt 费用不改。 |
| B4 预算与状态 | 完成（本地） | Attempt 状态细分（reserved/unsent/sent/settled/unknown）；before_dispatch 失败标 cancelled 且清租约；stale 结果费用 unknown；统一 `_aggregate_job_state`；Coverage 明确回执。真实并发超预算仍需生产压测。 |

## C：认知语义、主题、变化、访谈

| 条目 | 状态 | 实现与证据 |
|---|---|---|
| C1 审核语义 | 完成（本地） | `independent_self_report` 使用新 manual source、不继承旧 citations/依赖；认知类别 ref 解析失败不再绕回 `apply_candidate`，改为 body-free 拒绝回执；语义类别不自动升级。 |
| C2 Topic 唯一权威 | 完成（本地） | `TopicMembership` 为唯一组织权威，新增 `active_memberships`（findings 级最新关系）；timeline/synthesis/interview 共用；merge/split 同事务把旧关系标 `moved`；manual Finding 建立显式 membership 兼容；ungrouped 非 category 主题。 |
| C3 综合绑定子集 | 完成（本地） | 有界快照 Gate→冻结→模型只返回精确 ID→只存采用子集并据此重算 independence；派生 Finding 不再作为新综合的原始独立证据；scope/limitations/questions 结构化。 |
| C4 类型化关系 | 完成（本地） | `interview_policy` 新增 typed relation（support/contradict_same_scope/complements/unresolved），不同时间/场景不再误判冲突；问题绑定 topic revision + Finding revisions + trigger；来源变化生成新 question_id。 |

## D：助手、建议、采纳、行动

| 条目 | 状态 | 实现与证据 |
|---|---|---|
| D1 召回评分顺序 | 完成（本地） | `context.recommend` 分页拉取全部可用候选后评分再截断（有界 8 页）；反例来自真实 supersede 关系而非 valid_to；去重评分后保留 duplicate_group；无匹配诚实标注，不虚构理由。 |
| D2 ContextManifest 真消费 | 完成（本地） | manifest 冻结视图 + 派发/发布/采纳前复查；采纳落库 Advice receipt（fingerprint/manifest/limitations）到 plan.input_revision_set；工具不隐式扩范围，续问再授权。 |
| D3 采纳与依赖 | 完成（本地） | 单一领域采纳登记全部 manifest 输入依赖；`update_draft`/激活/职业采纳继承 evidence_refs；derived 无依赖拒绝激活；模型任务 `adopt_plan` 补登记 goal/capacity/ledger 依赖与 Advice；真实账本独立保留。 |
| D4 复盘回流 | 完成（本地） | review_feedback 全链路（source_refs/registry/policy/export/forget）；计划建议/实际/反馈/认知分离；失效旧建议不再激活为现行事实。 |

## E：产品入口、升级、运行

| 条目 | 状态 | 实现与证据 |
|---|---|---|
| E1 统一工作流 | 完成（本地） | 六类页面围绕同一 ID 路由；L3 前端改为 prepare→显式授权→创建任务，展示真实接收方/预算/证据数；未授权 L3 禁用且不暗示已理解。 |
| E2 升级启动契约 | 完成（本地） | `retire_legacy_runs(owner?)` + `retire_migrated_owners`；Scheduler 启动只退役对账平衡 owner 的旧任务，未迁移用户历史只读保留；不双写、不重写已发布 revision。 |
| E3 运行组织 | 完成（本地） | 权威调用点清单落档；旧 `chat_insight_synthesis` 委托统一 `_store_observation`，不再写第二套 Finding/Membership；统一 `api/errors.py` 错误映射；能力来源单一默认。 |

## 迁移与验证

- 新增迁移 `m4a1b2c3d4e5`（依赖 provenance/role、Unit authorized_revision、Job operation），Alembic 单 head。
- Ruff 全绿；后端 840 通过 / 13 跳过、覆盖率 84.09%；前端 18 单测、lint、生产构建通过。
- Playwright 公开 11/11、登录态 13/13 通过（含 J2/J3 主题与访谈改动后的生产旅程）。
- 提交 `de61adddb3e5541ce76170084e8d77acbcbc8f6e`（树 `8dabbee8685114d72ac04ed0e092f75966526f37`），42 文件；Git HTTPS 502 后经 Git Data API 按原始 blob 精确同步，commit/tree/remote SHA 一致。远端运行 `48755240063`，聚合检查 `LifeLens required checks` = success（含 e2e、backend/frontend-quality、docker-smoke 与 Windows jobs）。

### 合并前追加验证发现的缺陷

- **A1 访谈修正未失效派生 Finding**：访谈答案修正的 citation source_id 自身含 `:`（`interview_id:question_id`），旧 `mark_sources_stale` 按 `kind:id:version` 拆分后 sid 只取到 interview_id，导致已确认 Finding 在来源变化后仍是 confirmed。修复：`mark_sources_stale` 支持精确 `targets`（kind→[(source_id, version)]），统一契约 correct 分支传入 `citation_ids`（以 `old_version` 锁定精确版本，不误伤新版本），访谈修正传精确引用；新增回归 `test_answer_correction_revalidates_derived_finding`。
- **错误码语义（深挖前端影响）**：收紧 428（Precondition Required），改为类型优先（`ReauthorizeRequired` 恒为 428）+ 精确消息兜底；"模型失败请重试/重新授权""预算不足请重新授权"等普通冲突保持 409，避免前端基于 409 的冲突刷新逻辑失效。前端核查结论：会返回 428 的三个端点（采纳草稿、L3 综合、任务重授权）的调用点均用 `describe(failure)` 直接展示 detail，无状态码分支；三处前端 409 特殊处理（读上下文/导出记录/学习进度）对应端点与 428 无关。`localPersonalFetch`→`responseError` 会读取 `payload.detail`，中文引导不丢失。新增 `test_error_mapping.py` 固化分类规则。
- 追加验证：旧 schema（`m3a1b2c3d4e5`）带 105 张表升级至 head，新增四列与 alembic version 正确；后端 841 通过/13 跳过、覆盖率 84.09%，前端 lint/18 单测/构建，Playwright 公开 11/11 与登录态 13/13 通过。

## 第二轮评审剩余缺口整改（基于 dc76c156 评审）

评审指出的代码矛盾经源码核查基本属实，按原 A–E 规范分三个关联工作包一次性修复，不新增阶段。

### 工作包一：任务与模型执行

- `IntelligenceUnit` 唯一约束改为 `(job_id, authorized_revision, position)`，新增迁移 `m5a1b2c3d4e5`（batch 模式兼容 SQLite）。
- `job_retry` 不再推进 job.revision（普通重试在同一授权下创建新 Attempt；否则重排 Unit 的 authorized_revision 落后于 job.revision 而永远无法领取）；只有重新授权推进授权版本并重建 Unit 集。
- 重新授权完整传递 `token_id`（路由+服务），绑定到 job.token_id 供派发前指纹重算。
- `prepare_job` 的 pipeline/prompt/schema/mode 与指纹计算统一为 synthesis 常量，selection 保留 mode=synthesis，派发校验可重算一致。
- L3 证据 ID 统一：synthesis_refs 为每个 ref 绑定 `input_id = _manifest_ref_key`，worker 发送、模型返回、结算映射共用同一 ID 空间。
- 授权前可核对：预览解析并渲染实际遮盖后的 payload 与 digest；Job snapshot 保存该 digest，worker 领取时比对，形成"预览→领取→派发"三方一致。
- Coverage 重试成功后从 stale 恢复 success；父任务状态聚合排除旧授权版本 Unit；`_claim` 对父 Job 加行锁后算预算，避免并发超预留；综合保存模型返回的结构化 scope。

### 工作包二：证据认知生命周期

- `assert_required` 从"任一有效边"改为"所有登记边必须有效"；新增 `dependency.eligibility()` 统一 provenance 判定。
- `invalidate_edge(propagate=True)` 递归失效下游 derived 节点，SourceChange correct 分支启用。
- 独立自述创建真正独立 Claim 身份（claim_id=None，不带旧版本 CAS）。
- 关系判定修复：区间相交改为两侧边界同时满足（原 OR 误判不相交区间）；只有完全同句加否定才判确定矛盾，反义词但对象不同返回 unresolved。
- `_independent` 收紧：场景不全部相同、时间齐全时至少两个不同时间点；隐私擦除延续既有 erase 契约。

### 工作包三：助手与业务采纳

- 新增 `_carry_input_set`，update_draft / adopt_career_learning 新版本完整复制 provenance/advice/evidence_refs 并为新 plan id+revision 重登记依赖边；_commit_activation 保留全部权威字段。
- 新增回归 `test_editing_adopted_draft_registers_dependencies_for_new_version`，验证编辑后依赖边建立且可激活。

## 第三轮评审剩余缺口整改（基于 eeaef4f 评审）

经源码逐条核查，四个结构性问题与 Advice 缺口全部属实；按"权威入口唯一、消费者真正接入、状态转换一致"原则修复，不新增平行服务。

### A 认知权威与生命周期

- 3.2：`eligibility()` 成为唯一当前使用资格入口，`provenance_of()` 从 `manual:` source_refs 推导独立声明；`personal_profile.selected_claims()` 与 `personal_evidence_policy.resolve_ref()` 完成迁移，不再用无边即 True 的 `active()`。确认：生产 claim 本就无依赖边（独立确认陈述），因此 legacy_unknown 无边按 allowed 处理，显式 derived 才 fail-closed。
- 3.4：新增 `findings.erase_finding_bodies()` 并由 `SourceChange.erase` 调用：仅当 Finding 的**全部** support 均指向被擦除来源、且无自身 Claim 时，才把各版本 statement 置为擦除标记；citation 元数据保留审计；普通 correct/unlink 不擦正文、保留合法历史。

### B 统一模型执行

- 3.3：`analysis.reauthorize_job()` 按 `job.operation` 分派，L3 委托 `synthesis.reauthorize_job()`（从 job.selection 取 topic_id 重建冻结 manifest，保留 synthesis manifest 与 payload_digest，重建对应授权版本 Unit）；L1/L2 仍走 extraction preview，禁止 synthesis mode 误用。
- 抽 `synthesis.build_authority()` 统一首次授权/预览/重授权的 manifest、refs、payload digest、fingerprint；`authorization_preview()` 与 `prepare_job()` 复用。
- `fingerprints.authorization_fingerprint()` 增加 payload_digest 参数：L3 指纹绑定实际外发 digest；L1/L2 因多 Unit 分片，预览展示 digest 但指纹仍绑定 refs/purpose/budget/recipient，派发前逐 Unit 重渲染校验。
- API `JobReauthorizeIn` 支持 L3/synthesis 与空 refs（L3 由 manifest 重建）。

### C 业务采纳与状态

- 3.1：新增 `planning.inputs_current()` 作为统一的"依据仍有效"判定；`_carry_input_set()` 在依据失效时保留引用但标 needs_review 且**不建新 active 边**，杜绝编辑洗白；`activate`/`change_status` 恢复/_plan_view 全部改用同一判定，恢复暂停需重新通过认知依赖校验并把边迁移到新 revision。
- Advice：`ActionDraftIn` 新增可选 `generation_receipt`；advice 同时保存"用户授权读取的 manifest"与"模型生成回执（task/attempt/run、采纳证据子集、建议版本）"两个可关联事实，无回执时明确标记 local_deterministic。
- 新增 `test_round3_contracts.py`：隐私正文擦除/修正保留历史、失效依据编辑不洗白、L3 重授权分派。

## 第四轮评审剩余缺口整改（基于 a2ab038 评审）

逐条核查源码确认五项问题属实，按完整业务调用链修复，不新增 schema/框架，不重建架构。

1. **计划版本语义统一**：依赖边改绑稳定的 `evidence_version`（存 `input_revision_set`），与 entity revision 解耦。`log_progress`/`change_status` 推进 entity revision（并发与状态）时不再丢失或重登记证据边；内容变更新版本（update_draft / career adoption）继承有效 evidence_version 并重登记，失效依据标 needs_review 且禁止重登记。所有 plan 依赖登记点（action_drafts、personal_model、planning）统一用 evidence_version；`require_current` 改用 `inputs_current`。
2. **隐私擦除逐版本精确**：`erase_finding_bodies` 去掉「有 claim_id 就保留」的错误判断——用户确认不等于独立来源；改为按每个 FindingVersion 的 support citations 判断，只有该版本全部支持均指向被擦来源才擦正文，后续有合法新来源的版本保留。独立自述（直接 Claim + `manual:` 来源）与真实行动不经 Finding，天然保留。
3. **provenance 成为对象自身可信标记**：`provenance_of` 识别 `finding:` 前缀为 derived（派生认知投影），此类对象必须依赖边存在且 active 才可用，无法借 legacy_unknown 放行；`manual:` 为独立声明；其余原始来源引用保留历史兼容。
4. **Advice 回执服务端真实性**：新增 `verify_generation_receipt`，带 run_id/task_id 的回执必须匹配服务端真实且成功的 AgentRun/ModelTask（归属当前用户、operation 属建议类、fingerprint 与授权 Manifest 一致、采纳证据 ⊆ 任务实际使用证据），否则拒绝；无回执明确标记 local_deterministic。前端只能提交 ID 与采纳请求，不能自声明可信回执。
5. **分片外发 digest 绑定授权**：L1/L2 每个 Unit 的实际外发 payload digest 在 preview 时计算并纳入授权指纹（`unit_digests` 有序列表），写入 job snapshot；worker 派发前按 Unit position 取对应 digest 校验；与 L3 共用「授权即绑定逐片段字节」的一致契约。

新增 `test_round4_contracts.py`（4 项）：投入记录不丢依赖、有 Claim 的派生 Finding 仍按版本擦除、伪造回执被拒、unit digest 绑定指纹。本轮不新增数据库迁移，单 head 仍为 `m5a1b2c3d4e5`。

## 外部条件（不在本轮）

真实模型 L2/L3 质量与费用、真实授权来源样本、PostgreSQL 生产路径、实机桌面、真实多进程并发压测、真实用户试用继续按既有证据矩阵登记，不以合成测试冒充通过。
