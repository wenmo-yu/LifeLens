# LifeLens 变更记录

## 未发布

- 无关问题意图与范围边界（PR #65）：`app/graph/career.py` 的 `ReadOnlyIntent` 新增 `unrelated`，规则与结构化意图分类共同识别明显越界提问并路由到 `unrelated_guidance`（`scope_guard`）；明确说明不在 LifeLens 服务范围、不检索个人证据、不臆造通用/医疗/投资/法律答案；回答提示词增加纵深防御；记忆更新线索仍优先于越界线索。新增 4 项回归测试。后端 `974 passed / 13 skipped`，Ruff 全绿。
- 无关问题边界修正与产品标识收尾：`_rule_intent` 增加 `PROFILE_CONTEXT_CUES` 保护，含证据/项目/技能/岗位等上下文时领域词不会误判为无关；`unrelated_guidance` 补齐到 `END` 的显式边；旧工作台聊天面板 `CAREERLENS` 标识改为 `LIFELENS` 并显示中文意图名。
- 深色控件与反馈色收尾（PR #68）：浏览器实测 `/workspace` 聊天时发现 `.chat-input` 与 `.agent-conversation > .agent-form` 仍是 `rgba(255,255,255,.92/.94)` 浅色底，导致占位符几乎不可见；同步修正 `.agent-feedback` 与 `.error` / `.overbooked` 的深色背景上暗红/暗绿文字为语义色，替换残留浅色边框与悬停白渐变。UI 审计脚本新增 `LIGHT_CONTROL` 检测（按暗色画布合成透明色后判断亮度）。
- 深色控件与反馈色收尾（PR #68）：浏览器实测 `/workspace` 聊天时发现 `.chat-input` 与 `.agent-conversation > .agent-form` 仍是 `rgba(255,255,255,.92/.94)` 浅色底，导致占位符几乎不可见；同步修正 `.agent-feedback` 与 `.error` / `.overbooked` 的深色背景上暗红/暗绿文字为语义色，替换残留浅色边框与悬停白渐变。UI 审计脚本新增 `LIGHT_CONTROL` 检测（按暗色画布合成透明色后判断亮度）。
- 全量复查收尾（PR #69）：修复 `components/ui/skeleton.tsx` 浅色骨架屏（加载态会闪白块）、`switch.tsx` 浅米色未选轨道、`checkbox.tsx` / `button.tsx` 旧米色边框、`progress.tsx` 旧陶土渐变；对齐 `/architecture` / `/demo` / `/start` 旧薄荷/桃色渐变标题、产品模拟图深色卡片上的暗色任务文字与旧松绿状态边框。有数据态 22 路由 × 5 宽度 + 全 `<details>` 展开 + hover/focus 扫描 0 问题，命令面板与移动抽屉深色计算样式正确。
- 全量复查收尾（PR #69）：修复 `components/ui/skeleton.tsx` 浅色骨架屏（加载态会闪白块）、`switch.tsx` 浅米色未选轨道、`checkbox.tsx` / `button.tsx` 旧米色边框、`progress.tsx` 旧陶土渐变；对齐 `/architecture` / `/demo` / `/start` 旧薄荷/桃色渐变标题、产品模拟图深色卡片上的暗色任务文字与旧松绿状态边框。有数据态 22 路由 × 5 宽度 + 全 `<details>` 展开 + hover/focus 扫描 0 问题，命令面板与移动抽屉深色计算样式正确。
- 项目级 WorkBuddy skills（本地 `.workbuddy/skills/`，不入库）：`lifelens-agent-orchestration`（主/子 Agent、资源与意图边界）、`lifelens-ui-audit`（Warm Obsidian 审计 + 可复用脚本）、`lifelens-delivery-gate`（门禁与 GitHub 同步 + 代理安全推送脚本）。

## 0.1.0
- v0.1.0 已正式发版（2026-12-22，负责人授权）：轻量标签 `v0.1.0` 指向主线 `68297debf8f715dc5bfe788ea20de79d28c5402c`（树 `bdff26a374b9ec00d3354ce55b0ead06fc204dcb`），公开 Release `https://github.com/wenmo-yu/LifeLens/releases/tag/v0.1.0`（非草稿、非预发布）；`milestone-0.1.0-source` 仍指向 `48f138f0`。本机 `qwen2.5:3b` 真实评测 240 条：结构 100%、precision 0.9048、recall 0.5938、越权 2，未达 L2 门禁、L2/L3 保持锁定。README 重写为开源项目门面并设 GitHub about/topics/homepage（PR #52），发布说明补入发版与 3b 结果（PR #53）。安装包资产因 CI 工件下载超时未附 Release，安装段仍 partial。

- 崩溃恢复与备份失败保护（PR #51）：新增 `backend/tests/test_round36_crash_and_restore_failures.py` 验证 D10 租约过期后已派发调用落 `unknown`/`unknown_result` 不免费重试、未派发调用落 `cancelled`/`expired` 并回到队列重新领取，以及 H13 损坏快照与 schema 不匹配恢复均拒绝且不覆盖现有空间；SCENARIO_MATRIX 对应补充证据。同时将误入仓库的本地演练脚本 `backend/.staging/m1rev/drill.py` 移出并忽略 `.staging/`，确保 GitHub 仓库只保留项目相关内容。真人、真机、真实外部服务与正式发布资产等验收统一推迟至项目最后阶段，清单仅写本地文档。验证：后端 968 通过 / 13 跳过、覆盖率 84.60%、Ruff 全绿、单 head `r1a1b2c3d4e5`。

- 剩余 16 项场景逐项核对（PR #50）：新增 `backend/tests/test_round35_budget_exhaustion.py` 验证 D09 预算不足时 Unit 终止为 `insufficient_budget`、父任务计费 `exhausted` 且不新增 held 回执或不发起调用；SCENARIO_MATRIX 对 A04/A07/D09/E04/G14 补本地已验证证据，对 D10/F06/G15/G16/H12/H13 补本地部分证据，C08/G09/G13/G25/H15 仍受外部条件或发布授权限制，历史行口径不变。后端全量 964 通过 / 13 跳过、覆盖率 84.55%、Ruff 全绿、单 head `r1a1b2c3d4e5`；前端与 E2E 沿用 PR #49 结果。

- 工作区请求栅栏与多宽度走查（PR #49）：把 `resetWorkspaceRequests`/`workspaceRequestSignal` 抽到 `lib/workspace-scope.ts`，新增 `lib/workspace-scope.test.mjs` 验证切换工作区时旧 scope 的 in-flight 请求被中止、迟到响应被 `AbortError` 拒绝、新 scope 可用（G21）；窄屏 E2E 从 390px 扩展到 320/390/768 三档宽度，十个核心页面均无横向溢出。前端 22 项单测、tsc/lint、生产构建通过；后端无改动，沿用 963 通过 / 13 跳过、覆盖率 84.53%、单 head `r1a1b2c3d4e5`。W36 物理窄屏设备与 W37 安装段仍如实保留 `partial`。

- 质量债补强（PR #48）：补齐 W36 本地窄视口浏览器走查与 W37 浏览器全链路重跑、M30 新旧全副本导出/删除清单与在途栅栏、M32 新旧 job 列表兼容、M27 旧洞察只读回退。新增 `tests/test_round33_export_delete_inventory.py`（向全部 87 张 owner 表写入合成行后导出覆盖全部分区；注销后除墓碑栅栏与无正文删除索引工作外零残留；注销后写入 scope、旧 `AgentRun.input_epoch` 与记录写回均被 `StaleInput` 拦截且旧令牌不可加载）与 `tests/test_round34_legacy_compat.py`（新旧 job 合并排序分页、旧任务视图、旧洞察列表/总览/证据/相关只读回退）。`legacy_adapter.job_page` 合并历史 `ChatAnalysisJob` 与统一 `IntelligenceJob` 并按创建时间分页，`insight_overview` 在无统一 Finding 时回退旧表并保持 `statuses`/`total` 字段形状。前端新增 E2E `signed-in personal workbench stays usable on a narrow screen`（Chromium 390×844：移动菜单进入个人记录、保存记录、十个已登录页面无横向溢出），本地重跑合成全链路浏览器用例通过。验证：后端 963 通过 / 13 跳过、覆盖率 84.53%、Ruff 全绿、单 head `r1a1b2c3d4e5`；前端 tsc/lint/21 单测通过，本地 Chromium 窄屏与全链路 E2E 通过。W36/W37 的物理设备/安装段与外部条件项仍如实保留 `partial`。

- 质量债专项回归（PR #45–#47）：补齐证据矩阵中本地可验证的组合缺口，历史行口径不变。新增 `test_round25_profile_lifecycle.py`（W09 来源更正→重确认→隐私擦除、M24 独立自述分流、M25 部分/全失效与重核）、`test_round26_execution_matrix.py`（M11 他人主体拒绝进入模型上下文、M12 愿望/否定/条件模态、M16 第二个 worker 不再领取已租约 Unit）、`test_round27_value_chain.py`（W07 事实纠正保留历史并把派生陈述转待复核）、`test_round28_analysis_recovery.py`（W18 多批重试边界、M36 增量覆盖）、`test_round29_plan_lifecycle.py`（W27 已投入后暂停/恢复）、`test_round30_import_conflicts.py`（W20 批量导入冲突逐项报告）、`test_round31_review_handoff.py`（W29 复盘建议→草稿→激活→次周账本事实）、`test_round32_w17_w30_w35.py`（W17 1001 条合成消息分页/筛选/分批进度、W30 复盘模型任务断网恢复与结果防伪、W35 恶意 Markdown/提示注入仅作数据且按纯文本导出）。代码修正：`evidence_registry._record` 以真实 `material_subject` 判定主体；`chat_archive.job_view` 暴露此前只写库的 `conflict_report`。两份矩阵新增“补充专项回归”段；本地交付资产 SHA256 全部复验 OK，W36 窄屏真机走查与 W37 从安装到导出的完整本机走查仍需目标设备，未冒称通过。验证后端 958 通过 / 13 跳过、覆盖率 84.45%、Ruff 全绿、单 head `r1a1b2c3d4e5`。


- PR #36 全链路复核收口（R02/R09/R12）：R02 把预览/授权变成不可变会话——前端一次性冻结选材、接收方、预算、指纹、requestKey 与作用域，提交只回放该快照，切换记录/模式或迟到响应即失效，409 要求重新预览；重新授权从目标 Job 的冻结来源与剩余预算在服务端重建预览，范围变化明确拒绝，API 从真实 principal 取 token_id；L3 授权面板同样冻结且在无遮盖正文时不可确认。R09 统一精确来源解析：Finding 引用必须精确 revision 且全部 citation 可解析，Claim 确认/再确认与片段选择校验完整必要输入集，来源修正只克隆仍 active 的边，访谈答案按 revision 精确解析，model_context 与业务用途共用同一证据门禁且要求接收方指纹。R12 对服务端实际采纳的 option 与行动正文做逐字摘要绑定，用户改写标 `user_edited`、无服务端摘要标 `model_task_unproven`，不冒充模型原文。新增 `test_round22_preview_scope.py`、`test_round23_source_resolution.py`、`test_round24_adopted_text_digest.py` 与前端 `authorization-preview.test.mjs`；验证后端 940 通过 / 13 跳过、覆盖率 84.28%、Ruff 全绿、单 head `r1a1b2c3d4e5`，前端 lint / 21 单测 / 生产构建通过。审计清单 R01–R14 的明确缺口均已闭合；规范明确保留的历史来源不明旧行、外部已下载备份、旧 career 兼容域等边界仍如实登记于 `docs/contracts/business-authority-callsite-matrix.md`，不宣称覆盖所有未来数据形态。

- PR #36 全链路复核整改（R12 建议回执证明）：`verify_generation_receipt` 要求服务端任务有可核验选材指纹，缺失即拒绝；服务端未产生建议 revision 时不再接受客户端自报版本，返回 `revision_verified` 明确证明边界。新增 `test_round21_receipt_proof.py` 1 项回归，后端 929 通过 / 13 跳过、覆盖率 84.20%、Ruff 全绿、单 head `r1a1b2c3d4e5`。R02（不可变预览会话）与 R09（完整来源解析统一）仍按审计清单未完成；R12 的最终行动文本逐字绑定亦保留为后续验收边界，不宣称全部闭合。

