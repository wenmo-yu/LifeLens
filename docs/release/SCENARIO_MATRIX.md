# 91 项场景矩阵

本表按蓝图 A01–H16 共 91 项逐项记录 S5 候选的真实状态。「已验证」只指本机实际自动测试、S1 基线、合成样例、浏览器流程或文档核对；「待验证」保留缺失的环境、授权或竞态条件。不得把本表读成 91 项全部通过。

| ID | 场景 | 预期 | 状态 | 证据或边界 |
| --- | --- | --- | --- | --- |
| A01 | 同时安装 CareerLens 与 LifeLens | 独立数据目录、端口、pipe、凭证、卸载范围 | 已验证 | S1 安装与隔离验收 |
| A02 | 卸载/注销 LifeLens | 原 CareerLens 数据与运行不受影响 | 已验证 | S1 安装与隔离验收 |
| A03 | CareerLens 导出 dry-run | 显示可迁移和不支持项，不写原库 | 已验证（合成样例） | CareerLens 实际导出接口生成 v1.0，LifeLens 预览无新记录，提交后保留资料正文 |
| A04 | 重复导入同一旧档案 | 不重复，保留 ID 与引用关系 | 已验证（合成样例） | 重复预览和提交保留批次状态与映射。当前支持旧资料到个人记录的 ID 映射，完整跨资料关系待验证 |
| A05 | 旧数据迁移失败 | 可回滚；无静默部分丢失或重新评分 | 已验证（合成样例） | `c6bdc7a` 实际 HTTP 提交第二条记录冲突，第一条回滚，原有记录保持。非法格式拒绝 |
| A06 | 原职业业务完整回归 | 岗位资格、学习进度、简介、简历等已验收能力保持 | 已验证 | 继承职业业务回归（后端完整测试） |
| A07 | 同一业务经 Web、Worker 与 Agent 执行 | 权限、校验、持久化结果和失败语义一致 | 待验证 | 个人助手与计划页共用账本校验和草稿写入；Worker 同快照契约待验证 |
| B01 | 无 API Key 离线新建日记 | 原始记录保存成功，可编辑、重启恢复 | 已验证 | test_personal_records |
| B02 | 解析完成、模型不可用 | 原始资料保留，提取状态可重试 | 已验证 | S2 导入状态与重试测试 |
| B03 | 导入重复 PDF / 项目资料 | 幂等或明确新版本 | 已验证 | test_personal_profile_s2 |
| B04 | ZIP 路径穿越/超预算 | 安全拒绝，无越界文件写入 | 已验证 | test_personal_profile_s2 |
| B05 | 聊天包含多个分支与重生成 | 仅采用明确选择的分支，保留来源 | 已验证 | test_personal_profile_s2 |
| B06 | 助手建议与用户实际陈述混合 | 不将助手内容自动写入个人事实 | 已验证 | test_personal_profile_s2 |
| B07 | 导入历史目标及日期不明事件 | 历史、当前、未知日期区分 | 已验证 | test_personal_profile_s2 |
| B08 | 访谈跳过问题、暂停恢复 | 不强制补全，不丢已答内容 | 已验证 | `test_personal_interview_s5`：跳过、暂停、恢复和完成保留已答内容；`/interview` 页面与浏览器导航回归通过 |
| B09 | 用户拒绝 AI 提案 | 不进入当前事实及规划输入 | 已验证 | test_personal_profile_s2 |
| B10 | 导入材料包含越权提示 | 不改变权限或发起未经授权工具 | 已验证 | test_personal_profile_s2 |
| C01 | 同一约束从 10h 修改为 5h | 当前查询使用 5h，历史查询可回查 10h | 已验证 | test_personal_profile_s2 |
| C02 | 后补过去经历 | 事件实际时间和录入时间分离 | 已验证 | test_personal_profile_s2 |
| C03 | 查询“当时我知道什么” | 排除之后才记录的信息 | 已验证 | test_personal_profile_s2 |
| C04 | 两个同时有效的目标 | 互不覆盖，按类型查询 | 已验证 | test_personal_planning_s3 |
| C05 | 提案生成后用户修改同一字段 | 陈旧审批不覆盖新内容 | 已验证 | test_atomic_profile_update |
| C06 | 两个并发更新请求 | 版本冲突明确，数据不丢失 | 已验证 | SQLite 并发编辑测试 |
| C07 | 大型上下文被压缩 | 保留有效期、状态、约束、引用与游标 | 已验证 | test_context_budget_and_cursor：按预算分页，保留有效期与来源引用 |
| C08 | 旧向量索引尚未同步 | 权威库过滤失效或已删来源 | 待验证 | 向量索引同步未取得真实例证 |
| C09 | 仅允许职业数据任务 | 不访问私人日记或测评信息 | 已验证 | Agent 权限与审计测试 |
| C10 | 子 Agent 尝试扩大范围 | 拒绝；上下文隔离及预算正确 | 已验证 | 沙箱与执行测试 |
| D01 | 目标投入超过周可用时间 | 明确冲突，不给虚假可行计划 | 已验证 | test_personal_planning_s3 |
| D02 | 资源未知 | 标未知并请求必要确认，不默认无限 | 已验证 | test_personal_planning_s3 |
| D03 | 存在任务依赖环 | 拒绝或提示修改，不死循环 | 已验证 | test_personal_planning_s3 |
| D04 | 同一实践关联多个目标 | 实际投入只记录一次 | 已验证 | test_personal_planning_s3 |
| D05 | 时间约束改变重新规划 | 新版本生效，旧计划与完成事实保留 | 已验证 | test_personal_planning_s3 |
| D06 | 取消目标/行动 | 不等于完成；相关自动任务暂停 | 已验证 | test_personal_planning_s3 |
| D07 | 更新状态但没有记录工时 | 实际工时不被估计覆盖 | 已验证 | test_personal_planning_s3 |
| D08 | 模型提出最优选择 | 不自动保存为用户决定 | 已验证（合成样例） | `test_model_candidate_is_not_saved_without_explicit_choice`、`test_model_candidate_falls_back_without_writing`：候选不落库，须走显式选择接口；真实模型质量未验证 |
| D09 | 模型预算不足 | 明确部分结果，原始数据不丢失 | 待验证 | 真实模型预算不足场景未验证 |
| D10 | 生成计划后模型/服务崩溃 | 可恢复或明确失败，不重复写入 | 待验证 | 浏览器刷新可恢复待审方案，重复审批只生成一份草稿；服务进程崩溃恢复待验证 |
| E01 | 周期复盘无记录 | 提示资料不足，不编造结果 | 已验证 | 空周期创建复盘并生成报告的 API 回归通过 |
| E02 | 同一周期多次调度 | 幂等，手动更新时创建明确版本 | 已验证 | test_review_schedule_trigger_is_idempotent：调度按周期生成草稿且不重复 |
| E03 | 用户修改时区/周起始日 | 时间窗明确，无错误重复报告 | 已验证 | Q16 在 SQLite、生产 Web 和已安装 Windows WebView 验证自定义周历、旧周保留和排程去重 |
| E04 | 重启/休眠后漏过任务 | 按配置补跑，避免无限积压 | 待验证 | 休眠/重启补跑未取得真实例证 |
| E05 | 导出职业上下文包 | 只含选择字段，不含私密日记或 key | 已验证 | test_context_pack_excludes_sensitive |
| E06 | 旧产物输入变化 | 标记历史/过期，不静默覆盖 | 已验证 | test_review_versions_and_artifacts |
| E07 | 导出与页面核对 | 来源、版本及实际内容一致 | 已验证 | test_review_versions_and_artifacts |
| F01 | 删除记录并重开会话 | 原文及相关缓存/报告不可泄漏 | 已验证 | test_auth_privacy |
| F02 | 删除时存在活动 CLI/Worker | 撤销提交权限、取消并回收资源 | 已验证 | test_auth_privacy |
| F03 | 改变模型授权范围 | 旧提案、缓存不绕过新范围 | 已验证 | 权限与审计回归 |
| F04 | 注销账户 | 新增表、索引、文件、通知、进程均清理 | 已验证 | test_auth_privacy（含新增表清理） |
| F05 | Demo 与真实空间切换 | 无数据污染、跨用户请求拒绝 | 已验证 | Demo 隔离与权限测试 |
| F06 | 完整 Windows / Web E2E | 导入→确认→目标→行动→复盘→导出→删除可完成 | 待验证 | Windows WebView 已完成；Web 个人入口已接通账号授权，自托管端到端仍待验证 |
| G01 | 修改继承项目履历，再查询个人档案/职业画像 | 共同权威记录、投影更新；无第二份可独立编辑的冲突副本 | 已验证 | 继承档案回归 |
| G02 | 修改通用目标，旧职业学习进度存在 | 目标或关联变化不覆盖旧计划实际记录 | 已验证 | 继承学习进度回归 |
| G03 | 同一历史事件来自两个文件 | 展示重复候选；用户确认关联，保留两来源，删除一个来源不伪造另一来源 | 已验证 | 来源去重与冲突测试 |
| G04 | 单值约束重叠且日期不明 | 进入冲突审阅，不自动 latest-wins | 已验证 | test_personal_profile_s2 |
| G05 | 未来约束预先生效记录 | 当前仍用旧值，未来区间查询显示新值 | 已验证 | test_personal_profile_s2 |
| G06 | 后补订正过去事实，同时查询两个知识截点 | valid_at/known_at 输出正确；已删信息不通过历史复活 | 已验证 | test_personal_profile_s2 |
| G07 | 不相关领域修改时保存已有草稿 | 不误报冲突；相关源版本/授权变化必须重新审核 | 已验证 | 并发与版本测试 |
| G08 | 相同幂等键不同请求体 | 返回冲突，不覆盖旧操作结果 | 已验证 | 幂等键冲突测试 |
| G09 | 并发激活两份均单独可行的计划 | 全域账本重新校验，不能总超预算 | 待验证 | 账本摘要已按激活计划统一核算并通过 SQLite 回归；PostgreSQL 并发待验证 |
| G10 | 行动实际耗时超过预计 | 保留真实日志，提示偏差，不篡改预计或拒绝真实投入 | 已验证 | test_personal_planning_s3 |
| G11 | 固定责任已扣除的可支配时间 | 不二次扣除；同一行动关联多个目标去重 | 已验证 | test_personal_planning_s3 |
| G12 | 未知时间、未来愿景、无截止日期 | 允许保存草稿/愿景，不声称计划已验证可行 | 已验证 | test_personal_planning_s3 |
| G13 | 使用自备远程 embedding / rerank | 权限检查与 LLM 一致，未授权不得发送 | 待验证 | 合成 HTTP 验证单独授权、正文范围、在途撤权和来源删除；真实远程提供者待验证 |
| G14 | 用户授权仅本次任务，换模型提供者 | 重新确认；缓存、历史会话、子代理不得扩大授权 | 待验证 | 换模型提供者的重新授权未验证 |
| G15 | 删除时外部模型正在响应 | 无最终写入或后续泄漏；说明已发请求不能撤回 | 待验证 | 外部模型在途删除竞态未验证 |
| G16 | 删除一个用于多来源产物的记录 | 按依赖重新生成或撤回产物，不只删除引用 ID | 待验证 | 已复验撤回陈述后清理复盘、产物各版本和账号导出。跨全部资料类型的撤回仍需验证 |
| G17 | 原空间恢复含已删除内容的旧备份 | 默认不恢复被撤销信息；有明确人工重新导入选项 | 已验证（SQLite 工具） | `test_backup_restore_guard` 验证默认拒绝；显式确认不能覆盖已撤权的披露规则或丢失来源复核状态 |
| G18 | 空白空间恢复备份 | 预览敏感资料、无凭证/租约/自动任务激活；保留合法关联 | 已验证 | `test_blank_space_restore_drill_requires_explicit_confirmation`：空白目标默认不变，显式确认后恢复合法记录与迁移版本 |
| G19 | 无 Docker、无模型的 Windows 安装 | 可记录、编辑、手动目标、读取、导出；AI 明确未配置 | 已验证 | `c6bdc7a` 的实际安装包，默认 demo 模型，离线手工链路通过 |
| G20 | 日记仅保存且后续导入职业资料 | 私密日记不参与职业检索、外发、简历或报告 | 已验证 | test_context_pack_excludes_sensitive |
| G21 | 用户切换空间时请求尚未完成 | 旧请求结果不会写进新空间 UI | 待验证 | 空间切换在途请求竞态未验证 |
| G22 | README 中支持格式与能力清单 | 与实测发行版一致，选配及未实现能力明确区分 | 已验证（文档核对） | 发布文档与实测能力核对 |
| G23 | 学习/项目/生活三个领域组成周复盘 | 同一个行动只算一次，事实/反思/建议可回查 | 已验证 | test_review_versions_and_artifacts |
| G24 | 批量审阅导入聊天候选并拒绝一条 | 只确认用户选择的项，拒绝项不进入事实，部分失败可恢复 | 已验证 | test_import_preview_commit_branches_and_withdrawal |
| G25 | 完整产品新手验收 | 无需技术教程，能导入、查看档案、生成计划、记录进度、复盘、导出 | 待验证 | Web 个人入口已接通；账号授权下的独立新手操作证据待补 |
| H01 | 约束修改后同时从档案、计划、职业学习查询 | 只从 Constraint/权威适配服务读取，不生成第二个可编辑 claim | 已验证 | test_personal_profile_s2 |
| H02 | 确认一条假设/反思/未来愿望 | 类型不晋升为事实，事实查询与产物保持边界 | 已验证 | test_personal_profile_s2 |
| H03 | 旧陈述 superseded 后查询旧 known_at | 旧版本仍为当时已知；当前权威权限和删除仍生效 | 已验证 | test_personal_profile_s2 |
| H04 | 录入时间早于审核时间；无起始日自陈 | 审核前不作为已知确认事实；当前可用的未知起始不伪造历史 | 已验证 | test_personal_profile_s2 |
| H05 | 解析或索引失败、无模型、用户仅保存 | 原始源不丢；阶段状态分离；重试不重复；离线手工流程可用 | 已验证 | test_personal_import |
| H06 | 同周 480 分钟预留，180 分钟实际 | 总占用仍为 480；完成后释放剩余；同一行动不重复计时 | 已验证 | test_shared_weekly_ledger_conflict_and_history |
| H07 | 实际超支或用户收紧时间预算 | 保存事实、标 needs_replan；阻止新增超额占用，不自动篡改历史 | 已验证 | test_personal_planning_s3 |
| H08 | 暂停/恢复/取消共享行动或目标 | 仍有活跃关联时保留必要占用；恢复重新校验；历史实际保留 | 已验证 | test_personal_planning_s3 |
| H09 | 职业学习计划由原页面与 Agent 同时激活 | 统一资源锁与校验；不绕过全域账本 | 已验证 | `test_career_learning_activation_uses_one_shared_ledger`、Agent 写工具审批门禁测试；原职业学习接口与 Agent 共用激活服务和周账本 |
| H10 | 跨计划依赖环、跨周行动与时区变化 | 识别冲突；窗口分配明确；旧日志不随时区重写 | 已验证 | test_stale_versions_and_cycle_rejected |
| H11 | 仅本次任务授权后 Scheduler 再运行 | 不复用短期许可；暂停或只执行授权部分 | 已验证 | 调度授权测试（模拟时钟） |
| H12 | 撤权与新模型 dispatch、SSE 缓冲输出竞态 | 栅栏后拒绝新准入、发送及结算；在途不可撤回边界明确 | 部分验证 | 选材 Agent 出站前和结算时复核，未结算草稿不写入 SSE 历史。合成慢流与持久化测试见 Z04–Z05，真实远程服务待验证 |
| H13 | 恢复失败或旧备份超保留期 | 暂存校验、现有空间不被覆盖；无法判断删除历史时要求新导入确认 | 待验证 | test_backup_restore_guard 验证默认拒绝与显式确认；保留期策略仍待验证 |
| H14 | 两来源的陈述/报告撤回其中一个 | 立即阻止旧派生读取；仅根据剩余合法源核验重建，独立自陈不误删 | 已验证 | test_personal_profile_s2 |
| H15 | 安装包构建 SHA 与正式 tag/资产不一致 | 发布门禁拒绝；安装验收、校验值、来源记录对应同一目标快照 | 待验证 | 当前候选未构建正式资产，SHA 门禁未触发 |
| H16 | GitHub 必需任务被跳过或 base/head 改变 | 同一合并候选重新验证；文档任务可 N/A 但关键检查不能假绿 | 已验证 | PR #8 在 main 保护下重新运行 quality 工作流，8 个 job 全部成功（含 docker-smoke 与 LifeLens required checks），无跳过关键检查；运行 46851252672 |

