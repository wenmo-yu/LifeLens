# 产品级重构交付矩阵（stage/product-intelligence）

基线：`70872b9418d557587f7d5e3155510027efdd6adc`。规范：`开发文档/LifeLens_产品级重构与完整交付总规范.md`。ADR：`docs/contracts/product-intelligence-adr.md`。

状态定义：`done`=本轮有可运行证据；`partial`=部分链路完成；`pending`=规范目标但未落地；`blocked`=外部条件不可得。禁止以函数存在/collect-only 数量冒充通过。

## 本轮已完成

| 项 | 对应规范 | 状态 | 证据 |
|---|---|---|---|
| M0 规范本地化 + 新分支 | §16 | done | `开发文档/LifeLens_产品级重构与完整交付总规范.md`；分支 `stage/product-intelligence` |
| M0 ADR/权威清单/迁移矩阵 | §3/§16.3 | done | `docs/contracts/product-intelligence-adr.md` |
| M0 J1–J6 测试骨架 | §14 | partial | `tests/test_intelligence_journeys.py`：J1–J6 中 J2–J6 真实通过；J1 的 `test_j1_to_confirmed_claim`（Finding 权威/确认事务，M1 内核）仍 skip |
| J2 跨来源主题时间线 | §7.4/§7.5 | done | `tests/test_intelligence_topics.py` 3 项 + `test_intelligence_journeys.py` J2；`intelligence_topics.py` 按主题/时间聚合已确认陈述，支持/反例/范围/未知项，明确非语义综合；API `/insights/topic-timeline`；前端认知页「主题时间线」；浏览器 `web-e2e-twmm9c7r` |
| J5 认知→行动旅程 | §9/§13 | done | `tests/test_intelligence_journeys.py::test_j5_cognition_to_action`：真实 API 导入→分析(provider stub)→确认 planning 用途→投影目标草稿→校验谱系，无需手工搬运 |
| J6 持续更新与纠错旅程 | §11/§13 | done | `test_j6_continuous_update_and_correction`：投影后删除来源→派生目标撤回→认知不再 confirmed，依赖失效闭环 |
| Q02 错误 ID/类别真实扣分 | §14 Q02 | done | `tests/test_intelligence_quality.py` 2 项；错误 message_id 的候选不再被当作合规弃权，计入 invalid_ids/unauthorised 并阻断 passed；正确弃权仍得满分 |
| J4 助手平衡上下文 | §9.1 | done | `tests/test_intelligence_assistant.py` 2 项 + J4 旅程；`intelligence_assistant.py` 逐条过统一 Gate、按主题去重重复表述并合并来源、把被取代陈述作为反例分离；API `/assistant/balanced-context`；浏览器 `web-e2e-y3daly5s` |
| J3 证据驱动访谈 | §8.1/§8.2 | done | `tests/test_intelligence_interview.py` 2 项 + J3 旅程；`intelligence_interview.py` 由冲突/时效/无来源/时间未知生成带证据追问候选；API `/insights/interview-candidates`；前端访谈页「根据未解决认知追问」；浏览器 `web-e2e-zpxyitaa` |
| M1-a AI 导入兼容 Codex/Claude/WorkBuddy | §5（用户重点） | done | `tests/test_ai_chat_import_adapters.py` 5 项；`docs/evidence/ai-chat-import-formats.md` |
| K04 身份绑定修订递增 | §2.2 K04 | done | `tests/test_intelligence_identity.py`；A→B→A 幂等不冲突 |
| K08 deny 响应清除正文 | §2.2 K08/§4.1 | done | `tests/test_intelligence_gate.py`；deny 不携带 excerpt/excerpts |
| K02 终态清除全部暂存正文 | §2.2 K02 | done | `tests/test_intelligence_identity.py`；commit 后未选会话正文也清空 |
| K03 删除不误伤独立暂存 | §2.2 K03 | done | `tests/test_intelligence_identity.py`；移除按 content_hash 跨会话清暂存的错误逻辑 |
| K01 同名会话不自动合并 | §2.2 K01/§5.3 | done | `tests/test_intelligence_identity.py`；旧会话认领改为精确 source_key 匹配，禁止按标题合并 |

## AI 导入支持矩阵（本轮新增）

| 来源 | 格式 | 状态 | 说明 |
|---|---|---|---|
| ChatGPT 官方导出 | conversations.json / ZIP | 已有 | 原有能力 |
| Codex CLI | rollout-*.jsonl | done | 本机真实结构核对；response_item 仅取 user/assistant |
| Claude Code | *.jsonl | done（待真实样本校准） | 依据公开 transcript 结构；本机无样本 |
| WorkBuddy | *.jsonl | done | 本机真实结构核对；空会话文件为正常空态 |
| 通用消息 JSON / Markdown | .json/.md | 已有 | 原有能力 |

## 规范剩余范围（未在本轮完成，逐里程碑推进）

| 里程碑 | 核心目标 | 状态 |
|---|---|---|
| M1 其余 | 统一 Finding 权威替换 ChatInsight、公共 Gate、K01–K03/K08/K10/K11、Finding 审核与 Claim 事务、导入 UI | pending |
| M2 | 完整覆盖分段、预算并发、语义归并、L3 综合、证据驱动访谈、变化时间线 | partial | 证据驱动访谈与变化时间线已落地（J2/J3）；语义 L3 综合仍依赖代表性模型（blocked） |
| M3 | 全消费者接入、助手上下文授权、计划账本、复盘反馈、依赖失效传播 | partial | 助手平衡上下文（J4）、J5 认知→目标、J6 依赖失效/来源撤回闭环均以真实 API 旅程通过；统一 Finding 权威替换 ChatInsight（M1 内核）仍 pending |
| M4 | OCR/Tauri、认知中心全态、多任务评测、迁移回滚、性能隐私、J1–J6 浏览器 | partial | Q02 评测器错误 ID 扣分已修复并有反例；Q03/Q04 真实模型评测依赖代表性模型（blocked）；OCR/Tauri/性能基准待推进 |

## 外部条件（blocked，不冒充通过）

- 真实模型 L2/L3 质量报告：无经复核的代表性模型与授权样本。
- 真实微信/Claude Code 用户样本：Claude 本机未安装；微信无官方可读全量接口与脱敏样本。
- OCR 真实中文识别：无可信离线引擎与模型文件。
- Tauri 实机快捷键：需桌面环境。
- 30 天真人试用：规范不要求本轮完成。

说明：这份规范是自包含的多里程碑产品交付，本轮按用户明确强调的 AI 导入兼容与 M0 契约先行落地；剩余里程碑须按 §13 逐切片完成原文→任务→认知→消费→UI 闭环后，才能标记对应 done。

## 本轮门禁（stage/product-intelligence 首个提交前）

- 后端 Ruff 通过；Alembic 单 head `b6f0a3c8d142`（本轮未新增迁移）。
- 后端完整 pytest **778 通过 / 19 跳过，覆盖率 85.87%**（门槛 78%）。19 skip 中含 J2–J6 六个显式登记的未实现旅程。
- 前端 lint、18 项单测、Web 生产构建与桌面静态导出通过。
- 浏览器公开 **10 通过 / 7 跳过**（证据目录 `web-e2e-qbrelh75`）；登录态结果见验收记录。
- AI 导入反例 5 项、J1 旅程片段 1 项、K04 1 项、K08 2 项全部通过。

注意：这些门禁只证明本轮已落地部分稳定，**不代表 M1–M4 完整产品重构完成**；剩余里程碑按 §13 逐切片交付。
