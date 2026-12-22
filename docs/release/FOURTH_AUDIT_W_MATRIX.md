# 第四轮 W01–W40 场景矩阵

本文对应《LifeLens 第四轮产品价值深化与质量收尾实施规范 V1》。基线主线 `0eb401b`，本轮收尾继续统一在 `stage/s6-product-value` / PR #16。状态只记录已经取得的证据：`pass` 为自动化或本机实测通过，`partial` 为部分链路有证据但未完成整场景，`blocked` 为缺少外部条件。真实模型质量、独立新手和目标设备不因合成测试或 CI 通过而自动转为通过。

本机门禁：后端 Ruff 通过，完整 pytest **704 通过 / 13 跳过，覆盖率 86.37%**（门槛 78%）；前端 lint、18 项单测、生产构建与桌面静态导出通过；浏览器公开场景 **10 通过 / 6 跳过**（登录态由独立脚本执行），登录态场景 **6 通过 / 0 跳过**（含真实 Agent 调度器）。证据目录见 `开发文档/验收记录/第四轮产品价值深化与质量收尾验收.md`。

| ID | 场景 | 状态 | 证据或边界 |
|---|---|---|---|
| W01 | 创建陈述→修改用途→删除 | pass | `tests/test_fourth_audit_t41.py`：实体 CAS、片段版本与整条删除分离 |
| W02 | 两次用途更新→来源更正→审核 | pass | `test_b402_source_review_advances_both_version_sequences`：实体与片段版本均单调 |
| W03 | 旧窗口删除→另一窗口更新用途/事实 | pass | `test_b401_entity_cas_rejects_stale_fragment`、`test_third_audit_t32.py` 更新后冲突提示 |
| W04 | PATCH 只提交一种用途字段 | pass | `test_b406_partial_patch_preserves_omitted_use_fields`：省略保持、空列表生效、无变化不 bump |
| W05 | 私密用途变更→旧预览→流式/固定任务→再次授权 | pass | B406 字段语义 + 第三轮 T31 在途撤权测试仍通过 |
| W06 | 同一陈述临时覆盖多个片段→用途调整→复核 | pass | B402 单调分配 + `test_third_audit_t32.py` 全片段复核回归 |
| W07 | 记录普通补写→引用固定旧版本的历史报告 | partial | 普通编辑默认保留历史，版本化来源匹配已修正；事实纠正前端入口已接通，缺专用 UI 回归 |
| W08 | 记录事实纠正→确认陈述/派生成果→AI 与规划 | pass | `test_b403_record_correction_marks_versioned_source_stale` + 记录页「事实纠正」勾选框 |
| W09 | 来源更正→重新确认→隐私删除 | partial | `test_remediation_privacy.py` 覆盖删除强清理；未重跑全部组合 |
| W10 | 检索同一 claim 不同历史片段 | partial | 来源选择器明示单片段限制；多片段复合身份按规范延后 |
| W11 | 预览恢复→目标发生变化→正式恢复 | pass | `test_b405_preview_fingerprint_binds_target_before_restore`：目标变化后拒绝写入 |
| W12 | 旧备份→删除/撤权/待复核→恢复 | pass | `test_backup_restore_guard.py`：删除与凭证恢复需分别确认，披露冲突仍拒绝 |
| W13 | 复盘引用陈述→撤销用途→再次 AI/导出 | pass | `require_review_disclosure` 统一入口 + `test_b407_review_disclosure_blocks_claim_without_export` |
| W14 | 近期报告/历史报告→删除直接或间接来源 | pass | B309/B407 递归检查 + `test_fourth_audit_t46.py`：普通记录与单决策删除撤回分析产物 |
| W15 | 未登录/无模型→首页→个人工作区 | pass | `/home` 使用真实数据并区分读取失败与零值；公开浏览器断言 10 项通过 |
| W16 | 新手样例→导入→确认→时间线 | pass | 登录态 E2E 覆盖导入、陈述确认、计划、复盘与导出；独立新手仍为 W39 |
| W17 | 1000+ 合成消息→筛选→分批提取 | partial | 统一 `import`/`import-item` 进度，区分采用/分析/待确认/失败/未分析，提供本地分批队列；1000+ 数据走查未执行 |
| W18 | 多批提取成功/失败→刷新→恢复 | partial | 模型任务恢复保留；断网组合回归未新增 |
| W19 | 批处理期间取消/撤权/删除 | partial | 单次授权与在途撤权保留；自动批量外发未实现，故无批量取消场景 |
| W20 | 候选重复/冲突/未知日期→审核 | partial | 候选编辑与日期校验沿用既有测试；未新增批量审核冲突报告 |
| W21 | 访谈暂停/恢复/结束→候选→档案 | pass | 登录态 E2E 覆盖暂停、跳过、刷新与补答，窄屏 390px 无横向溢出 |
| W22 | 当前+历史+假设→AI 个人说明书 | pass | `test_fourth_audit_t46.py`：事实由授权快照本地构造，洞察必须有授权来源；选材支持多类型 |
| W23 | 资料稀少→说明书/决策报告 | partial | 输出 schema 强制 unknowns；稀疏资料真实语义评分未执行 |
| W24 | AI 结果引用不存在或未授权 ID | pass | `_result` 校验 source_ids 授权集合且拒绝空来源洞察 |
| W25 | 三个月路线→两个不同方案→当前周 | pass | `test_stage_plan_adoption_creates_week_draft`：路线实质差异、当前周程序校验 |
| W26 | 方案采纳→旧目标版本/账本变化→激活 | pass | `test_fourth_audit_t47.py`：采纳选项、周草稿 ID 与分析周写入产物并区分备选 |
| W27 | 已实际投入→路线调整→暂停/恢复 | partial | 计划 lineage 与 pinned 逻辑保留；路线调整专门回归未新增 |
| W28 | 单个决策→模型失败/依据不足→保存 | pass | `test_fourth_audit_t46.py` 覆盖 week 契约、预览/执行/恢复/采用/删除；计划页有分析入口 |
| W29 | 复盘建议→草稿→确认→新一周 | partial | 产物中心可把 `next_steps` 生成周草稿；未做确认与跨周回归 |
| W30 | 新报告生成→网络中断→恢复→采用 | partial | 模型任务 recover/stream 保留；新产物类型未做断网重放测试 |
| W31 | 复用选材→改变用途/模型/账户 | pass | 缓存只含引用并按账号隔离；退出清理；复用时按当前账号重读并复核版本与数量 |
| W32 | 历史隔离→追问→选材变化 | pass | 第三轮 T31/T32 与本轮保留的预览绑定测试 |
| W33 | 编辑报告→下载→刷新→历史版本 | pass | 产物中心区分阅读/编辑、未保存编辑与已保存版下载 |
| W34 | 报告引用→来源详情→返回 | pass | typed 输入清单链接携带版本，档案/记录页按版本读取 |
| W35 | 恶意 Markdown/提示注入/模型输出 | partial | 规则提示与源引用校验保留；产物用纯文本渲染，不执行 HTML/脚本 |
| W36 | Windows/Web/窄屏/无模型操作 | partial | lint、18 单测、双端构建、公开 10 项与登录态 6 项通过；窄屏真机走查未执行 |
| W37 | 合成完整产品案例从安装到导出 | partial | 登录态合成案例覆盖记录→档案→导入→计划→复盘→导出，安装资产未重新验证 |
| W38 | 真实模型 A01–A15 与人工语义评测 | blocked | 本地 Ollama qwen2.5:0.5b 基础链路已验证；A01–A15 与商业模型未评测 |
| W39 | 独立新手任务+跨日/周回访 | blocked | 第三轮任务表已准备；第四轮 5 位未参与开发的新手尚未招募 |
| W40 | PR CI→main CI→候选资产→文档 | partial | PR #16 已创建；远端 CI 状态因网络 502 未能复核，main CI、候选资产和 Release 尚未执行 |