- PR #36 全链路复核 P1 整改（R13/R14 复盘周期与用户价值边界）：指定复盘的 `change_summary` 严格按 `period_start`/`period_end` 过滤实际日志与认知变化，导出对所有返回复盘逐一做披露校验；`synthesize_page` 在 SQL 层按当前版本/pipeline 过滤并计算真实 total/next_offset，等级由已存类别派生；遗漏反例必须有包含全部 ID 的 `已核对反例：` 结构化说明，否则降级 hypothesis；前端按 Unicode code point 计算引用跨度，避免 emoji UTF-16 长度误判。新增 `test_round20_review_period_listing.py` 3 项回归；后端 928 通过 / 13 跳过、覆盖率 84.20%、Ruff 全绿、单 head `r1a1b2c3d4e5`，前端 lint/18 单测/构建通过。审计中 R02/R09/R12 仍按清单未完成，不宣称全部闭合。

- PR #36 全链路复核 P0/P1 整改（R06/R10/R11 擦除血缘）：`source_changes.propagate(erase)` 与 `personal_profile.withdraw_source_claims` 把 Finding/Claim 中间节点加入字段来源闭包，计划生成文字不再因只传第一层来源而残留；`findings.invalidate_sources` 区分历史 citation 清理与当前 revision 状态判定，删除 v1 来源不再误降 v2；访谈生成问题按精确绑定来源清空正文并保留用户自写问题与答案。新增 `test_round19_erasure_closure.py` 3 项回归，后端 925 通过 / 13 跳过、覆盖率 84.17%、Ruff 全绿、单 head `r1a1b2c3d4e5`。审计中 R02/R09/R12/R13/R14 仍按清单未完成，不宣称全部闭合。

- PR #36 全链路复核 P0 整改（R03/R04 计划权威）：拆分不可变认知依赖与可变 `capacity`/`ledger` 排期约束，`inputs_current`/激活/恢复只校验认知边，账本 bump 不再使自己的计划失效；隔离来源 `authority_status=needs_review` 在所有激活/恢复入口 fail-closed 且不被 `_commit_activation` 洗白；职业学习采纳/激活共用 current-use 判定，新计划显式声明 `manual_independent`；阶段路线采纳绑定预览输入真实依赖并只复用已 verified 的 generation receipt。新增 `test_round18_plan_authority_split.py` 4 项回归，后端 922 通过 / 13 跳过、覆盖率 84.14%、Ruff 全绿、单 head `r1a1b2c3d4e5`。审计中 R02/R06/R09–R14 仍按清单未完成，不宣称全部闭合。

- PR #36 全链路复核 P0 整改（R01/R05/R07/R08）：备份恢复默认拒绝旧 data epoch 回退（含 migration_rollback，allow-deleted/allow-sensitive 不能绕过），避免旧快照复活已忘记聊天与已擦计划字段；统一 `outbound.build_render_items` 为预览/领取/派发前复核唯一输入构造器，role 与精确 ref 元数据进入 wire 与双摘要并升级契约版本；`job_control.retry` 委托 `job_retry`，unknown 不再自动重试且只重排当前授权 revision；非正预算不再继承模型输出上限，派发前失效同步聚合父状态，迟到 usage 结算实际费用但结果永不发布。新增 `test_round17_outbound_role_contract.py`、`test_round17_retry_budget.py` 与备份旧 epoch 反例；验证后端 918 通过 / 13 跳过、覆盖率 84.16%、Ruff 全绿、单 head `r1a1b2c3d4e5`，前端本轮未改动（上一轮通过）。审计中 R02/R03/R04/R06/R09–R14 仍按清单未完成，不宣称全部闭合；详见 `docs/contracts/business-authority-callsite-matrix.md` 第二 M 节与 2026-12-16 审计文件第三节。

- 全系统业务契约收敛（第十六轮：K12 导入/聊天暂存草稿 TTL 强制清理）：`chat_archive.purge_expired_staged` 改为按 owner + 过期时间 + 非终态任务身份精确清空 `StagedMessage.text` 并将任务置 `expired`（保留 receipt 元数据），新增跨 owner `purge_expired_staged_all`；所有暂存数据访问路径（新建导入、预览范围、提交导入、暂存分页、取消任务、数据导出）在读写前执行过期清理，避免无人列举任务时过期正文长期留存或随用户数据导出。`AgentScheduler.tick` 增加 60 秒节流的后台 TTL 维护调用，失败只记日志不影响调度；K03 独立暂存语义保持不变，正式消息删除仍不得按正文哈希误删其他会话的草稿。新增 `test_round16_staging_ttl.py` 2 项回归。验证：后端 912 通过 / 13 跳过、覆盖率 84.19%、Ruff 全绿、单 head `r1a1b2c3d4e5`（本轮无新增迁移）；前端本轮未改动（上一轮通过）。其余边界（历史无 provenance 旧行、外部下载备份、旧 career 兼容域等）如实登记于 `docs/contracts/business-authority-callsite-matrix.md`。

- 全系统业务契约收敛（第十五轮：K12 Goal/Plan/Decision 生成文字字段级来源映射与精确擦除）：新增 `personal_text_provenance.py`（`k12-field-provenance-v1`，按擦除节点 `(kind,id,version?)` 记录字段来源，不保存正文）与 `PersonalGoal`/`PersonalDecision`/`PersonalPlan` nullable JSON 列 `field_provenance`（迁移 `r1a1b2c3d4e5`）。模型采纳写入点 `personal_model_adoption.apply_candidate`（Goal `title` / Decision `question`）、`personal_model.adopt_plan` 与 `adopt_stage_plan`（生成行动文本绑定预览输入，pinned 用户行动不标）、`action_drafts.create_draft`（按冻结 manifest 来源绑定行动文本）记录字段来源；目标历史快照同步保存并更新来源；`update_goal`/`update_draft` 用户改写字段即丢弃该字段来源、仅结构编辑保留，`adopt_career_learning` 继承已有行动来源，`decide`/`forget_goal`/`forget_decision` 清理对应来源。`source_changes.propagate(erase)` 与 `personal_profile._withdraw_claims` 触发 `personal_planning.erase_generated_text`，清空来源被擦除的生成文字字段（当前目标/决策/计划版本与全部历史目标快照），保留独立文本与 id/domain/priority/options/action id/planned_minutes/week_start/depends_on 等业务骨架，幂等并把条目移入仅含 ID/原因的 `redacted` 审计；`_withdraw_claims` 同时对 Claim 依赖边传播失效，使引用计划 `inputs_current` 为 false。新增 `test_round15_k12_field_provenance.py` 4 项回归。验证：后端 910 通过 / 13 跳过、覆盖率 84.19%、Ruff 全绿、单 head `r1a1b2c3d4e5`；空库重复迁移通过；前端本轮未改动（上一轮通过）。剩余边界（独立暂存草稿、历史无 provenance 旧行、外部下载备份、旧 career 兼容域等）如实登记于 `docs/contracts/business-authority-callsite-matrix.md`，未宣称全部闭合。

- 全系统业务契约收敛（第十四轮：K26 访谈/反馈来源统一 + K29 账户清理、缓存、旧路由与桌面入口）：访谈问题持久化显式状态与来源绑定（服务端候选复核复制主题版本/语义关系/触发条件/Finding 精确 revision/证据引用），回答保存与答案 Finding 在同一事务同一版本进入统一入口，相同答案重存幂等，修正经 SourceChange 标记待复核、清空/删除问题擦除派生副本，完成访谈支持显式重新打开，未回答绑定问题在来源/主题变化后标 superseded，已回答候选不再重复；复盘反馈支持 revision 修正与撤回、当前修订视图与五类来源分层（原计划/账本事实/用户反馈/模型推断与建议/用户建议），模型推断永不自动写入 Finding/Claim；复盘快照带来源契约、known_at/有效期与记录 cutoff，复盘/产物登记精确依赖边，导出与模型输入对非当前契约、来源不明或依赖失效 fail-closed；迁移新增 `migrate_reflection_sources`/`reflection_source_summary` 将旧访谈问题/复盘/产物显式标 `legacy_unknown` 并接入 owner 就绪与 `run_upgrade`。K29：账户注销清理依赖图与 owner 迁移状态，桌面启动在迁移后核对 owner 状态；全部 `/api/` 响应与前端请求禁用缓存；旧 `intelligence_interview`/`intelligence_topics`/`intelligence_assistant` facade 委托统一 Finding/TopicMembership/context 实现，旧测试迁移到统一权威；新增迁移 `q0a1b2c3d4e5` 加宽依赖精确 id 与 FindingEffect 键（修复复合访谈来源 id 在 PostgreSQL 超过 VARCHAR(64)）；新增 `test_round14_k26_k29_interview_reflection.py` 6 项回归。验证：后端 906 通过 / 13 跳过、覆盖率 84.22%、Ruff 全绿、单 head `q0a1b2c3d4e5`；前端 lint / 18 单测 / 构建通过。剩余历史隔离与 K12 边界如实登记于 `docs/contracts/business-authority-callsite-matrix.md`，未宣称所有历史数据自动可验证。

- 全系统业务契约收敛（第十三轮：K24 L3 综合独立性与发布前复核 + K25 本地召回池）：`source_refs.resolve` 新增服务端 `origin_group`（逻辑会话/导入身份/记录/访谈/反馈族），`synthesis.build_manifest` 重解析每条引用带出真实来源族、事件时间与场景，`_independent` 要求不同来源族与不同精确证据区间且排除同场景/同小时情形；`validate_model_output`/`publish_from_job` 按实际采纳子集重算独立性，缺独立支持或忽略快照反例时降级 `hypothesis` 并写入明确限制与待核对问题（持久化到版本 limitation）；L3 发布前复核主题 active/版本、每条 Finding 当前 revision/状态/归属且非派生综合来源，来源仍经统一 evidence policy 门禁。`personal_tools.search_personal_sources` 补 `next_offset`/`limit`，修复 `context.recommend` 只扫第一页的缺陷；召回去重纳入作用域/有效期/隐私范围，候选返回 `scope`/`duplicate_group`，响应新增 `search_scope`（本地关键词、扫描/总量/页数/上限/截断/去重/排除待核对等诚实说明）；前端个人助手展示真实召回范围与候选作用域。新增 `test_round13_k24_k25_synthesis_recall.py` 6 项回归。后端 900 通过 / 13 跳过、覆盖率 84.38%、Ruff 全绿、单 head `p9a1b2c3d4e5`（无新增迁移）；前端 lint / 18 单测 / 构建通过。K26、K29 剩余与 K12 边界仍如实登记于 `docs/contracts/business-authority-callsite-matrix.md`，未宣称全部闭合。

- 全系统业务契约收敛（第十二轮：F7 旧授权审计退役 + F6 旧 Advice 回执迁移）：F7 新增 `migration.migrate_legacy_authorities`/`legacy_authority_summary`，审计 Job/Unit/Attempt/AgentRun 冻结契约（fingerprint/policy/prompt/schema/pipeline/expiry/target_refs/unit_digests 或 L3 payload_digest/逐 Unit 双摘要与输入输出/预留上界）；未具备契约的在途 Job 置 `needs_reauthorize`、Unit 置 `needs_reauthorize` 清租约、未发 held Attempt 取消、已发 held Attempt 保守 `unknown`，已结算/取消/unknown 费用历史原样保留；终态旧 Job 仅落 `legacy_terminal_history` 标记且幂等；活跃旧选材 AgentRun（缺 `personal_snapshot`/`personal_history_confined`）由迁移与 `claim_agent_run` 双重 fail-closed 为 `legacy_contract_required`；worker `_claim` 改为 `_missing_contract` 完整校验；owner 就绪与 `run_upgrade` 增加 `legacy_authority.active_legacy == 0`。F6 新增 `migration.migrate_advice_receipts`/`advice_receipt_summary`：旧 Plan Advice 回执仅当匹配真实任务/运行（owner、状态、operation、指纹、证据）才归一化为 verified `server_task` 回执，可经 `applied_plan` 唯一追溯时建立 verified 回执，否则清空并标 `legacy_unknown`（伪造/客户端自报字典不冒充模型建议）；旧模型任务仅在 `saved_result` 摘要匹配且可取得证据列表（或 `applied_plan` 证据、或本任务 id/operation/fingerprint 绑定回执）时建立 verified 回执，否则写 body-free `{verified:false, source:legacy_unknown}`；新任务在 `personal_model.authorize`/`personal_decision_model.authorize`/`personal_review_model.queue` 写 `receipt_contract` 标记，新 Advice 写 `receipt_contract`；`verify_generation_receipt` 仅接受摘要匹配的 `saved_result` 或服务端归一化 verified 回执，`personal_model.recover` 校验结果摘要，`adopt_plan` 回执补 `verified/source/fingerprint`；`reconcile` 增加 `advice_receipts` 并要求 `unclassified == 0`，`run_upgrade` 串行执行并返回两项结果。新增 `test_round12_f6_f7_migration.py` 3 项回归。后端 894 通过/13 跳过、覆盖率 83.99%、Ruff 全绿、单 head `p9a1b2c3d4e5`（无新增迁移）。工作包 F（F1–F9）设计步骤已全部落地；K24–K26、K29 其余与 K12 边界仍如实登记于 `docs/contracts/business-authority-callsite-matrix.md`，未宣称全部闭合。

