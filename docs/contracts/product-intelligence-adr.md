# ADR：产品级认知内核重构（M0 基线）

状态：Accepted（M0 冻结）｜基线：`70872b9418d557587f7d5e3155510027efdd6adc`｜分支：`stage/product-intelligence`

## 决策摘要

1. 采用模块化单体，不引入微服务、独立知识图谱服务或必需的新向量库。新认知内核位于 `backend/app/services/intelligence/`。
2. 有界重构认知生产权威：新增统一 `PersonalFinding`（候选/观察/假设）作为待审核认知的唯一权威；已确认知识仍以 `PersonalClaim/Version` 为唯一权威。旧的 `ChatInsight` 停止生产新候选，迁移为 Finding 并保留旧 ID/claim_id，旧表只读适配。
3. 分析任务优先复用现有 `ChatAnalysisJob/Run/Shard/Attempt/Coverage`；泛化无法消除单会话限制时一次性迁移到 `IntelligenceJob` 并封存旧 worker，不长期双写、不并行两套调度器。
4. 不重建原文权威：聊天、AI 导入、记录、访谈回答、实际行为仍在各自领域表。派生索引/检索视图可重建，不作为第二份事实。
5. 证据/权限/依赖统一到现有 `evidence_registry` + `personal_evidence_policy` + `personal_dependency`，重写其内部契约与版本判定，不新建第四套 Gate。
6. 能力等级 L0–L3 是运行协议：同一 `require_capability` 判定供 API/预览/派发/重试/结算/UI 使用；无报告不放行 L2/L3，L1 为隔离试验。
7. 本地优先；远程工作区在上传前显式提示。第三方正文、AI 回答、系统指令默认不进入本人自述。
8. M3 助手只做本地候选召回与 ContextManifest 冻结：候选必须带版本、来源、理由和反例标记；外发、发布、采纳前都复查同一指纹，续问扩展范围必须重新预览授权。
9. M3 建议采纳不自建执行权威：用户编辑后由既有规划服务做容量/账本校验并生成草稿，只有显式激活才计入真实账本；依赖边缺失或失效时计划标 `needs_review` 且阻断新使用，独立采纳通过新的 manual 来源与新版本声明，不复活旧边。
10. M3 复盘反馈是待核对候选源，不是事实；反馈按精确版本引用进入 Finding，真实投入仍只来自账本，变化摘要对二者分列。
11. M4 截图 OCR 只在检测到本地依赖时启用；识别在内存完成且不落盘，必须人工校对身份与时间。无依赖时明确降级到文件或主动复制，不把服务不可用写成成功。
12. M4 桌面只增加用户主动触发的托盘快速采集；全局快捷键在未引入桌面插件前不宣称可用。性能证据使用可重复合成脚本，区分本地解析器/SQLite 口径与真实 PostgreSQL/模型口径。

## 唯一权威清单（实际路径）

| 概念 | 权威 | 现状→目标 |
|---|---|---|
| 聊天/AI 对话原文 | `app/models/chat_archive.py`（session/message/link）、`app/models/personal_profile.py`（PersonalImportMessage） | 保留；AI 导入适配共用解析协议 |
| 已确认个人知识 | `PersonalClaim` / `PersonalClaimVersion` | 保留为唯一已确认存储；新增公共确认事务 |
| 待审核认知 | `ChatInsight` → 目标 `PersonalFinding/Version` | 迁移 + 停旧写入 |
| 分析任务 | `ChatAnalysisJob/Run/Shard/Attempt/Coverage` → 目标 `Intelligence*` | 复用可泛化部分；必要时一次性迁移 |
| 证据引用 | `ChatInsightCitation` → 目标 `FindingCitation` | 保留精确 span/role/source_version |
| 依赖 | `app/models/personal_dependency.py` | 保留，重写版本契约 |
| 目标/计划/账本 | `personal_planning.py` / `personal_week.py` / `PersonalPlanLedger` | 保持原行为，只读统一 Gate |
| 复盘/产物 | `personal_reflection.py` / PersonalArtifact/Review | 保持权威，补精确输入版本 |
| 身份 | `ChatSourceAccount` / `ChatParticipantBinding` | 规范 scope、CAS、幂等 |

## 新旧入口迁移矩阵（目标）

| 旧入口 | 处理 |
|---|---|
| `services/chat_archive.py` 旧 scan 路径 | 兼容适配到持久 ImportJob；停止直接写入 |
| `services/personal_import.py` 各解析器 | 收敛为 `SourceAdapter`；保留 ChatGPT/通用/Markdown，新增 codex/claude/workbuddy |
| `services/chat_analysis.py` 抽取 | 委托统一内核；旧任务只读/迁移 |
| `services/personal_model.py` 旧 extraction | 委托统一内核；非提取任务保留 |
| `services/chat_insight_synthesis.py` | 降级为明确标注的 L0/L1 本地汇总 |
| 旧 REST 路由 | 适配统一服务，旧深链接可达 |

