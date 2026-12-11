# M2 实施与组合验收矩阵

基线：M1 最终提交 `5a7c4aadbda4bd5b747c9d212a2fb78f635f0e5d`（树 `905646824c5c61083987f5490279a91d6ce2f8db`）。
权威规范：`开发文档/LifeLens_产品级重构与完整交付总规范.md` §6–§8、里程碑 M2 与验收矩阵 A11/B04–B11/C01–C10。
状态口径：`pass`=本轮实际执行并通过；`partial`=代码路径存在但缺口未闭合；`pending`=尚未实施；`external_unverified`=依赖真实模型/真实资料，不冒充通过。

## 基线审计

| 契约 | 基线现状 | M2 缺口 |
|---|---|---|
| §6.2 分段与覆盖 | `segment.py` 已提供按逻辑来源分组、完整 coverage key；preview 已排除 success coverage | 缺 quick/incremental/full 模式、balanced 预算分配、eligible/omitted 回执、模型切换/相邻片段变化的组合断言 |
| §6.3 调度与账本 | `worker.py` 已有 CAS、fence、租约恢复、unknown 保守计费、派发前重验 | 缺两 worker 同时领取、失败重试成功、旧任务缺版本的 M2 组合回归 |
| §7.2 主题归并 | `intelligence_topics.py` 基于 Claim 做确定性时间线；Finding 模型已有 PersonalTopic/TopicMembership | 时间线未直接读 Finding；缺主题 merge/split/rename 的不可变版本语义 |
| §7.3 多证据综合 | `chat_insight_synthesis.py` 读旧 ChatInsight，产出 Finding；本地汇总标记为非语义综合 | 缺 Finding 权威 topic snapshot、独立证据判断、L3 能力门禁与专用评测路径 |
| §7.4 变化 | Claim 双时间版本与 Finding 失效传播已实现 | 缺 `/changes` 汇总新发现、修订、待核对、失效与覆盖范围 |
| §8 证据驱动访谈 | `intelligence_interview.py` 基于 Claim 生成确定性追问候选；`personal_interview.py` 已有可恢复访谈 | 候选未读 Finding/精确引用，未从认知卡发起；答案→Finding→Claim 链路未在新 API 中闭合 |
| §8.3 认知中心 | `/insights` 已有候选、任务、主题时间线、综合面板 | 缺主题卡/变化/追问 tabs 与 canonical intelligence API 接入；J2/J3 E2E 仍走旧 insights 路由 |

## 交付物与命令

| 类别 | 实际内容 | 命令与结果 |
|---|---|---|
| 统一分析 | `analysis.preview` 增加 `quick/incremental/full`、balanced 预算、`eligible/selected/omitted`；`job_control` 增加 retry | `test_intelligence_m2_analysis.py` 3 项通过 |
| 主题 | `services/intelligence/topics.py`：Finding 权威时间线、本地 n-gram 候选、rename/merge/split 不可变版本 | `test_intelligence_m2_topics.py` 5 项通过 |
| 综合 | `services/intelligence/synthesis.py`：topic snapshot、独立证据、支持/反例、L3 能力门禁；`chat_insight_eval.py` 专用 L3 runner | 无报告时 L3 fail-closed；通过报告与注入反例测试通过 |
| 变化 | `services/intelligence/changes.py` 与 `/changes` | 新发现、修订、待重核、失效与覆盖回执可读 |
| 访谈 | `services/intelligence/interview_policy.py`：Finding 驱动候选；答案写为精确证据 Finding；删除访谈联动撤回 | `test_intelligence_m2_topics.py` 与隐私回归通过 |
| canonical API | `/topics`、`/topics/candidates`、`/topics/{id}/timeline`、`/topics/rename|merge|split`、`/changes`、`/synthesis`、`/interview/questions` | HTTP 与浏览器旅程验证 |
| 前端 | `/insights` 主题时间线、变化、多证据汇总、下一步追问；`/interview` 改用 canonical 候选 | lint 通过、18 单测通过、生产构建通过 |
| 后端全量 | Ruff 全绿 | 830 通过 / 13 跳过，覆盖率 84.50% |
| 浏览器 E2E | Playwright 按 CI 两段配置运行 | 公开 10 项、登录态 10 项全部通过；J2/J3 已走 canonical Finding 流程 |
| 迁移 | 未新增表或字段 | `alembic heads` 仍为单 head `m2b2c3d4e5f6` |

## A/B/C 验收状态

| ID | 状态 | 证据 |
|---|---|---|
| A11 | pass | 身份修订与旧覆盖失效由既有 S8/C1 回归及新覆盖键测试覆盖 |
| B04 | pass | Finding 身份幂等与拒绝不复活由 M1 回归覆盖 |
| B05 | pass | 模型切换改变 coverage key，旧覆盖不复用 |
| B06 | pass | 精确 span/版本变化改变覆盖键；相邻片段不因 content hash 旁路跳过 |
| B07 | pass | balanced 预算优先覆盖各来源，`omitted` 明示预算不足片段 |
| B08 | pass | retry 生成新 Attempt 与新 fence，历史 attempt 不被重写 |
| B09 | pass | 条件 UPDATE CAS 阻止第二个 worker 重复领取 |
| B10 | pass | 租约过期、取消与迟到结果由 M1 组合回归及 retry 测试覆盖 |
| B11 | pass | 旧任务退役与重新预览授权由 `run_upgrade` 与 `reauthorize` 回归覆盖 |
| C01 | pass | 本地 n-gram 候选不依赖相同 hash；低置信只作待核对候选 |
| C02 | pass | 综合要求至少两处独立来源/时间间隔，重复片段不算独立支持 |
| C03 | pass | 主题时间线分离支持、反例、范围与未知项 |
| C04 | pass | 无支持/仅反例的综合被拒绝；证据删除后 Finding 失效传播 |
| C05 | pass | 访谈回答作为 `interview_answer` 精确来源进入独立 Finding，不伪造聊天证据 |
| C06 | pass | 同观察重确认沿用 Finding/Claim 身份并生成新版本 |
| C07 | pass | rename/merge/split 仅改主题关系与标签，不改 Claim、证据或时间 |
| C08 | pass | 多记录独立 Finding 形成有据观察并保留反例与范围 |
| C09 | pass | J2/J3 canonical API 与浏览器 E2E 通过 |
| C10 | pass | 答案编辑/访谈删除触发 Finding 失效与隐私导出清理 |

真实模型 L3 质量、授权真实聊天/微信样本和 PostgreSQL 环境仍为 `external_unverified`；本轮不把合成 runner 的通过冒充真实模型质量验收。