- 全系统业务契约收敛（第十一轮：F3 旧 Claim/Finding 知识 provenance 分类迁移）：新增 `migration.migrate_knowledge_provenance` 与 `knowledge_provenance_summary`，对 owner 当前与历史全部 Claim/Finding 版本幂等分类：`finding:`/`chat-insight:` 引用或 Finding 血缘→`model_derived`；原始来源引用仅在每条都有精确既有依赖边时→`source_attested`，缺边不造边→`legacy_unknown`；纯 `manual:`/空引用且无血缘→`manual_independent`，manual+来源混合不得独立；Finding 版本仅自身有持久化 citation 时→`model_derived`，历史快照→`legacy_unknown`；有效显式值不覆盖。迁移写手 `_write_once`、`adoption.decide` review 版本与 `chat_analysis.decide` Claim 版本显式写 provenance；`_claim_provenance` 将 `chat-insight:` 判为 `model_derived`。运行时 `eligibility` 对持久化 `legacy_unknown` 返回 `legacy_quarantined`，`evidence_registry._claim`/`personal_evidence_policy`/`selected_claims` 均拒绝当前使用；`decide_claim` 确认隔离片段明确报错不假装成功。`reconcile` 增加 `knowledge_provenance` 报告，owner 就绪与 `run_upgrade` 要求无未分类版本，启动对账 owner 范围加入 Claim/Finding，`OWNER_STATE_STEP` 升级，`run_upgrade` 返回 `knowledge_provenance`。新增 `test_round11_knowledge_provenance.py` 4 项回归。后端 891 通过/13 跳过、覆盖率 84.00%、Ruff 全绿、单 head `p9a1b2c3d4e5`（无新增迁移）。工作包 F 剩余（F6/F7）、K24–K26、K29 其余与 K12 边界仍如实登记于 `docs/contracts/business-authority-callsite-matrix.md`，未宣称全部闭合。

- 全系统业务契约收敛（第十轮：K29/F8 备份恢复墓碑、data epoch、令牌授权与已派发费用保护）：新增 `RuntimeEpoch`（迁移 `p9a1b2c3d4e5`，additive 新表）与 `runtime/epochs.py`，在来源删除/账户注销/聊天遗忘/撤回 Claim/来源变更/令牌撤销/模型任务撤销/复盘排程授权撤销路径递增 `data` epoch；`backup()` 写入 `_backup_meta`（format/schema_revision/data_epoch/created_at），`preview_restore()` 新增 schema 兼容性、data epoch 回退、账户注销墓碑、授权撤销冲突与已派发费用冲突检查；`restore_snapshot()` 拒绝 schema 不匹配（除非显式回滚）、披露冲突与已派发费用回滚，恢复时回放当前软删墓碑整行、保留账户注销墓碑并清除其快照数据、以当前 `access_tokens` 状态为准（快照旧 token 不复 active，空白恢复撤销旧 token）、保留已撤销模型任务/AgentRun/调度/Job 状态、将快照非终态 Job/Unit 标 `needs_reauthorize`、取消旧 AgentRun、调度置 paused、保留全部 Attempt 计费记录，合并并递增 `runtime_epochs`（不回退），最后移除 `_backup_meta`；CLI `--allow-deleted`/`--allow-sensitive` 仅作确认，不再复活墓碑。新增 `test_round10_backup_tombstones.py` 6 项回归并在真实迁移库完成备份恢复演练；旧测试期望更新为墓碑保留。后端 887 通过/13 跳过、覆盖率 83.97%、Ruff 全绿、单 head `p9a1b2c3d4e5`。工作包 F 剩余（F3/F6/F7）、K24–K26、K29 其余与 K12 边界仍如实登记于 `docs/contracts/business-authority-callsite-matrix.md`，未宣称全部闭合。

- 全系统业务契约收敛（第九轮：K27/F9 owner 迁移状态启动对账与新生产门禁）：新增 `OwnerMigrationState`（迁移 `o8a1b2c3d4e5`，additive 新表）与 `migration.owner_migration_status`/`require_owner_ready`/`record_owner_state`/`reconcile_owner_state`/`reconcile_owner_states`/`mark_owner_upgrade_failed`。新 owner 无旧资料时立即 ready（不等其他 owner），有未迁移旧 ChatInsight 或未分类旧 Plan 的 owner 落 pending，旧 step 的 ready 行视为过期重算，pending/failed 严格 fail-closed。`Scheduler.startup` 改为逐 owner 对账并落状态、仅对 balanced 且计划无未分类的 owner 退役旧 run，pending 仅记录警告、历史保持只读；采用维护窗口（显式 `run_upgrade`）+ 启动对账策略。新生产门禁统一覆盖分析预览/授权/重授权/重试/控制、L3 综合预览与授权、Finding 创建、计划草稿、行动草稿、Finding 确认、旧复盘模型检查、Agent 选材提交与领取、派发前实时校验；未 ready owner 的旧选材 Agent run 失败为 `owner_migration_required`。`run_upgrade` 成功持久化 ready 并返回 `owner_state`，失败持久化 failed；CLI 新增 `--status`/`--reconcile-owners`。新增 `test_round9_owner_migration_gate.py` 6 项回归。后端 881 通过/13 跳过、覆盖率 83.92%、Ruff 全绿、单 head `o8a1b2c3d4e5`。工作包 F 其余（F3/F6–F8）、K24–K26、K29/F 与 K12 边界仍如实登记于 `docs/contracts/business-authority-callsite-matrix.md`，未宣称全部闭合。

- 全系统业务契约收敛（第八轮：K01/F5 旧计划权威分类迁移）：新增 `personal_planning.migrate_plan_authority`，按规范 §4.2 对无 `evidence_version` 或旧 revision 边（2/3）的计划行分类——已有版本只读校验边与冻结引用、不一致隔离 `needs_review`；无版本行仅在唯一一致的冻结引用或唯一历史边组下写稳定版本与引用，保留全部旧边状态且不新建 active 边；多版本组、缺边、失效/混合边、仅 Advice/模型任务痕迹与未知 provenance 一律隔离，不默认 1 或取最大值；仅无引用、无边、无 advice、无模型采纳痕迹的计划显式 `manual_independent`；body-free `authority_migration` 标记保证幂等。`inputs_current` 对 `authority_status=needs_review` fail-closed；新增 `plan_authority_summary`，`migration.reconcile` 增加 `plan_authority` 报告，`run_upgrade` 串行执行计划分类并返回 `plan_authority`。生产写入显式：`save_draft` 新草稿声明 `manual_independent`/`evidence_version="1"`/`evidence_refs=[]`；`PlanRevisions` 忽略客户端回传的 authority 元数据；修复 `personal_model.adopt_plan` 与 `action_drafts.create_draft` 依赖边绑定草稿真实 `evidence_version`。新增 `test_round8_plan_authority_migration.py` 8 项回归。后端 875 通过/13 跳过、覆盖率 83.97%、Ruff 全绿、单 head `n7a1b2c3d4e5`（无新增迁移）。工作包 F 其余（F3/F6–F9 门禁）、K24–K26、K29/F 与 K12 边界仍如实登记于 `docs/contracts/business-authority-callsite-matrix.md`，未宣称全部闭合。

- 全系统业务契约收敛（第七轮：K12 隐私擦除派生副本）：来源擦除不再只停在 `FindingVersion.statement`。`findings.erase_finding_copies` 逐版本清除 `statement`/`limitation`/`scene_scope` 并返回受影响 Finding；`personal_profile.erase_source_claim_fragments` 对所有引用被擦来源的 Claim 片段关闭并擦除 `value`/`context_excerpt`（`manual_independent` 用户自述正文保留、引用来源的片段仍关闭）；`source_changes.propagate(erase)` 同步关闭受影响 Finding 投影出的 Claim 片段、撤销匹配的 AgentRun/旧任务并合并清理复盘/产物；新增 `intelligence.erasure.erase_job_snapshots` 清除 L3 Job 冻结快照中的 findings 正文、保留 refs/digest、将受影响在途 Job 标 `needs_reauthorize` 且未终态 Unit 置 `superseded` 清租约；`personal_reflection.withdraw_projections` 对 `record_evidence`/`outcome_evidence`/`chat_insights` 命中也整体软删清空快照与产物；`chat_archive._forget_messages` 通过 `invalidate_messages(..., erase=True)` 在消息遗忘/删除或导入批次撤回时擦除混合来源 Finding/Claim 与 Job 快照，身份纠正路径保持仅失效不擦正文；`withdraw_evidence(erase=True)` 对部分来源被擦的 ChatInsight 清 statement/limitation/scope 并关闭派生 Claim。新增 `test_round7_erasure_copies.py` 3 项回归。后端 867 通过/13 跳过、覆盖率 83.96%、Ruff 全绿、单 head `n7a1b2c3d4e5`。K12 核心副本已闭合，剩余边界（暂存草稿、Goal/Plan/Decision 字段级文本、职业档案/访谈派生、外部备份）与 K01/K24–K27/K29 如实登记于 `docs/contracts/business-authority-callsite-matrix.md`，未宣称全部闭合。

- 全系统业务契约收敛（第六轮：统一 evidence policy 入口、Agent 真实快照版本与请求键重放）：新增 `personal_evidence_policy.gate_model_evidence`，`analysis._verify_refs`、`verify_dispatch_live`、`synthesis.frozen_payload_view`、`publish_from_job` 以同一读取门禁（action/purpose/接收方指纹）判定模型外发来源（K21）；`personal_tools._manifest_refs` 写入真实快照版本（record/goal/decision/claim/career/ledger），`update_goal`、决策决定与回访、`write_dossier`、每次 `_bump_ledger` 失效旧版本依赖边并传播（K22）；`analysis.authorize`、`synthesis.prepare_job`、`action_drafts.create_draft` 的 request_key 重放必须匹配授权指纹/层级/用途/预算、主题与 manifest，不一致明确冲突（K28）。新增 `test_round6_evidence_agent.py` 4 项回归。后端 864 通过/13 跳过、覆盖率 83.94%、Ruff 全绿、单 head `n7a1b2c3d4e5`；前端 lint/18 单测/构建与登录态浏览器通过。K01/K12/K24–K27/K29 与 F 迁移仍为已知剩余缺口，未宣称闭合。

- 全系统业务契约收敛（工作包 D：统一模型外发、任务、预算与发布）：`operations.spec` 成为预览与派发共用的唯一 prompt/schema/版本定义，`outbound.render` 拆分 `evidence_digest`（可见遮盖证据）与 `outbound_digest`（messages+schema+operation+版本+接收方+遮盖策略+预算上界），`IntelligenceUnit` 冻结两者与真实预算上界、`Attempt.payload_hash` 记录真实外发摘要（迁移 `n7a1b2c3d4e5`，K15/K16）；`extraction.validate` 改在遮盖后视图定位引句、拒绝与遮盖区间重叠并按映射回原文码点核对，发布前来源要求 current（K17）；预算按输入上界+输出上界预留并在派发时按剩余额度收紧，不足即明确 `insufficient_budget` 不静默 clamp，`reserved_upper_bound` 保留原始上界、实际 usage 单独记录（K18）；`_close_unit` 统一预派发终态并聚合父状态、租约恢复后同步聚合，`_aggregate_job_state` 穷举组合且未知一律 `partial_failed`、空集合 `failed`，重试只重排可证明失败项、`unknown` 需重新授权（K19/K20）；旧分析 adapter 透传真实 mode、越界预算明确报错、insight 链接效果改读 `FindingEffect` 回执（K23）；前端 L3 授权改为页内面板展示接收方、预算上界、有效期与逐条遮盖证据，分析预览同样逐片段展示将发送文本（§7）。新增 `test_round5_d_contracts.py` 5 项回归。详见 `docs/contracts/business-authority-callsite-matrix.md`。后端 860 通过/13 跳过、覆盖率 83.94%、单 head `n7a1b2c3d4e5`；前端 lint/18 单测/构建通过。K01/K12/K21/K22/K24–K29 与 F 迁移仍为已知剩余缺口，未宣称闭合。

