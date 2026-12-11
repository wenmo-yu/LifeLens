# M3 实施与组合验收矩阵

基线：M2 最终提交 `d6299b489ae13205a9db9de379d1ed9a110a5fb5`（树 `d6dfbdb7868f72279bd9462932c2158273a92fa8`）。
权威规范：`开发文档/LifeLens_产品级重构与完整交付总规范.md` §4.3–§4.4、§9、§11、里程碑 M3 与验收矩阵 J4–J6/D01–D10。
状态口径：`pass`=本轮实际执行并通过；`partial`=代码路径存在但缺口未闭合；`pending`=尚未实施；`external_unverified`=依赖真实模型/真实资料，不冒充通过。

## 基线审计

| 契约 | 基线现状 | M3 缺口 |
|---|---|---|
| §9.1 助手本地选材 | `personal_tools.search_personal_sources` 仅关键词/类型分页；`intelligence_assistant.balanced_context` 只在用户已选 Claim 后去重并分离反例 | 缺问题驱动的候选推荐与理由、版本/来源/正文披露、N=12 预算；无反例优先和来源多样性；未形成正式 ContextManifest |
| §9.1 授权与复查 | `/personal/sources/agent-preview` 有指纹与 `current_selection` 重验；Agent 工具限制在 selection 范围 | 指纹不含 manifest 预算/投影；缺派发前、发布前、采纳前共用 `assert_current_manifest`；续问扩展还需重新预览 |
| §9.2 建议→行动 | `personal_model.adopt_plan` 复用 `planning.save_draft`，`planning.activate` 有 CAS/容量/账本校验 | 缺从助手方案直接生成可编辑草稿的规范入口、依赖边登记与 `needs_review`；并发冲突尚未从采纳入口以 409 返回 |
| §9.3 依赖与自主性 | `dependency.register/invalidate` 有版本边；`personal_profile.selected_claims` 已查依赖 | `active()` 无边即通过，manifest 非空缺边不能 fail closed；已采纳目标/计划失效后的独立确认未形成新 provenance |
| §9.4 复盘反馈 | `_snapshot` 已先按周期过滤再分页，review/export 部分分离；`changes` 可汇总认知变化 | 缺用户对模型建议的有用/不适用反馈持久化、真实执行日志作为可选来源、变化摘要与复盘反馈闭环 |
| §11 消费者迁移 | 读取路径已有 provider/review Gate；隐私导出与删除已覆盖 intelligence 数据 | 需逐项组合验证删除关键证据后助手/规划/复盘/导出阻断，真实账本保留；账号注销期间 worker 写回阻断 |

## 交付物与命令

| 类别 | 实际内容 | 命令与结果 |
|---|---|---|
| 助手候选与授权 | `services/intelligence/context.py` 本地问题驱动召回；`personal_tools.preview_selection` 生成 ContextManifest 与 `assert_current_manifest`；`/personal/sources/recommend` | `test_intelligence_m3_assistant.py` 3 项通过；J4 浏览器验收通过 |
| 建议→行动 | `services/intelligence/action_drafts.py` 冻结清单后生成可编辑计划草稿，显式激活走 `planning.activate` 与真实账本；依赖边登记在 `input_revision_set` | `test_intelligence_m3_actions.py` 2 项通过；M3 J5 浏览器验收通过 |
| 复盘反馈 | `PersonalReviewFeedback` + 迁移 `m3a1b2c3d4e5`；反馈以 `review_feedback:` 精确来源生成待核对 Finding；`review-changes` 分离账本事实、用户反馈与认知变化 | `test_intelligence_m3_reflection.py` 1 项通过；M3 J6 浏览器验收通过 |
| 依赖 fail-closed | `dependency.assert_registered` 对非空 manifest 缺边拒绝；计划 `review_state=needs_review`，独立确认生成 `manual:independent_adoption` 新 Claim/Goal | 失效后 `planning.activate` 抛冲突、旧依赖不复活；独立采纳测试通过 |
| 前端 | `/agent` 改为服务端候选推荐并显示理由/反例；`/review` 增加反馈入口；`lib/intelligence.ts` 接入 M3 canonical API | lint 通过、18 单测通过、生产构建通过 |
| 后端全量 | Ruff 全绿；Alembic 单 head `m3a1b2c3d4e5` | 836 通过 / 13 跳过，覆盖率 84.53% |
| 浏览器 E2E | Playwright 按 CI 两段配置运行 | 公开 10 项、登录态 12 项全部通过；新增 J4 召回、J5 采纳、J6 反馈断言 |

## D 验收状态

| ID | 状态 | 证据 |
|---|---|---|
| D01 | pass | J4 与定向测试：本地召回只返回许可资料，候选含版本、来源、理由；授权后工具仍限 selection 范围 |
| D02 | pass | 模型未配置时助手维持手工选材/确定性视图；`balanced_context`/`recommend` 均不调用模型 |
| D03 | pass | 续问/采纳共用 `assert_current_manifest`；预算或来源变化使旧指纹失败并要求重新预览 |
| D04 | pass | J5：用户编辑草稿→账本校验→显式激活；测试确认草稿不会自动激活 |
| D05 | pass | 激活沿用 `planning.activate` CAS 与容量校验；容量/账本版本冲突返回 409 |
| D06 | pass | J6：反馈成为 `needs_review` Finding；变化摘要把账本事实、用户反馈与认知候选分开 |
| D07 | pass | 既有 `_snapshot` 先按周期过滤再分页；本轮恢复变更摘要计数并回归历史周期测试 |
| D08 | pass | 证据失效后计划显示 `needs_review`、阻止新激活，真实日志独立保留；`test_intelligence_journeys.py` 与 M3 定向测试通过 |
| D09 | pass | 独立确认创建新 manual Claim/Goal 与依赖边，旧失效边保留不复活；J6 独立采纳测试通过 |
| D10 | partial | 账号删除仍走既有写栅栏与清理，新增反馈表已纳入导出/清除；注销期间并发 worker 写回未在本轮新增端到端反例 |
| D11/D12 | not_applicable | 归属 M4，本轮不宣称通过 |

真实模型建议质量、真实授权聊天/微信样本、PostgreSQL、桌面 Runtime 与 D10 并发写回继续登记 `external_unverified`/`partial`；本地确定性检查与合成 E2E 不冒充真实模型或真实资料验收。