## 与规范的差异及原因

- M1-a（2026-12-09）已先完成 AI 聊天导入兼容 codex/claude/workbuddy，因用户明确强调且格式依据可本机核对；它属于 §5 / J1 的真实资料入口，不单独算产品完成。
- Claude Code 格式无本机真实样本，按公开约定实现并登记待校准；不冒充真实数据验证。
- 超大 WorkBuddy 单会话文件当前受 20 MB 上限拒绝，M4 提供拆分指引，不在 M1 静默截断。

## 里程碑与不变量

M0 基线 → M1 资料→自述 → M2 认知→访谈→变化 → M3 认知→建议→行动→复盘 → M4 完善与真实能力验证。
不变量 I01–I20 与验收 A01–Q08 以规范为准；每项须有可观察证据，`pass` 不从 collect-only 数量推断。

## M1 实施补充决策（2026-12-10，代码基线 20f5a0d + 本轮 M1 提交）

状态：Accepted（M1 内核实施）｜适用分支：`stage/product-intelligence`。本节记录实施中确定的具体契约，与上文 M0 冻结决策一致，不新增第二权威。

1. **通用任务采用新表，不伪造聊天会话。** 新增 `IntelligenceJob/Unit/Attempt/Coverage`（迁移 `m1a1b2c3d4e5`），复用现有租约/预算算法与 `personal_decision_model` 网关，不继承 `ChatAnalysisRun.session_id` 的聊天专用外键。旧聊天任务表保存历史回执；新 Scheduler 认知 tick 与 review tick 分离（`_intelligence_once`）。迁移切换期旧 worker 仍服务既有 J5/J6，切换完成后按 M1.4 停写。
2. **Finding 是候选与审核谱系唯一权威；Claim 是正式知识唯一权威。** 新增 `personal_findings/versions`、`finding_citations/effects/decisions`、`personal_topics/topic_memberships`。候选身份由精确证据 `(owner, source_kind, source_id, source_version, identity_revision, span_start, span_end, span_hash, category, modality)` 派生，绝不使用生成文字、文件名或 run id。`statement` 变化推进 `revision`，证据集合变化推进 `evidence_revision`，无变化重放两者不变。
3. **确认事务消除循环依赖。** `personal_profile.upsert_from_finding` 是内部受信入口，接收当前事务已验证的 typed proof；`adoption.confirm_finding` 按固定顺序执行：owner 写栅栏→幂等回执→当前版本 for update→期望版本/哈希断言→逐条重验引文→写新 Finding 审核版本→upsert Claim 片段→登记精确依赖→写回执。`Finding.status` 与新版本/引用/回执同事务提交。外部 API 不可指定 bypass。
4. **双时间语义保留。** 一个稳定 `PersonalClaim` 可有多个 `known_to=NULL` 且有效期不相交的片段；只有重叠片段被关闭，每个新片段版本取 `max(entity_revision, 所有片段 revision)+1`，依赖绑定到**具体新片段版本**，旧失效边不会封锁新版本。
5. **能力门禁 fail-closed。** 新 `intelligence_capability.require_capability` 与 API/预览/派发/结算共用：L0 人工与 L1 试验原句始终可用；L2 必须有目标指纹匹配且通过的完整评测报告，**无报告不得放行 L2**；L3 在 M1 明确不可用。L1 只保存验证后的本人原句，不采用模型自由推断。
6. **Canonical API** `/api/v1/personal/intelligence`：`findings/manual`（L0）、`findings`、`findings/{id}`、`findings/{id}/decision`、`jobs/preview`、`jobs`、`jobs/{id}`、`capabilities`。旧 insight 路由在切换完成前保持兼容读取，最终委托同一生产事务。
7. **原文不复制。** `FindingCitation` 只存精确引用与 span hash，正文仍在聊天/导入/记录/访谈各自的领域表；决策时逐条回权威源重验。隐私导出/删除已覆盖全部新表（`privacy.export_intelligence_data` / `purge_intelligence`），删除不留正文副本。
8. **原文引用为 Unicode code point 半开区间**，`span_hash=sha256(text[start:end])`。跨账号统一 not_found，deny 结果不携带任何正文/引句。

## M1 正式切换补充决策（2026-12-10，基于 55c7c11e）