- 全系统业务契约收敛（第一批，A 因果链 + B/C 关键项）：知识片段双时间修订按 `versions[-1]` 登记本次证据并对保留片段克隆合法依赖（K03/K04）；隐私擦除按引用被擦来源的每个版本无条件清理正文、撤回按精确片段而非整条 Claim（K10/K11）；失效 remaining 与历史 citation 按 `(kind,id)` 精确处理（K09）；`PersonalClaimVersion`/`PersonalFindingVersion` 新增持久化 `provenance` 列（迁移 `m6a1b2c3d4e5`，nullable 兼容），`eligibility` 以对象自身 provenance 为准、派生族严格、仅 NULL 旧行走兼容（K06/K07）；确认不再接受 `needs_revalidation` Finding（K05）；`adopt_plan` 不再覆盖计划证据权威、清理 `saved_result` 前写 body-free 生成回执（K02/K14）；Advice 回执强制匹配本次采纳与任务指纹、缺证据拒绝、建议版本以服务端为准（K13）；correct/reclassify 对任意精确版本失效（K08）。详见 `docs/contracts/business-authority-callsite-matrix.md`。后端 855 通过/13 跳过、覆盖率 83.92%、单 head `m6a1b2c3d4e5`；前端与登录态浏览器通过。K01/K12/K21/K22/K24–K29 与前端授权面板（已在工作包 D 补齐）为当时已知剩余缺口，未宣称闭合。
- 第三轮评审剩余缺口整改（PR #20，合并提交 `a0fc2ce`，树 `111da5fe`）：按「权威入口唯一、消费者真正接入、状态转换一致」修复四个结构性问题与 Advice 缺口，不新增平行系统。A 认知权威与生命周期：`eligibility()` + `provenance_of()` 成为唯一资格入口，档案选择/证据资格两处消费者完成迁移（确认生产 claim 本无依赖边，legacy_unknown 无边按 allowed、显式 derived 才 fail-closed）；`SourceChange.erase` 调用新增 `findings.erase_finding_bodies()`，仅当 Finding 全部 support 均来自被擦除来源且无自身 Claim 时才清正文，correct/unlink 保留合法历史。B 统一模型执行：`analysis.reauthorize_job` 按 operation 分派，L3 委托 synthesis 专用路径并保留 manifest/payload_digest，API 支持 L3；抽 `build_authority()` 统一预览/授权/重授权，指纹绑定实际外发 digest。C 业务采纳与状态：新增 `planning.inputs_current()` 统一计划版本判定，失效依据编辑标 needs_review 且不建新 active 边，激活/恢复/视图同规则；Advice 增加 `generation_receipt` 绑定模型回执。新增 `test_round3_contracts.py` 4 项回归。后端 851 通过/13 跳过、覆盖率 83.96%，Ruff 全绿；前端 lint/18 单测/构建；Playwright 公开 11/11、登录态 13/13。真人与真实模型试用仍按外部条件登记。
- 第二轮评审剩余缺口整改（PR #19，合并提交 `eeaef4f`，树 `f678725`）：逐条核查源码后按三工作包修复上轮遗留的实现缺口。任务执行：Unit 唯一约束含 authorized_revision（迁移 `m5a1b2c3d4e5`，batch 兼容 SQLite）、普通重试不推进授权版本、重授权绑定真实 token、L3 指纹/证据 ID/payload digest 统一、Coverage 重试恢复、父任务聚合排除旧版本、预算行锁。证据认知：`assert_required` 全边有效、新增 `eligibility`、correct 递归失效、独立自述独立 Claim、修正区间相交 OR 与反义词误判、收紧 `_independent`。助手采纳：`_carry_input_set` 在新版本重登记依赖边并保留 provenance/advice。后端 846 通过/13 跳过、覆盖率 84.04%，前端与浏览器门禁通过。
- 合并前追加验证修复：访谈答案修正时精确失效旧版本派生 Finding（citation source_id 含冒号，原拆分会漏）；收紧 428 需授权错误码匹配避免误伤普通 409 冲突；新增对应回归与旧 schema 升级演练。
- 428 前端影响深挖：改为类型优先判定（`ReauthorizeRequired` 恒 428）+ 精确文案兜底，核查前端三个 428 端点均直接展示 detail、三处 409 分支与 428 无关；新增 `test_error_mapping.py` 固化分类。
- 整体架构与业务链路收敛（基于 `7af5ac1`）：按 A–E 五包统一来源变更契约 `SourceChange`、证据资格唯一入口、依赖 provenance/精确失效、外发 Manifest/Grant/DispatchGuard/BudgetLedger 与唯一 renderer、L3 转 operation handler（API 不再直连 Provider）、TopicMembership 唯一组织权威、类型化访谈关系、召回先评分后截断、Advice receipt 与采纳依赖继承、Scheduler 只对账平衡后退役旧任务、旧模块转兼容 facade。新增迁移 `m4a1b2c3d4e5`；后端 840 通过/13 跳过、覆盖率 84.09%，前端 18 单测/lint/构建通过，Playwright 公开 11/11、登录态 13/13 通过。真实模型/样本/PostgreSQL/并发压测/试用仍按外部条件登记；提交 `de61add`，远端运行 `48755240063` 聚合检查 `LifeLens required checks` = success。见[收敛实施矩阵](docs/evidence/convergence-implementation-matrix.md)、[统一契约](../开发文档/收敛实施统一契约.md)、[权威调用点清单](../开发文档/收敛权威调用点清单.md)。
- M4 收尾补强：新增 D10 端到端反例 `tests/test_d10_delete_writeback.py`，验证在途 worker 持旧 `deletion_epoch` 在注销后经 `save_document`/`check_write_scope` 写回被 `StaleInput` 阻断、证据正文清除且在途 run 删除；新增 100 万消息容量实测 `q08-capacity-1m.json`（94.646s、10,565.6 条/s、峰值 tracemalloc 21,166,362B、batch p95 694.245ms），A13/D10 按本地口径升级为 pass。修复 J4 浏览器用例对重复陈述去重结果的脆弱断言（idA/idB 正文相同，召回只保留其一），改为断言重复组至少命中一个且独立陈述 idC 必在，登录态 13 项稳定通过。全局快捷键仍因无 Rust 工具链与 CI `--locked` 保持 blocked；真实多进程并发、PostgreSQL 大库与真实用户试用继续按证据登记。普通推送 502 后经 Git Data API 精确同步同 SHA，远端运行 `48735884006`，聚合检查 `LifeLens required checks` = success。
- M4 产品完善与本地能力验证（分支 `stage/product-intelligence`，基于 M3 提交 `a80af43`）：新增本地媒体能力探测与内存 OCR 预览，微信截图入口按 OCR 依赖启用并强制人工校对身份/日期，无依赖时明确使用文件或主动复制；Tauri 托盘加入主动「快速采集」入口并打开 `/capture`，全局快捷键未启用且不监听剪贴板；新增统一评测清单与可重复 Q08 性能基准，100k 合成消息解析 7.663 秒、峰值 tracemalloc 20.96 MB，10k SQLite 分页 p50 1.375ms/p95 2.201ms；新增用户使用说明。后端 839 通过/13 跳过、覆盖率 84.54%，前端 18 单测、lint、构建通过，Playwright 公开 11 项与登录态 13 项通过。真实模型 L2/L3、真实来源样本、PostgreSQL、实机快捷键与 OCR 依赖仍按证据登记为 blocked/partial；远端运行 `48730638725`，聚合检查 `LifeLens required checks` = success。
- M3 认知→建议→行动→复盘（分支 `stage/product-intelligence`，基于 M2 提交 `d6299b4`）：助手改为服务端问题驱动候选召回，显示版本/来源/理由与反例标记，并用 ContextManifest 在派发、发布、采纳前复查授权；新增可编辑行动草稿入口，沿用既有规划容量/账本校验与显式激活，依赖失效的计划标 `needs_review` 且阻断新使用；独立采纳以新的 manual 来源与新目标版本实现，不复活旧边。新增复盘反馈精确来源、待核对 Finding 与变化摘要，分离账本事实、用户反馈和认知候选；`dependency.assert_registered` 对非空 manifest 缺边 fail-closed。后端 836 通过/13 跳过、覆盖率 84.53%，前端 18 单测、lint、构建通过，Playwright 公开 10 项与登录态 12 项全部通过。新增迁移 `m3a1b2c3d4e5`；真实模型建议质量与真实授权样本仍登记外部条件。
- M2 跨来源认知→访谈→变化（分支 `stage/product-intelligence`，基于 M1 最终提交 `5a7c4aa`）：统一分析新增 quick/incremental/full 模式、balanced 预算与 eligible/selected/omitted 回执，失败重试生成新 Attempt/fence；新增 Finding 权威的主题时间线、本地相似候选与主题 rename/merge/split（不改 Claim/证据）；新增 topic snapshot 多证据综合、独立证据判断、支持/反例/范围校验与 L3 专用评测门禁；新增 `/changes`、canonical 访谈候选与访谈答案 Finding 化，删除访谈联动撤回；`/insights`、`/interview` 接入 canonical API，J2/J3 浏览器旅程改走 Finding 权威。后端 830 通过/13 跳过、覆盖率 84.50%，前端 18 单测、lint、构建通过，Playwright 公开 10 项与登录态 10 项全部通过。真实模型 L3 质量与真实授权样本仍登记外部条件。
- M1 最终收尾（分支 `stage/product-intelligence`，基于 `7236f4e9`）：修复导入成功后跳 `/profile` 导致的候选不可见，改为进入 `/insights?finding=<id>` 定位本次 Finding，确认后跳 `/profile?claim=<id>` 查看正式 Claim；修正前端 canonical API 路径重复 `/personal` 前缀导致的 404。新增 `run_upgrade` 显式串行执行回填、对账与旧任务退役，对账不平衡时拒绝退役；补齐在途删除、Finding 写入故障注入与非空库备份恢复演练。后端 822 通过/13 跳过、覆盖率 84.76%，前端 18 单测、lint 与构建通过，Playwright 公开 10 项与登录态 10 项全部通过。
- M1 正式切换（分支 `stage/product-intelligence`，基于 `55c7c11e`）：恢复已发布迁移 `m1a1b2c3d4e5` 原文，新增独立 revision `m2b2c3d4e5f6`（三条升级路径实测）；旧 `/analysis/*` API、旧 worker 名称、AI 候选采纳、导入提案、主题综合全部委托统一 Finding，删除双写开关；Worker 领取只选可执行 Job，派发前独立事务重验 token/账号/能力/接收方/来源，`sent` 回执使过期租约保留 unknown 计费，resume 不延长授权、reauthorize 必须重预览；Coverage 真正参与增量排除；历史迁移补齐分页/稳定 ID 映射/历史版本/Claim 关联/隔离与对账；Inbox、复盘快照、洞察审核与投影、前端完整分析旅程接入新权威。后端 819 通过/13 跳过、覆盖率 84.70%，前端 18 单测与构建通过。真实浏览器/模型 L2/真实样本/PostgreSQL 仍登记外部条件。
- M1 复核 P0 修正与正式切换（分支 `stage/product-intelligence`，基于 `d25ca3aa`）：修复单 Unit 结算提前结束父任务（改为全 Unit 状态聚合）、假 CAS（改为带条件 UPDATE + RETURNING 并持久化 fence）、租约恢复、暂停/继续/取消/重授权；区分覆盖/授权/执行三种指纹，派发前重验接收方/预算/用途/权限/时效，L0 不外发；引文限制在授权区间、禁止解析失败降级外发；Finding 身份聚合全体证据、幂等前置、不可变版本与状态一致；Claim CAS 前置并复用统一双时间区间分割；记录主体独立字段、访谈版本维护、`finding:` 引用接入统一证据 Gate。新增 ChatInsight 幂等回填与旧任务退役；旧 chat 写入委托 Finding 权威，调度器停止旧 worker。后端 815 通过/13 跳过、覆盖率 85.54%，前端 18 单测与构建通过。真实浏览器/模型 L2/真实样本/PostgreSQL 仍登记外部条件。
- 产品级重构 M1 统一认知内核（分支 `stage/product-intelligence`）：新增 Finding 权威数据模型与迁移 `m1a1b2c3d4e5`（Finding/Version/Citation/Effect/Decision、Topic、通用 IntelligenceJob/Unit/Attempt/Coverage）；实现精确证据引用与 code point span 校验、L0 人工选句、统一确认事务（幂等回执、期望版本断言、逐条重验引文、双时间 Claim 片段修订、精确依赖登记）；实现通用预览/授权/分段/worker 流水线，L1 只存本人原句、L2 无合格报告 fail-closed、L3 不可用；新增 `/api/v1/personal/intelligence` canonical API、前端统一候选审核面板、隐私导出/删除覆盖新表、Scheduler 独立认知 tick。J1 确认事务取消 skip 改为真实旅程；后端全量 805 通过/13 跳过、覆盖率 85.63%，前端 18 单测与 Web 构建通过。旧生产写入口切换、非空数据回填、并发/浏览器矩阵按证据矩阵登记为未完成，不宣称 M1 完整质量验收通过。
- 产品级重构 Q02 评测器真实性（分支 `stage/product-intelligence`）：修复评测器把错误 message_id 候选当作合规弃权、导致模型靠伪造错 ID 逃避越权扣分拿满分的问题；错误 ID 计入 invalid_ids/unauthorised 并阻断通过，正确弃权仍得满分。补 2 项反例。
- 产品级重构 J5/J6 旅程（分支 `stage/product-intelligence`）：把认知→目标→账本、来源失效→派生撤回两条闭环做成真实 API 端到端旅程（导入→分析→确认→投影→删来源），J1–J6 中除 J1 确认事务（M1 内核）外全部真实通过。
- 产品级重构 J4 助手平衡上下文（分支 `stage/product-intelligence`）：助手在已选陈述范围内逐条过用途/隐私/依赖 Gate，按主题去重重复表述并合并精确来源，把被取代的旧陈述作为反例与支持分离，不调用模型、不冒充语义综合；新增生产 API、反例与浏览器 E2E。
- 产品级重构 J2/J3（分支 `stage/product-intelligence`）：J2 跨来源主题时间线按主题/时间聚合已确认自述，展示支持来源、相反陈述、适用范围与未知项，明确为证据边界内的本地聚合而非语义综合；J3 证据驱动访谈由冲突/时效/无来源/时间未知生成带精确引用的追问候选，回答经确认形成新版本而非改写旧结论。两者均接入生产 API、前端页面与浏览器 E2E。
- 产品级重构 M0/M1-a（分支 `stage/product-intelligence`）：冻结单一认知内核 ADR/权威清单/迁移矩阵与 J1–J6 测试骨架；AI 聊天导入新增 Codex rollout、Claude Code、WorkBuddy 三种 .jsonl 适配器（含角色过滤与凭据脱敏）；修复身份绑定修订递增与 A→B→A 唯一冲突（K04）。剩余 M1–M4 按规范逐里程碑推进，外部条件按证据登记。
- S8 复核收尾 C1–C5：删除旧暂存唯一约束并兼容旧库键回填与重复导入；导入范围补回群聊/类型筛选、全分页会话、改范围即失效预览并清理暂存正文；助手/规划/复盘统一走版本化依赖 gate；身份纠错、授权与增量覆盖绑定同一身份版本；模型端点指纹归一、L2/L3 运行门禁、评测真实指标与快速采集来源说明。
- S8 统一收敛：正式导入统一到持久化任务并加入发布屏障、跨会话来源键与身份纠错；分析任务拆分执行/审核/预算状态并加入不可变 attempt 与完整覆盖键；证据引用、派生依赖、认知确认和失效使用同一 gate；综合保留精确引句与反例；Inbox 精确分页；v2 独立留出评测集与按模型绑定的能力等级。真实微信/OCR/Tauri/代表性模型仍按证据登记，不冒充完成。
- S8 R1：粘贴文本生成会话内本地发送者候选，用户确认后才可分析；日期选填后默认排除未知消息；预览配额按账号隔离；新增持久化导入任务与暂存、回复目标和格式元数据；导入页区分本地/远程工作区并提供虚构样例。
- S8 R2：新增多会话分析父任务，一次授权共享预算并支持暂停/继续/取消；新增覆盖台账区分已处理、无候选、失败与未知，增量模式跳过已覆盖消息；记录任务与认知的多对多关系。
- S8 R3：修复复盘按自然日关联旧认知的遗漏；部分证据失效后进入待重核而非直接沿用旧结论；新增至少两条独立原文才生成的多证据观察；账号清除覆盖所有新增表。
- S8 R4：新增认知总览、统一证据引用解析、待审核聚合和 Web 快速采集；截图 OCR 无本地依赖时明确不可用，不上传或保存图片。
- S8 R5：建立 200 条合成片段评测集与模型能力等级门禁；仅有模型连接不开放语义分析能力，真实模型质量仍按证据登记。