## 补充专项回归（2026-12-21，历史行口径不变）

| 编号 | 状态 | 新增证据 |
| --- | --- | --- |
| W09 | pass（本地自动化） | `tests/test_round25_profile_lifecycle.py::test_w09_correction_reconfirm_then_privacy_erase`：来源更正生成 proposed 片段并继承全部 active 边、重新确认后成为当前版本、隐私擦除把所有版本的派生正文清为不可逆墓碑。 |
| 关联 M24 | pass（本地自动化） | 同上 `test_m24_independent_statement_survives_source_erase`：用户独立自述使用 `manual_independent`，来源擦除只清派生片段，自述正文保留。 |
| 关联 M25 | pass（本地自动化） | 同上 `test_m25_partial_and_full_invalidation_and_reconfirmation`：派生片段的一条/全部输入边失效均拒绝当前使用，失效边不会被重新确认或克隆复活。 |

## 补充专项回归（2026-12-21 第二组，历史行口径不变）

| 编号 | 状态 | 新增证据 |
| --- | --- | --- |
| W07 | pass（API 层自动化） | `tests/test_round27_value_chain.py::test_w07_factual_correction_keeps_history_and_flags_derivatives`：勾选事实纠正后旧版本保留、派生陈述转为待复核 proposed 片段；前端 `records-workspace` 的纠正勾选框为既有入口，本轮不重复真机走查。 |

## 补充专项回归（2026-12-21 第三组，历史行口径不变）

| 编号 | 状态 | 新增证据 |
| --- | --- | --- |
| W18 | pass（本地自动化） | `tests/test_round28_analysis_recovery.py::test_w18_retry_only_recovers_failed_batch`：多批提取中只有 failed 片段被重试并回到 queued，成功批次保持 covered 且重试明确拒绝；授权 revision 不推进。 |
| W27 | pass（本地自动化） | `tests/test_round29_plan_lifecycle.py::test_w27_route_change_with_actual_log_can_pause_and_resume`：已实际投入后暂停并用同一认知/账本依据恢复，投入分钟与业务骨架保留。 |

## 补充专项回归（2026-12-21 第四组，历史行口径不变）