1. **已发布迁移不可变。** `m1a1b2c3d4e5` 恢复为 d25ca3aa 原文；后续字段由独立 revision
   `m2b2c3d4e5f6` 添加，覆盖全新库、S8 非空库和上一版 M1 非空库三条升级路径。
2. **兼容发生在适配层与读取层。** 旧 `/analysis/*` API、旧 worker 名称、旧洞察路由都保留公开形状，
   但内部统一委托 `IntelligenceJob`/Finding；旧表不再产生新认知，只保留历史读取与隐私清理。
3. **授权与覆盖彻底分离。** 预览指纹绑定 token、接收方、预算、用途、来源版本与删除代次；
   覆盖键只判断材料是否已成功处理。派发前在独立事务重验当前权限与来源，`sent` 回执使
   租约过期不得免费重试。
4. **认知类与目标类分流。** AI 候选中的 preference/reflection/fact/hypothesis 等进入 Finding；
   goal/career/event 等仍由目标服务产出，不伪装成 Finding 或 Claim。
5. **来源失效是精确事务。** 聊天、导入、访谈来源删除/身份变更时，沿
   `source → finding → claim → derived target` 精确传播，保留不相交的历史区间与真实行动。

## M2 实施补充决策（2026-12-11，基于 M1 最终提交 5a7c4aa）

1. **M2 正式能力全部落在统一内核。** 新增 `intelligence/topics.py`、`synthesis.py`、
   `changes.py`、`interview_policy.py`；旧 `intelligence_topics.py` 与 `chat_insight_synthesis.py`
   只保留历史兼容读取，不再作为生产语义权威。canonical API 仍位于 `/api/v1/personal/intelligence`。
2. **分析模式是授权范围的一部分。** `quick/incremental/full` 与 balanced 预算分配写入
   authorization fingerprint 与 job selection；`eligible/selected/omitted` 明示给用户，
   `retry` 只在新 Attempt/新 fence 与剩余预算下执行，不延长原授权。
3. **主题关系是版本化的，事实与证据不可变。** rename/merge/split 只新增
   `PersonalTopic/TopicMembership` 修订，不合并 Claim、不改写 Finding 版本、时间或引用。
   本地 n-gram 只召回待核对候选，不冒充语义归并。
4. **L3 与 L0/L1 明确分层。** 本地多证据分组只能在明确标注的 fallback 下生成 Finding；
   L3 语义综合必须先通过目标指纹匹配的专用 synthesis 评测报告，再按冻结 topic snapshot
   调用模型，并对 support/counter/scope 后验校验。合成 runner 通过不等于真实模型质量通过。
5. **访谈答案是新的精确自述来源。** 追问候选来自 Finding 的冲突、时效、时间未知与证据不足；
   保存答案后以 `interview_answer:<interview>:<question>` 与原 revision 生成独立 Finding，
   答案编辑与访谈删除沿统一失效协议撤回派生认知，不修改旧结论正文。

## 整体收敛决策（基于 7af5ac1）

11. **来源变更只有一套契约。** 所有记录、导入、访谈、复盘反馈的修改/删除经
    `SourceChange(append/correct/reclassify/unlink/erase)` 在原事务传播到 Claim/Finding/依赖/ModelTask，
    历史回查与当前派发由 `require_current` 区分；证据资格只经 `personal_evidence_policy`，拒绝不返回正文。
12. **派生输入必须有精确依赖。** 依赖边带 provenance/role 并绑定实体版本；manual 独立无边合法，
    derived 缺边 fail-closed；失效按精确版本节点传播，不误伤重新确认的新版本。
13. **外发只有一条协议与一次渲染。** Manifest/Grant/DispatchGuard/BudgetLedger 统一授权与预算；
    `outbound.render` 的冻结 payload 同时用于预览与派发；重授权以 Unit.authorized_revision 冻结新集合，
    旧 Attempt 成本不可篡改。L3 是同一执行器的 operation handler，API 不再直连 Provider。
14. **TopicMembership 是组织关系唯一权威。** 时间线、综合、访谈、助手共用 active membership；
    category 经显式 membership 兼容，未归类为 ungrouped；merge/split 同事务发布新快照。
15. **采纳委托单一领域函数。** Advice receipt 绑定 ContextManifest，计划创建/编辑/激活/恢复继承依赖，
    真实投入由账本保留；来源失效只阻断后续派生使用，不抹去已发生行为。
16. **升级与运行时不抢跑。** Scheduler 只退役对账平衡 owner 的旧任务；旧模块仅作兼容 facade，
    不再写第二套 Finding/TopicMembership；错误语义与能力来源统一。