- S7 聊天归档候选接入 ChatLab、LifeLens JSONL、CSV、文本、受限 ZIP 和手动粘贴。归档使用账号、身份、自然日和会话范围预览，支持重叠来源撤回。
- S7 收尾补齐来源可行性证据、开放主题的确定性意向冲突回看和分类措辞核查；模型分类缺少原文标记时只作待核对观察。周期复盘关联本周期内已确认且可导出的认知陈述，不复制聊天正文。本机小模型探测未通过质量门禁；代表性模型评测与真人试用仍按证据登记为 blocked。
- 增加令牌预算驱动的聊天分析任务和认知审核。原文引用核对后可按用途写入个人档案。微信直连和长期语义质量仍待验收。[聊天归档契约](docs/contracts/chat-archive-s7.md)

- 第四轮收尾 T46–T48：说明书事实由本地程序从授权快照生成，洞察必须有来源；决策分析补齐账户周历契约与完整 UI；选材缓存只存引用、按账号隔离并在退出时清理；普通记录、单决策和阶段草稿统一接入来源删除生命周期；记录事实纠正与产物版本来源回查接通前端。
- 第四轮收尾 T47：导入进度统一 `import`/`import-item` 身份并区分采用、分析、待确认、失败和未分析；个人主页读取真实业务数据；快速开始、案例与侧栏默认入口迁移到个人成长路径；阶段路线保存采纳选项与周草稿关联，复盘建议可转行动草稿。
- 第四轮 T43：新增有依据的 AI 个人说明书、4–12 周阶段路线与本周草稿、单条决策路径分析；模型结果只保存为可编辑产物，事实写入和计划激活仍走原领域服务。
- 第四轮 T42：新增 `/home` 个人主页和只读聚合；导入批次支持会话、日期、关键词筛选与已处理进度；候选审核与访谈结果衔接更清晰。
- 第四轮 T41：统一陈述实体版本与片段版本，用途补丁采用字段存在性语义；普通记录事实纠正标记待复核；恢复预览绑定目标指纹并分离删除资料与凭证确认。
- 第四轮 T44：选材可在本会话复用但每次发送仍重新预览；产物中心区分阅读/编辑、来源回查、已保存版下载和版本提示。
- 第三轮收尾：Agent 结算前复核授权，按片段版本预览历史陈述。撤权后旧复盘与上下文包会重新校验依赖；旧备份不能覆盖披露限制，恢复会取消仍在途的选材运行。
- 档案中的已确认陈述可带入 Agent 选材。复盘区分普通周排期、有日志的行动和未知投入。
- 第三轮整改 T34：历史复盘按周期结束日与知识截止选取陈述，未来生效事实不再混入；复盘报告区分计划版本、正式排定行动、真实完成与未知投入并标明口径。
- 第三轮整改 T33：目标过期或本周内截止的行动必须在统一规划校验中重新确认或给出明确完成日；待复核目标在手工、AI、职业与恢复路径统一拦截，不清除既有实际投入。
- 第三轮整改 T32：来源修正复核全部当前有效片段；删除接受所见片段版本避免永久冲突；统一账户业务时钟与历史查询语义；历史资料按有效区间检索并标注日期依据；陈述用途可就地更新；产物再次外发递归校验所有当前依赖。
- 第三轮整改 T31：选材提交必须携带匹配的预览指纹，拒绝无指纹选材与孤立指纹；在途撤权终止模型流；前端预览与会话、账号、选材内容和时效绑定，并说明选材切换的上下文范围。
- 个人来源全文检索覆盖完整记录历史。共用选材支持按类型和日期过滤、跨页保留和逐项移除，选择变更后需重新预览。
- 普通 Agent 支持单轮资料授权，提交前核对来源版本和模型。原访谈答案修正后，相关目标和经历可保留，重新核对前暂停用于助手和报告。

- 每周计划和复盘排程可按个人时区及周起始运行。周历变更保留已开始或已安排的窗口，历史目标按周期截止时已知版本回查。
- 范围授权包含所选来源、用途、版本和周账本。来源撤回清理相关模型回执、复盘和派生正文，保留已记账的实际时间。
- 排程模型任务限制单次发送并记录失联状态。大批量导入支持跨页选择、收起后继续和查询已发送任务的结果。

Windows 预览使用 `0.1.0-rc.2`。下面的源码变更由候选检查逐次验证。安装包的构建提交和对应的测试范围见各次 GitHub Actions 运行。

- 已配置的决策模型支持发送预览、五分钟单次授权和撤回。删除决策同时清理模型授权与相关本地产物，桌面恢复不会重新启用旧授权。
- 计划支持补记已激活计划的历史投入、更正和撤回。账本和新复盘使用当前有效日志。
- 计划页集中显示周容量、已知实际、预留和可用余量。时间线包含决策和每周行动，个人记录可打开原条目。
- 导入预览随输入更新，导入结果显示新增消息和候选数量。上下文包逐类选择后预览。复盘历史版本保留，更新从最新版本继续。

- 第二轮整改 T24：个人说明书读取当前有效陈述并给出生效时间与类型，人生规划和决策备忘按目标、里程碑、资源风险与判断标准组织；复盘报告明确状态口径，首页改为六步个人成长路径。
- 第二轮整改 T23：访谈答案修正改为来源待复核，不再静默删除已确认成果；导入提取、访谈提取/追问与复盘分析结果可在授权期内恢复；删除原始记录不再按正文字符串盲删周目标与行动。
- 第二轮整改 T22：行动加入预期成果、依赖和期限；目标截止与依赖顺序成为硬校验；手工改稿保留已有投入行动；复盘区分激活与草稿计划并使用全域账本判断重排需求。
- 第二轮整改 T21：个人助手与规划可读取已确认陈述、决策和职业条目；个人资料支持本地检索与分页，模型预览仍由用户逐项授权。个人读工具仅在运行级显式选材后出现。
- 修复不相交有限期陈述错误关闭未来陈述、已过期且起始未知的陈述进入当前上下文的问题，个人说明书与受控上下文改用同一时序解析。
- 新增私有个人记录，支持写入、修订、历史回查、选定内容的 Markdown 和 JSON 导出及删除。
- 新增本周容量、目标和行动，记录实际投入，按新容量重排后可回查历史计划和复盘来源，并保存下周调整草稿。
- 安装使用独立本机身份和数据目录。删除个人记录时同步撤回周计划中的来源引用。
- Web 与桌面共用个人工作区入口。Web 由账号授权访问个人记录、导入、档案、每周计划、目标与计划、复盘与访谈；桌面个人请求固定回环地址和本机会话。
- 新增本地资料导入与个人档案：合成 ChatGPT 导出、通用 JSON 和 Markdown 可在本地预览，保留用户角色与会话分支；候选陈述需确认后进入档案，支持按生效时间与已知时间分别查询、个人说明书和受控上下文。撤回导入批次会同步清理派生陈述。
- 新增目标、用户决策、计划版本与同一周共享资源账本；稳定行动 ID 避免跨目标重复计时，激活、暂停、恢复和实际投入在同一事务中重验资源版本。
- 新增周/月/年复盘、产物版本与导出、受控上下文包，以及基于合成样例的选择性迁移预览、ID 映射、幂等提交与失败清单。
- 修复周账本摘要漏算已激活计划、年复盘只取前 12 个周窗口、上下文缺少预算与游标、周期复盘无法调度、备份恢复缺少删除代际保护。
- 新增可恢复访谈：问题可跳过，会话可暂停、恢复和完成，答案不自动晋升为个人事实，并纳入隐私导出与账号清理。
- 新增模型决策候选与显式确认路径，候选不自动落库；职业学习步骤可由原职业工作台与 Agent 经同一周账本激活，Agent 写操作保留审批门禁。
- S5 发布候选整理：补充安装与升级、隐私数据流、支持矩阵、91 项场景矩阵、版本记录和第三方说明。`c6bdc7a` 的 Windows 安装包已完成新装、重装、卸载与 `rc.1` 原地升级；正式自托管 Web、真实模型与发布门禁仍未完成。