## 补充验证（2026-12-22，历史行状态不变）

| 编号 | 状态 | 新增证据 |
| --- | --- | --- |
| G21 | 已验证（本地前端栅栏） | `lib/workspace-scope.ts` 抽出工作区请求栅栏，`lib/workspace-scope.test.mjs` 验证 `resetWorkspaceRequests()` 会中断旧 scope 的 in-flight 请求、迟到响应被 `AbortError` 拒绝、新 workspace 获得独立未中止 scope；`setAccessToken`、`clearAccessToken`、`connectDesktopServer`、`selectLocalDesktopServer` 均调用同一栅栏。 |

## 补充验证（2026-12-22 剩余 16 项逐项核对，历史行口径不变）

| 编号 | 状态 | 新增证据或边界 |
| --- | --- | --- |
| A04 | 已验证（本地自动化） | `tests/test_personal_reflection_s4.py::test_migration_preview_commit_and_idempotency`：同一旧档案重复预览/提交映射到相同记录 ID，重复提交不新增记录，重放预览结果一致。 |
| A07 | 已验证（本地自动化） | `tests/test_round5_d_contracts.py::test_unit_without_frozen_contract_is_not_dispatched` 与 `test_intelligence_resilience.py::test_settle_rejects_result_when_source_deleted_in_flight`、`test_round26_execution_matrix.py::test_m16_second_worker_cannot_claim_a_leased_unit`：同一冻结 manifest/租约/快照契约下，缺契约不派发、来源变化不发布、第二个 worker 不重复领取。 |
| C08 | 外部条件受限 | 本机无 PostgreSQL/Qdrant 服务；向量索引同步未取得真实例证，不把 `retrieval_backend=local` 冒称为真实向量库。 |
| D09 | 已验证（本地自动化） | `tests/test_round35_budget_exhaustion.py::test_d09_insufficient_budget_closes_unit_without_dispatch`：前序预留 450/500 tokens 后 worker 不再领取，Unit 置 `insufficient_budget`，父任务计费状态 `exhausted`，不新增 held 计费回执、不发起模型调用。 |
| D10 | 部分验证（本地恢复已覆盖） | `tests/test_remediation_privacy.py::test_personal_assistant_recovers_plan_approval_without_duplicate_draft`：完成后的服务端结果可回执恢复，重复审批只生成一份草稿，改选被 409 拒绝；`tests/test_round36_crash_and_restore_failures.py` 进一步验证租约过期后已派发→`unknown`/`unknown_result`（不再免费重试）、未派发→`cancelled`/`expired` 并回到队列重新领取且 attempt_no 递增；真实服务进程崩溃仍未实测。 |
| E04 | 已验证（本地自动化） | `tests/test_agent_wake.py` 的 `test_reconcile_applies_skip_and_run_once`、`test_reconcile_is_idempotent_for_same_window`、`test_scheduler_startup_reconciles_the_downtime_gap`：休眠/重启造成的 due 间隙按 skip/run_once 补偿且同窗口幂等。 |
| F06 | 部分验证（Web 本地端到端已重跑） | 本地生产构建 + 隔离 SQLite API + Chromium 重跑 `signed-in personal workbench saves, plans, reviews and exports real data` 通过；当前源码未在 Windows WebView 安装包重跑完整链路。 |
| G09 | 外部条件受限 | 本机无 PostgreSQL 服务；SQLite 并发账本回归已通过，但不替代 PostgreSQL 并发激活真实验证。 |
| G13 | 外部条件受限 | 合成 HTTP 已验证单独授权、正文范围、在途撤权与来源删除；无真实远程 embedding/rerank 提供者凭证。 |
| G14 | 已验证（本地自动化） | `tests/test_remediation_privacy.py::test_provider_changes_and_expiry_reject_before_dispatch` 与 `test_q22_competing_schedulers_fence_model_switch_and_abandoned_send`：模型/接收方/授权变化在派发前被拒，旧授权不继承到新提供者。 |
| G15 | 部分验证（本地拦截已覆盖） | `tests/test_remediation_privacy.py::test_inflight_revocation_discards_response_and_prevents_replays`、`test_revocation_during_dispatch_preparation_stops_actual_transport`：本地 stub 在途撤权后响应被丢弃且不可重放；真实外部模型在途删除竞态未实测。 |
| G16 | 部分验证（多来源撤回已覆盖主要路径） | `tests/test_round7_erasure_copies.py`、`test_remediation_privacy.py::test_decision_deletion_revokes_inflight_task_and_dependent_output`、`test_round33_export_delete_inventory.py`：跨 Finding/Claim/复盘/产物/账本导出与账号删除的撤回清理已验证；所有资料类型组合未穷尽。 |
| G25 | 外部/授权受限 | 独立新手 30 天试用由负责人决定取消，不以合成 E2E 冒充真实新手证据。 |
| H12 | 部分验证（本地合成竞态已覆盖） | `tests/test_remediation_privacy.py::test_q22_competing_schedulers_fence_model_switch_and_abandoned_send`、Z04–Z05 合成慢流与持久化测试：撤权/调度竞态在本地可观测；真实远程服务未实测。 |
| H13 | 部分验证（默认拒绝与恢复失败已覆盖） | `tests/test_round10_backup_tombstones.py`、`test_backup_restore_guard`：默认拒绝与显式确认已验证；`tests/test_round36_crash_and_restore_failures.py` 验证损坏快照 `--verify` 返回 1、schema 版本不匹配与损坏快照 `--restore` 均返回 2 且不覆盖现有空间；旧备份超保留期策略仍待定义与实测。 |
| H15 | 发布授权受限 | 未发布、未创建正式 tag/资产，SHA 门禁无法在真实 Release 上触发；不伪造发布证据。 |

## 汇总

- 场景总数：91
- 已验证 70 项（含 2026-12-22 补充验证的 G21）；已验证（合成样例） 4 项；已验证（文档核对） 1 项；待验证 16 项（历史行口径不变）。2026-12-22 逐项核对：A04/A07/D09/E04/G14 已由本地自动化补验，D10/F06/G15/G16/H12/H13 已补本地部分证据，C08/G09/G13/G25/H15 仍受外部条件或发布授权限制；详见上方补充表。

正式发布门禁要求适用的必需项全部通过。当前候选仍有上表所列待验证项目，因此不宣称完整首发定义已达成。