| 编号 | 状态 | 新增证据 |
| --- | --- | --- |
| W20 | pass（本地自动化） | `tests/test_round30_import_conflicts.py::test_w20_conflicting_batch_reports_every_item`：同批次多文件的重复消息生成逐项 `conflict_report`，报告含 session/source/reason 且暂存不被静默丢弃；同时修正 `chat_archive.job_view` 暴露该报告，审核端可见。 |

## 补充专项回归（2026-12-21 第五组，历史行口径不变）

| 编号 | 状态 | 新增证据 |
| --- | --- | --- |
| W29 | pass（本地自动化） | `tests/test_round31_review_handoff.py::test_w29_review_suggestion_reaches_next_week_as_ledger_fact`：复盘建议落成用户自写计划草稿、显式激活并记录实际投入，次周复盘通过周期边界读取该账本事实，用户建议仍保留 `requires_confirmation` 且不与事实混用。 |

## 补充验证（2026-12-21，历史行口径不变）

| 编号 | 状态 | 新增证据 |
| --- | --- | --- |
| W37 | partial（资产完整性已复验） | 对 `本地交付/S1`、`S5` 及各 rc.2/审计目录逐个规范化换行后执行 `sha256sum -c`，安装包、源码包、`BUILD_INFO.txt`、`THIRD-PARTY.json` 全部 OK；从安装到导出的完整本机仍需在目标设备重跑，未冒称通过。 |
| W36 | partial（环境受限） | 前端 lint / 单测 / 生产构建通过；窄屏真机走查需目标设备，本轮未执行。 |

## 补充专项回归（2026-12-21 第六组，历史行口径不变）

| 编号 | 状态 | 新增证据 |
| --- | --- | --- |
| W17 | pass（本地自动化） | `tests/test_round32_w17_w30_w35.py::test_w17_thousand_message_filters_and_batch_extract_progress`：导入 1001 条合成消息后分页遍历无重复、关键词/日期筛选计数准确、逆序日期被拒；失败提取计 `failed` 且不冒充已处理（仍留在未处理队列供重试），成功批次区分已采用 2 / 已分析 6 / 失败 8 / 未处理 993；`test_w17_pending_task_is_never_counted_as_processed` 验证 admitted 任务计为待确认且不进入已处理。 |
| W30 | pass（本地自动化） | `tests/test_round32_w17_w30_w35.py::test_w30_new_review_artifact_recovers_after_network_interruption`：复盘模型任务遇网络中断落 `failed`、不产出产物且原复盘保持；重新授权完成任务后回执取回同一结果，伪造/篡改结果被 409 拒绝，正式采纳生成带 AI 观察标记与待核对说明的 `review_report` 产物；失败任务不能冒充完成。 |
| W35 | pass（本地自动化） | `tests/test_round32_w17_w30_w35.py::test_w35_malicious_markdown_and_prompt_injection_stay_data`：注入文本只出现在 JSON 资料字段且换行转义，系统规则明确不执行资料中的指令；恶意 Markdown/HTML 原样按 `text/markdown` + `nosniff` + `no-store` 纯文本导出；模型输出夹带额外权限字段或超长文本被拒绝且不产出产物。 |

## 补充验证（2026-12-21 第七组：窄屏浏览器与合成全链路，历史行口径不变）

| 编号 | 状态 | 新增证据 |
| --- | --- | --- |
| W36 | partial（本地窄视口自动化已补） | `frontend/e2e/personal-workbench.spec.ts::signed-in personal workbench stays usable on a narrow screen` 在本地生产构建 + 隔离 SQLite API 下用 Chromium 390×844 走查：移动端菜单可进入个人记录、保存记录成功且按钮在视口内，`/home`、`/records`、`/profile`、`/import`、`/week`、`/planning`、`/review`、`/insights`、`/timeline`、`/inbox` 十个页面无横向溢出；物理窄屏设备仍未实测。 |
| W37 | partial（浏览器链路已本地重跑） | 本地生产构建 + 隔离 SQLite API 重跑 `signed-in personal workbench saves, plans, reviews and exports real data` 通过：合成资料导入→确认 Finding/Claim→周容量→目标/里程碑/行动草稿→激活→记录实际投入/暂停/补记/更正/撤回→时间线→复盘→选择性上下文包→下载 Markdown 导出（确认未导出未选来源）。本地交付资产 SHA256 已全部复验 OK；“从安装到导出”的安装段仍需目标设备。 |

## 补充验证（2026-12-22 多宽度，历史行口径不变）

| 编号 | 状态 | 新增证据 |
| --- | --- | --- |
| W36 | partial（本地多宽度自动化已补） | 上一组窄屏 E2E 扩展为 320 / 390 / 768 三档宽度，对 `/home`、`/records`、`/profile`、`/import`、`/week`、`/planning`、`/review`、`/insights`、`/timeline`、`/inbox` 十个登录态页面逐一断言无横向溢出；本地生产构建 + 隔离 SQLite API + Chromium 实测通过。物理窄屏设备仍未实测。 |