## CareerLens 继承历史

### 继承快照当时的未发布改动

- 岗位收藏支持搜索分页、编辑和移除，并保留独立的分析历史。个人档案支持逐字段合并资料。文档草稿可选择获取模型措辞建议，用户核对后再采用。
- Windows 客户端的 Agent 外链由系统浏览器打开。安装回归覆盖编辑并重开 DOCX、重装后读取已保存简历。
- 工作台支持结构化个人档案、简介、自我介绍及可编辑 DOCX 简历。产物可预览、编辑与保存具体版本。可选取已确认经历，起草并保存带证据的 STAR 面试故事。
- 已保存 JD 可选择对比，显示当前技能组覆盖、资格、待核实项、确认缺口和预计学习投入。
- 岗位分析区分资格、技能分、待核实条件和证据冲突。资料有变化时提示更新画像。学习进度保留实际工时、成果证据和备注。
- GitHub 项目可先预览，再确认选中资料。导入分别返回项目数、证据数与失败诊断。

### 职业工作台与 Agent 稳定性

- 关闭 CLI 后再记录进程槽终态。账号注销、SQLite 并发和数据库记录失败分别验证进程回收。
- 会话先加载最近消息，可向前翻页并接收增量消息。Agent 支持文档导入、安全排版及已保存结果入口。
- 个人工作台从空白资料开始。岗位历史恢复原始输入。更改岗位、时间或自陈后，需要重新分析才可生成新报告。
- 明确区分待核实、部分支持与本人确认的缺口。分析保留岗位原文和招聘资格，学习路线考虑先修能力和可复用实践。
- Agent 可在审批后保存岗位分析与对应学习计划、记录学习进度或保存待审核画像建议。模型预算为最终回复保留空间并汇总网关测得的用量。

### Agent 协作与职业工作台

- 注销账号时同步删除 Agent 会话、审批、笔记、专家任务、邮件、角色和计划。删除 Evidence 时保留历史游标，清除旧代际正文并取消相关运行。升级时补清已有删除标记对应的记录。
- 职业工具使用当前 Run 配置的模型。JD 提取、报告及画像建议纳入模型额度，正式报告保存审批预览中的草稿。
- 失败的写入和委派消耗调用额度。嵌套专家共享根任务树的工具额度，并累计各次执行耗时。长结果按 UTF-8 序列化体积分页，资源列表支持搜索和续页。
- 可识别的每周学习时长和截止约束按最新用户输入更新。会话记忆记录用户确认与助手建议的来源。
- AppContainer 的模型转发与 CLI 事件读取并行，增量在模型生成期间保存。运行结束或取消时回收读取与转发任务。
- 研究专家可在父预算与工具权限下再委派一层。团队任务树展示委派来源，取消向下传播。队列名额不足时，工具返回允许的专家人数。
- 会话记忆保存用户历史约束与决策摘录。职业工具返回核验过的证据 ID，较大结果按章节分页读取。正式报告需核对草稿并审批后保存。
- 调度器独立报告进程心跳与准入进度。待核对文件写入可在工作台对照版本和实际内容后确认或放弃。

### Windows desktop preview

- 安装版 Agent 使用 AppContainer 和宿主管道。桌面身份迁移为当前用户 DPAPI 文件，旧 SQLite 升级出错时从校验过的快照恢复。
- 调度器延后超过限额的计划，暂停授权失效的计划。审批请求须携带对应 ID。结算前重新校验原令牌、租约、会话代际和资料删除代际。
- 同一 Run 支持多批专家委派及与审批交替恢复。角色会话使用冻结的模型、预算和结构化输出配置，长任务将较早工具结果压缩为持久检查点。职业工具覆盖证据、Wiki、岗位、学习路线和报告草稿。

- 安装构建随附 Python、API、Worker、scheduler、SQLite 迁移及静态工作台。安装包以独立的 desktop 预览标签发布，带 SHA256 和 Python 依赖清单。安装档改用 pypdf 解析文本 PDF。
- 安装后默认建立本机身份和实例密钥。在设置页可连接使用 HTTPS 和账号令牌的 CareerLens 服务，也可在本机配置 Demo、兼容 API 或 Ollama。Windows 使用 DPAPI 保存本机模型密钥。
- Agent 工作台按会话、对话与任务进度组织。可重开原任务、查看操作全文和证据原文，以及从进度自动打开专家任务。发送结果不确定时用同一请求键重试。
- 生产 Agent 增加有界上下文、安全断点、主动取消和按 Run 累计的模型、输入及工具预算。专家独立会话使用父预算分配并通过团队邮箱汇报。
- 文件 broker 逐用户和工作区授权，覆盖前核对来源版本。写入意图先持久化，恢复时核验磁盘结果。实例级进程统计使用独立运维权限。

### Desktop and Agent usability

- 生产 Python CLI 按模型网关的 SSE 事件实时输出，并把工具调用和结果转换成兼容 API 所需格式。审批保存整轮剩余工具、已完成调用和累计用量。达到轮数上限、模型截断或流未结束时记录失败原因。
- 排队输入随 Run 持久化，在调度领取后才追加进会话。运行和待审批的轮次都独占同一会话，模型读取截至本轮输入的最新历史。预热 CLI 未就绪时回收进程。
- Windows 源码启动从同一个回环地址 `127.0.0.1:8123` 提供页面和 API。桌面宿主通过 daemon 迁移 SQLite 并监督 API、Worker 和 scheduler。
- 持久 Agent 根据 scheduler 心跳接收新任务。不可用时返回 503，已有请求仍可按原 key 重放。实时面板从持久 Run 取状态，SSE 中断后从上次序号续订。待审批通知打开对应 Run。
- Agent CLI 的管道输出显式使用 UTF-8 JSONL，Windows 的本地编码设置不会再使中文 Run 因解码失败重试。
- 外部 MCP 连接器注册后立即持久化。普通会话可调用同工作区显式启用的只读工具，调用重查准入和配置指纹。握手、调用共享一次超时预算。
- 修复公开文档里的岗位对比 HTTP 方法、面试故事写入方法、Qdrant 降级口径和 API 文档的站内启动锚点。

### Documentation and delivery

- GitHub 首页、技术文档和界面展示增加 Windows 源码启动、持久 Agent 和外部 MCP，补齐 Web 与桌面进程图及 Run 时序。
- Desktop Host 在相关源码改动的 PR 和主分支运行，保留开发构建与校验值。新增标准源码 Release 时显式设置 Latest。

### Security and reliability

- 工具网关自行计算参数摘要，并核对审批绑定的工具和会话。Capability 同时核对有效租约、当前代际、fencing token、调用者权限和删除代际，数据库写入期间持有用户 scope 与 Run 锁。文件读取按字节上限读入。

- MCP 工具可在 AppContainer 内真实执行：connector 的启动命令与工作目录纳入配置指纹，stdio JSON-RPC 客户端完成握手、单次调用与进程收尾；失败返回可判定错误码，非文本结果不进入模型上下文。fixture server 已在容器内跑通，证据见 `docs/evidence/mcp-sandbox-e2e.json`。见 ADR 0033。
- 分离租户、MCP 与实例运维权限。生产默认关闭注册和指标抓取，数据服务解除宿主机端口映射。新增令牌有效期、受众绑定、轮换窗口与可信运维签发。
- 跨存储清理任务在关系库事务中持久化。账号删除撤销访问，回执显示实际清理进度；删除证据后受影响的报告与会话内容被清理。
- 调整 Run 租约恢复、取消响应和并发约束。工作台以服务器会话身份隔离数据，支持有界 SSE 续看和提交结果未知时的幂等重试。
- Qdrant 候选先由 SQL 核对租户与现存记录，再重排。新索引校验模型指纹，换代提供维护窗口重建与 ID 对账。本地检索改用词法 RRF，报告真实重排诊断。
- 区分 Demo、模型失败和显式降级。岗位提取可保留逐字引文、资格与备选组，画像模型候选保留有效引文位置。
- 账号删除回执在没有外部向量集合时正确显示已完成，不再停在 unknown；被隐私清除标记的 Wiki 页不再进入检索结果。
- 首次对话允许调用方自带 thread_id：新线程在首轮创建，不再是 404；只有属于其他用户的线程才拒绝。
- Quality Gate 增加生产 Compose 合并配置校验：数据服务不映射宿主机端口、入口回环绑定、鉴权开启、注册与指标默认关闭。

画像与推荐增强（已进入主分支，待正式 Release）：

### Added

- V4 M5 模型网关：`stream_provider()` 接入 OpenAI-compatible / DeepSeek 流式 SSE，逐字 delta、完整工具调用装配、白名单、429/5xx/超时有限重试、usage 与成本计量；demo/scripted 事件形状保持兼容。见 `docs/adr/0012-m5-model-gateway-provider.md`。真实供应商账号端到端仍未验证。
- V4 M5 写工具与审批闭环：新增 `agent_tool_ledger` / `agent_artifacts` 与 `save_career_note`；写工具必须经批准且 digest 匹配，同 invocation 只写一次；`pending_turn/pending_tool` 持久化到 Run payload，CLI/daemon 重启后只恢复原 invocation。见 `docs/adr/0013-m5-tool-ledger-and-approval.md`。这不是完整 OS 沙箱。
- V4 M5 工作区文件 broker：`AGENT_WORKSPACE_ROOT` 配合 `AGENT_WORKSPACE_GRANTS` 启用。写文件要求审批、内容版本和幂等账本，采用原子替换。策略与实际进程隔离见 ADR 0017 和 ADR 0029。
- V4 M6 Agent 工作台：`/agent` 最小界面可创建/选择会话、提交一轮、查看持久消息与待审批、批准/拒绝并展示 runtime/status/capabilities；轮询刷新，不另建前端事实源。见 `docs/adr/0019-agent-workbench-ui.md`。构建字体改为本地 CSS 栈，移除 `next/font/google` 网络依赖，离线/受限网络构建可复现。
- V4 M6 多任务树：团队父任务与最多三个独立子任务、角色工具范围、结果投影与引用核验、团队邮箱 `(team_id, message_key)` 去重、父取消级联；新增 `agent_tasks` / `agent_team_messages` / `agent_task_budget_use`。见 `docs/adr/0015-m6-multi-agent-task-tree.md`。
- V4 M8 持久计划：`agent_schedules` / `agent_schedule_occurrences`，`(schedule_id,due_at)` 幂等、`skip/run_once` 错过策略、禁用/撤销令牌拒绝触发，并接入调度器 tick 内部触发。见 `docs/adr/0016-m8-durable-schedules.md`。
- V4 M8 持久角色：`agent_roles` 保存角色版本与配置快照，长会话绑定；工具只能收窄不能提权（网关对工具报价与调用双向取交集），撤销令牌自动暂停角色。见 `docs/adr/0020-m8-role-lifecycle.md`。
- V4 M8 角色与计划联动：计划可绑定角色，触发时在角色持久会话中运行、使用角色 prompt，并把角色版本快照写入 `run.payload.role`，occurrence 记录 `role_version`；角色失效时拒绝触发。见 `docs/adr/0023-m8-role-schedule-linkage.md`。
- V4 M8 应用内通知与搜索：通知从待审批、失败 Run、失败任务与跳过计划派生，不建第二事实源也不外发；已读回执幂等；搜索只读、按用户隔离、每类有界。见 `docs/adr/0021-m8-inbox-and-search.md`。
- V4 M8 MCP 受控接入：connector 注册表默认禁用，启用是独立显式动作；`admit()` 校验命名空间、工具白名单、所需 scope 与配置 SHA256 指纹，撤销即永久禁用。网关把带命名空间的工具交给准入而不是内置工具表，且即便准入也在当时返回 `execution_unavailable`（fail closed）；执行器后由 ADR 0033 补齐。见 `docs/adr/0022-m8-mcp-connector-admission.md`。
- V4 M8 唤醒对账：scheduler 启动时以上一次心跳为 `last_seen` 对 `[last_seen, now]` 窗口对账，错过的 due 交给普通 trigger 复用 `skip/run_once` 与幂等；每次对账写 `agent_wake_reports` 作为可解释诊断证据。对账失败只记日志，不阻止调度器启动。见 `docs/adr/0024-m8-wake-reconciliation.md`。真实 OS 唤醒定时器与开机自启未做。
- V4 M2 开机自启与唤醒：默认关闭，`/settings` 可切换当前用户启动项（`HKCU\...\Run`，`--autostart` 启动时只驻留托盘）；唤醒只提供 `WakeToRun` 任务定义与显式注册入口，本机未注册。见 `docs/adr/0025-desktop-autostart-and-wake.md`。
- V4 M5 模型一致性服务器：本地 OpenAI 兼容服务器用真实 HTTP/SSE 覆盖增量、usage 缺失、工具分片、429 重试、5xx 与读超时，替代只靠 MockTransport 的验证；厂商端到端仍未验证。见 `docs/adr/0026-model-provider-conformance.md`。
- V4 M2 本地运维：`logs.configure()` 按进程滚动日志（幂等、可回退 stdout）；`python -m app.runtime.backup` 用 `VACUUM INTO` 生成一致 SQLite 快照并 `verify` 完整性/迁移版本，PostgreSQL 明确拒绝。见 `docs/adr/0027-local-logs-and-backup.md`。
- V4 M6 Agent 工作台完整化：提交后订阅 `/runs/{id}/stream` 显示实时事件与终态，新增计划、通知（可全部已读）与只读检索面板；轮询保留为断线兜底。见 `docs/adr/0028-agent-workbench-live-events.md`。
- V4 M9 执行隔离：`AppContainer` 沙箱模块与 T14/T16 攻击矩阵。裸容器下读宿主秘密、写外部路径、外网、注册表、UNC 全部被 OS 拒绝，工作区写入与 loopback（需管理员豁免）放行；证据存 `docs/evidence/appcontainer-attack-matrix.json`。与 scheduler 的管道接线未做。见 `docs/adr/0029-appcontainer-sandbox.md`。
- V4 M8 通知投递：Windows toast（WinRT，AUMID `com.careerlens.desktop`），XML 在 Rust 侧转义、文本限长、按 `fact_key` 去重，失败不影响应用内列表。见 `docs/adr/0030-desktop-notification-delivery.md`。
- V4 M6 工作台补全：任务树（父子任务与预算/错误）、窄窗口断点、Ctrl/Cmd+Enter 提交、SSE 事件面板。
- V4 M9 沙箱执行接线：`sandbox.popen()` 用 `CreatePipe` + `STARTUPINFOEX` 起容器内 CLI，线程泵喂 `StreamReader`（Proactor 不接受同步管道，`HANDLE_LIST` 被拒）；`AGENT_SANDBOX=appcontainer` + `AGENT_SANDBOX_RUNTIME` 启用，缺失即报错不回退。**已验收**：暂存运行时（解释器本体 + site-packages，非 venv）在容器内 import 成功、真实 CLI 发出 `runtime.ready`、完整一轮 Run `succeeded` 并落库消息（`docs/evidence/sandbox-run-e2e.json`）。见 `docs/adr/0031-sandboxed-cli-execution.md`。
- 任务重跑：`POST /api/v1/agent/tasks/{id}/retry` 以原角色/输入新建团队，旧记录不变；`TaskRead` 增加 `input`。见 `docs/adr/0032-task-retry-semantics.md`。
- 工作台：通知中心（只看未读、免打扰、单条已读、点击加载对应 Run）、任务树取消/重跑按钮。
- Daemon 控制面：单帧超过 64 KiB 返回 `frame_too_large` 并断开该连接，不再静默丢弃；契约同步错误码。
- Tauri 2 桌面宿主骨架：`desktop/` 提供 daemon 自动启动、命名管道 v1 控制、托盘、关窗后台与 NSIS 打包；`frontend/next.desktop.config.ts` 独立静态导出，主 `next.config.ts` 不变。见 `docs/adr/0014-tauri-host-and-daemon-control.md`。签名、自动更新与真实安装验收未做。
- Worker/Scheduler 心跳：`runtime_heartbeats` 由 worker 与 scheduler 每 5 秒写入，`runtime/status` 返回 `ok/stale/not_started`，不再把进程存在当成健康；`/health/ready` 的数据库/检索语义保持不变。见 `docs/adr/0018-runtime-heartbeat-health.md`。
- T27 依赖门禁：`scripts/verify_agent_runtime_dependencies.py` 在 CI 检查 Pi / OpenAI Agents SDK 依赖与 vendored 目录；Quality Gate 的 `agent-runtime-windows` 增加 M6/M8 测试；Dependabot 增加 `desktop/src-tauri` 的 Cargo 月度更新，Tauri major 不自动合并。
- 公开 Agent API：`GET /agent/artifacts`、`GET /agent/artifacts/{id}`、团队任务/邮箱、计划任务、持久角色、通知/搜索、MCP connector 与唤醒对账端点；OpenAPI 快照更新为 112 路径、127 操作、111 schema。

- V4 M3 持久 Agent 运行契约：`agent_sessions`/`agent_session_messages`/`agent_runtime_slots`/`agent_approvals` 与 `agent_runs.executor_kind, session_id`；ACK、settled、committed 三阶段分离，事件 seq 与 fencing token 同事务；每会话一个 CLI 进程，capability 限定到 user/session/run/attempt/generation；只读工具 `search_evidence`、`get_profile` 与流式模型网关。新增 39 项测试（含真实 CLI 子进程 + 桩网关），后端 344 passed，覆盖率 79.52%。见 `docs/adr/0010-m3-agent-runtime-contract.md`。
- V4 M4 Runtime Manager：预热池状态机（reserve 原子、绑定壳不回池、总进程上限）、两路并发准入、租约/fencing、旧代拒绝、崩溃退避补充与 `runtime/status`、`runtime/capabilities` 诊断；两个并发会话、6 个排队任务、崩溃重试、长任务超时均有测试。调度器入口要求 `AGENT_RUNTIME_ENABLED=true`，默认不启动。见 `docs/adr/0011-m4-runtime-manager.md`。
- V4 M2 第一步：daemon 从原型迁入 `backend/app/runtime/daemon/`（`contract` / `supervisor` / `control_ipc` / `lifecycle`），入口 `python -m app.runtime.daemon --api-exe <path>`；契约文件缺失时回退内置副本，新增 45 项 daemon 测试（41 项跨平台 + 4 项 Windows 专属）覆盖退避、熔断、握手、错误码与管道往返，后端覆盖率 78.65%；Quality Gate 增加 `daemon-windows` job。见 `docs/adr/0009-daemon-implementation-step-one.md`。
- V4 Daemon 协议：新增 `contracts/daemon-control-v1.json`，冻结本机管道控制面的握手、5 条命令与 6 个错误码，并在 daemon 原型上按契约实现；14 项端到端检查通过。见 `docs/adr/0008-daemon-control-protocol-v1.md`。
- V4 M1 原型：用户级 daemon 原型验证单实例锁、`KILL_ON_JOB_CLOSE` 进程组回收、API/Worker 监督与退避重启、按 SID 限定 DACL 的命名管道控制面；10 项端到端检查通过（含强杀 daemon 后无孤儿）。原型在仓库外，结论与未做项见 `docs/adr/0007-m1-daemon-supervision-prototype.md`。
- V4 打包事实：PyInstaller 冻结后 `sys.executable -m app.runtime.parse_input` 会退化成“重跑主程序”，PDF/DOCX 上传必然报 `Unable to parse this file`；需在入口分发解析子进程，并补 `--collect-all pymupdf`、`--collect-data docx`、`--add-data pyproject.toml`。补齐后 PDF/DOCX 解析与 `app.version=0.4.0` 在打包产物中验证通过，详见 ADR 0005。
- V4 M0 原型证据更新：打包产物上跑通完整业务链路（注册→证据→画像→chat→Run SSE，16 条事件，Run `succeeded`）与业务级审批两条路径；AppContainer 受限进程可启动，并观察到「宿主可写路径在容器内被拒、系统文件仍可读」的差异。单 exe 只跑 API 会让 Run 永远 `queued`，桌面启动器必须同时拉起 API 与 worker。见 `docs/adr/0005-m0-static-export-packaging-and-job-object.md`。
- V4 Runtime 契约：新增 `contracts/runtime-jsonl-v1.methods.json`，冻结 v1 五个方法与 11 个错误码（含可重试位、校验顺序、重复 id 上限），并在 `agent-runtime` 实现与测试，含旧代 `runtime_generation` 拒绝与事件种类/payload 必填校验；本机 23 项测试通过。见 `docs/adr/0006-runtime-jsonl-v1-method-registry.md`。
- V4 M0 原型：新增 `agent-runtime/` 自研 Agent Core 与 Runtime JSONL v1 双向 RPC 原型，用 ScriptedModel 验证模型→工具→回灌、审批屏障、取消和安全断点恢复；14 项本机测试通过，不接入真实模型、业务库或 OS 沙箱。结论见 `docs/adr/0004-m0-scripted-runner-prototype.md`，Quality Gate 增加对应 job。
- V4 M0 原型证据：Next.js 静态导出成功生成 7 个静态路由且资源引用齐全；最小 Tauri 2 宿主编译启动成功，WebView origin 为 `http://tauri.localhost`、16 个静态资源 200，跨源 API 需显式把该 origin 加入 CORS；PyInstaller onefile 后端入口能启动 uvicorn、返回 `/health/live` 200 并完成文本/文件基础解析；Windows Job Object 原型观察到进程数限制与关闭 job 终止子进程，AppContainer profile 可创建并删除。边界与未验证项见 `docs/adr/0005-m0-static-export-packaging-and-job-object.md`。
- 补充轮：三份带许可说明的本地量表（四维工作偏好 32 题、RIASEC 48 题、大五 20 题），题库为项目自写或仅参照公有领域构念，JSON 内记录未采用的 MBTI®/OEJTS/O*NET 等来源；确定性计分（80% 作答门槛、双极接近中点提示、RIASEC 代码一致性与分化度、大五反向题与分档），结果页给出方法说明与免责声明。
- 补充轮：`GET /assessments/instruments`、`GET /assessments/instruments/{id}`、`POST /assessments/instruments/{id}/submit`；画像概览新增 `assessments` 回显最近一次自陈结果，仍不进入事实画像与匹配分。
- 补充轮：GitHub 自备只读令牌导入（`POST /connectors/github/import`）：读仓库元数据与 README，令牌只在本次请求使用、不落库；注册表新增「自备只读令牌」等级并附最小权限创建教程。
- 补充轮：本地 HTML 另存为与用户导出 ZIP 解析（标准库实现，跳过 script/style、拒绝 ZIP 路径穿越）；连接器注册表按「用户导出 / 当前页采集 / 自备令牌 / 需授权」真实标注能力，OAuth 明确标为未实现；粘贴公开链接生成待确认证据卡，只保存用户所填文字、不访问链接。
- 补充轮：五种画像模式与模块开关（只改展示与软排序，不改事实/匹配分）、能力证据卡、证据锚定的面试故事库；浏览器当前页采集扩展到掘金/CSDN/知乎/小红书/GitHub，`authored/merged` 按用户自报处理、互动仍为兴趣线索；Run 事件渲染为带序号/耗时/代次/失败状态的步骤时间线。

- 前端工程补齐：`app/error.tsx`、`app/loading.tsx`、`app/not-found.tsx` 与站点图标；接口不可用时不再是白屏，404 有明确出口。
- 首页产品截图改为新版工作台真实渲染，不再是旧配色截图。
- `GET /metrics`：Prometheus 文本格式的请求计数、延迟直方图与并发数，标签用路由模板而不是原始 URL（避免每个用户 ID 生成一条序列）；`METRICS_ENABLED=false` 可关闭。
- Playwright 端到端测试：导入证据 → 画像 → 岗位匹配（走真实确认与 worker）→ 职业报告 → 下载入口，外加首页跳转与 404 页。
- 界面展示补齐 13 张真实局部截图（导入结果、证据回查、能力证据卡、画像模式、分数卡、学习看板、课程目录、职业方向、报告证据目录、Copilot 引用、测评、质量观测、数据控制）；截图脚本现在可复现全部 23 张文档图片。
- 依赖安全：`Dependency Audit` 工作流（pip-audit + pnpm audit），与质量门禁分开，新披露的 CVE 不会阻塞无关 PR；Dependabot 改为 pip/npm/actions 三生态并分组补丁升级。
- 后端测试覆盖率门槛：`pytest --cov --cov-fail-under=78`，当前 82%。
- Import Hub 结果卡：文件上传与媒体解析后显示可读条数、待 OCR 页数、重复跳过数、失败原因和可点击的证据定位；旧 `.doc` 返回转换提示；扫描页明确标注「任务成功不等于读出文字」。
- 粘贴文本与浏览器互动采用同一证据类型判断：只描述收藏/点赞/关注的语句标为 `preference_signal`，不会被抽取为技能事实。
- `GET /profiles/{id}/overview` 与 `GET /profiles/{id}/agent-manifest`：只读画像统计、证据覆盖度和机器可读的 Agent 能力清单；Agent 只能提案，不能静默写长期画像。
- 工作台画像可视化：五类分布、技能矩阵、证据时间线、覆盖度、报告八章全览和匹配分数拆解，全部提供文字表格降级，不引入图表库。
- 本地职业目录 `roles.json` 与课程目录 `courses.json`，配套只读 API 与确定性推荐；课程优先链接项目自己的教程，不使用外部付费数据源。
- 保存与对比 2–3 份 JD（`saved_jobs`）、学习看板与进度记录（`learning_progress`）；进度只能关联已存在的 Evidence，不产生新能力事实。
- 自陈测评：工作方式偏好、可选活动兴趣、自填人格标签；另有约束条件与自定义画像维度。结果单独存储、可跳过/重做/删除，不写入事实画像、不改变匹配分。
- 运行时新增 `profile_cartographer`、`role_scout`、`curriculum_planner` 三个只读 specialist；`Coordinator` 预算参数化，新增 `delegate_many` 用于无依赖角色的有限并行。

### Changed

- 前端视觉：先收敛为单一令牌层并修掉重复 `:root`，随后整体改为「暖纸 + 墨 + 赤陶」的印刷编辑风，替换掉默认靛蓝 SaaS 观感。`app/styles/tokens.css` 仍是唯一令牌源，新增 `--serif`（Noto Serif SC）只用于标题，正文与数字保持无衬线。中文标题字距 0、字号上限 60px、容器 1200px、圆角收到 4–13px。
- 标题层级改用衬线后，`h1–h4` 统一 `letter-spacing:0`；`h5` 与表单控件保持无衬线，避免数字和输入框失去节奏。
- 技能展示不再用「可信度百分比长度条」：改为 5 格等级刻度 + 可信度高/中/低分档 + 证据条数。原来所有条目都是 70%，条长完全一样，等于没有信息。
- 空状态从「＋ 加一句话」改为带下一步动作：无画像时跳到导入框、无报告时跳到岗位匹配、Copilot 空态可一键填入示例问题。
- 运行记录里的单个操作按钮不再被 `.report-actions button { flex:1 }` 拉成满宽横条。
- CSS 拆为 `tokens / base / shell / landing / workspace` 五层，`globals.css` 只做 `@import`；不再存在"后一段覆盖前一段"的双设计系统。
- 工作台从营销式 hero 改为工具头 + 五步流程条；section 间距从 100px 降到 40–56px；空状态合并为一块说明，不再堆四个占位框。
- 画像分布改为 SVG 雷达图，类别少于三类时自动降级为条形；技能与覆盖度增加状态色与百分比，`pill` 状态标签中文化；新增/修正 `confirmed / supported / weak / pending` 四个状态样式。
- 工作台状态与副作用抽到 `lib/use-workspace.ts`（32 个 state、26 个 handler），`app/workspace/page.tsx` 由 830 行降到 336 行，只保留渲染。
- Run 事件序号改为数据库层 `UPDATE ... RETURNING` 原子自增，避免并行进度写入重复 seq；`delegate()` 失败时补发 `step.failed` 终态事件，并记录 `duration_ms`。
- 所有本轮新表都纳入隐私导出与账号删除清单；测评与画像变更会把已有报告标为 stale。
- 本地职业目录新增 `riasec` 字段，用于兴趣结果的方向线索匹配；线索只说明兴趣重合，不代表能力或市场结论。
- 测评代码按领域拆分：`api/routes/assessment.py` 只保留测评结果（快测 + 三份量表 + 历史），约束/维度/画像模式/面试故事移到 `profile_extensions.py`；请求模型移到 `schemas/assessment.py`；旧快测与量表统一走 `services/assessment.py` 的 `record_assessment`，不再各写一套落库与 stale 逻辑。前端 `assessment-card.tsx` 拆为编排 + 快测 + 答题器 + 结果视图 + 约束维度五个文件。

### Fixed

- 后台上传完成后可在任务中心打开导入结果，查看可读证据、待 OCR 页数与原文。浏览器回归覆盖 HTML 上传。
- 面试故事使用独立编号，同一账号可保存多条同名故事。新增回归覆盖相同长标题。
- 公开链接证据卡与 GitHub 导入的确认复选框被 `.link-card-form input { min-width:170px }` 拉成 170px 宽，与说明文字分离；改为 `min-width:0` 的 15px 复选框。
- 刷新工作台时不恢复已保存画像，用户会误以为数据丢失；挂载时重新拉取 profile、overview 与 evidence。
- 同一用户在 1 秒内连续提交同一量表会撞 `(user_id, instrument, version, taken_at)` 唯一键并返回 500：`taken_at` 改为 Python 侧微秒时间戳，SQLite 的秒级 `CURRENT_TIMESTAMP` 不再造成碰撞；补回归用例。
- 镜像启动即崩：Dockerfile 用 `uv sync --frozen` 读 `backend/uv.lock`，而 `pyproject.toml` 新增了 `prometheus-client` 却未重新 lock，容器报 `ModuleNotFoundError`。已重新生成锁文件（仅新增 coverage / prometheus-client / pytest-cov）。
- `pip-audit` 同时使用 `--strict` 与 `--skip-editable` 会把这个项目自己当成错误并以退出码 1 结束，扫描根本没开始；去掉 `--strict`。
- pytest 8.4.2 命中 PYSEC-2026-1845（UNIX 上 `/tmp/pytest-of-{user}` 全局可写，本地 DoS 与可能的提权）；dev 依赖升到 `pytest>=9.0.3,<10` 与 `pytest-asyncio>=1.0,<2`。生产镜像用 `--no-dev`，运行时不引入 pytest。
- Dependabot 的 Python 生态指错：仓库有 `backend/uv.lock` 且镜像由 uv 构建，应使用 `uv` 而不是 `pip`。
- GitHub 仓库地址带 `?tab=readme` 或 `#install` 时被误判为非法 `owner/name`：规范化时先剥离 query 与 fragment。

### CareerLens 0.4.0 - 2026-11-19

Runtime release: long-running work moves off the request thread into a durable,
resumable background worker with a live task center in the workbench.

### Added

- Durable background runs for document/media import, Wiki compilation, job analysis, and career reports. The workbench supports progress replay, approval, cancellation, and opening saved results.
- A PostgreSQL-backed Worker with per-user serialization, idempotency, lease recovery, revision fencing, and structured specialist workflows; no Redis is required.
- A transactional evidence index outbox retries Qdrant writes and deletes without blocking successful database ingestion.
- Open-source maintenance setup: ROADMAP, Code of Conduct, Issue/PR templates, dependabot, and a Docker double-worker smoke job in the quality gate.

### Fixed

- Production build: SSE progress decoding now uses a manual `TextDecoder` instead of `TextDecoderStream`, which no longer type-checks under TypeScript's stricter `Uint8Array<ArrayBufferLike>` generic. `pnpm build` succeeds again.
- Job matching and learning-plan computation: priority labels stay local to each JD clause, `weekly_hours` is validated, and required work is scheduled before optional gaps.

### CareerLens 0.3.0 - 2026-11-18

Knowledge organization release: compiled, versioned Wiki pages with query-time
mode switching and configurable model roles.

### Added

- Versioned Wiki pages compiled from evidence (`POST /api/v1/wiki/compile`). Content and citation changes bump the version; link bookkeeping does not. Rollback restores content and citations as a new version, and machine revisions are pruned before human ones.
- Short-handle citation mapping: the compiler presents `c000`-style handles to the model and resolves them back to stable evidence ids before persisting; unknown handles are dropped and inline markers stripped from page Markdown.
- Table row-identity guard: rewrites that silently drop source table rows are rejected at the single page-write path, instead of being persisted unnoticed.
- Query-time mode switching: `ChatRequest.mode = rag | wiki | hybrid` — build once (RAG index / Wiki page / both), then switch without rebuilding. Hybrid interleaves ranked RAG and Wiki hits without comparing incompatible scores. The workbench can compile selected evidence, switch modes, and open cited Wiki pages.
- Role-bound LLM providers via `MODEL_ROLE_BINDINGS` (answer/wiki/analysis/profile) and a two-stage cascading reranker (`RERANK_STAGES_ENABLED`, coarse top-15 → fine top-5) with lexical degradation on stage failure. Both are CareerLens's own designs, not copied from WorkBuddy or WeKnora.

### Fixed

- Answer composition now handles Wiki hits (which carry `page_id`/`slug`) as well as RAG hits (`evidence_id`); previously a Wiki citation could raise a key error in the fallback answer and the model citation allow-set.
- Wiki writes reject concurrent changes and unavailable evidence. Deleting a source removes affected Wiki pages or revisions and linked parsed blocks. Qdrant hits are checked against live database evidence.
- Uploads now persist source locations and stable evidence references. User-scoped deduplication also holds for concurrent inserts; profile approvals index only after committing.
- The cascade selects the fine top-k across the entire coarse shortlist. Both model-role and reranker settings are passed through Compose.
- Updated Next.js and its ESLint config to 16.4.5 for security fixes.
- Job scoring keeps priority labels local to each JD clause, makes missing required skills explicit, and schedules required work before optional gaps. Reports and Copilot no longer reuse outdated job analyses.

### CareerLens 0.2.0 - 2026-11-18

A foundation release: robustness fixes plus a structure-aware ingestion layer,
source-level deduplication, and durable multi-turn context.

### Added

- Multi-turn conversations: `ConversationMessage` persistence with an Alembic migration, prior-turn context assembly into the generation input, and full history returned in the chat response and rendered by the frontend workbench.
- `manage`-scoped authorization for instance-wide evaluation and observability endpoints in `required` auth mode (open in `disabled`/`optional` for local demos).
- Structure-aware parsing contract (`ParsedDocument` / `ParsedBlock`) with durable `SourceDocument` records; PDF pages parsed with numbering and text/scanned classification (image-area heuristic), DOCX tables, CSV/TSV, and a widened upload whitelist. OCR keeps per-line boxes; ASR keeps segment timestamps.
- Source-level deduplication keyed on `user_id + content_hash`: re-uploading identical text reuses the evidence row and appends the new origin to `source_metadata["sources"]`, so duplicate uploads no longer inflate profile confidence.
- Remove suppression: a user-removed profile item is tombstoned and will not reappear on rebuild. Profile rebuild and confirmed corrections mark affected reports `is_stale`.
- Frontend document upload card (PDF / DOCX / TXT / MD / CSV) wired to the existing upload endpoint.

### Changed

- Backend Dockerfile now uses a two-stage uv build with `uv sync --frozen` against `uv.lock`, making dependency versions reproducible and allowing the `observability` extra (plus existing `ml`/`multimodal`) to be installed via build args.
- Report version allocation is now atomic: a `(user_id, version)` unique constraint plus bounded retry eliminates the `max(version)+1` race (migration renumbers any pre-existing duplicates).

### Fixed

- Restored the `backend/app/models/` ORM package, which a bare `models/` rule in `.gitignore` had silently excluded from the repository. Fresh clones can now import `app.models` and run the test suite (was: collection error).
- Fixed `hybrid_search` pairing each returned `content` with a loop-leftover record instead of its own `evidence_id`, which silently corrupted local retrieval and evaluation results.
- Approval of a profile update now commits the correction evidence, profile changes, and proposal status in a single transaction; a mid-approval failure can no longer leave orphan evidence behind.
- `/health/ready` now returns HTTP 503 with `status: degraded` when a dependency is unavailable, so orchestrators can stop routing traffic to unhealthy instances.

### CareerLens 0.1.0 - 2026-10-16

### Added

- Evidence ingestion for text, documents, authorized Bilibili/Weibo exports, images, audio, and video.
- Evidence-grounded structured profiles, user-approved long-term memory updates, JD matching, skill gaps, learning paths, career reports, and LangGraph chat.
- PostgreSQL persistence, Alembic migrations, Qdrant hybrid retrieval, model and retrieval provider abstractions, and PostgreSQL checkpoints.
- DeepSeek/OpenAI-compatible and local Qwen routes with deterministic fallbacks.
- Authenticated MCP stdio/Streamable HTTP server, scoped access tokens, audit records, privacy export, and account deletion.
- Evaluation datasets, regression gates, model observability, OpenTelemetry integration, and GitHub Actions quality checks.
- Next.js workbench, Docker Compose deployment, production configuration template, service health checks, and disposable full-stack smoke tests.
