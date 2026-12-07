# 第四轮 W01–W40 场景矩阵

本文对应《LifeLens 第四轮产品价值深化与质量收尾实施规范 V1》。基线主线 `0eb401b`，本轮本地整改分支见 `开发文档/LifeLens开发台账.md`。状态只记录已经取得的证据：`pass` 为自动化或本机实测通过，`partial` 为部分链路有证据但未完成整场景，`blocked` 为缺少外部条件。真实模型质量、独立新手和目标设备不因合成测试或 CI 通过而自动转为通过。

本机门禁：后端 `ruff check` 通过，完整 pytest **699 通过 / 13 跳过，覆盖率 86.25%**（门槛 78%）；前端 lint、18 项单测、生产构建与桌面静态导出通过；浏览器公开场景 **10 通过 / 5 跳过**，登录态 5 项因环境跳过。证据目录见 `开发文档/验收记录/第四轮产品价值深化与质量收尾验收.md`。

| ID | 场景 | 状态 | 证据或边界 |
|---|---|---|---|
| W01 | 创建陈述→修改用途→删除 | pass | `tests/test_fourth_audit_t41.py`：实体 CAS、片段版本与整条删除分离 |
| W02 | 两次用途更新→来源更正→审核 | pass | `test_b402_source_review_advances_both_version_sequences`：实体与片段版本均单调 |
| W03 | 旧窗口删除→另一窗口更新用途/事实 | pass | `test_b401_entity_cas_rejects_stale_fragment`、`test_third_audit_t32.py` 更新后冲突提示 |
| W04 | PATCH 只提交一种用途字段 | pass | `test_b406_partial_patch_preserves_omitted_use_fields`：省略保持、空列表生效、无变化不 bump |
| W05 | 私密用途变更→旧预览→流式/固定任务→再次授权 | pass | B406 字段语义 + 第三轮 T31 在途撤权测试仍通过 |
| W06 | 同一陈述临时覆盖多个片段→用途调整→复核 | pass | B402 单调分配 + `test_third_audit_t32.py` 全片段复核回归 |
| W07 | 记录普通补写→引用固定旧版本的历史报告 | partial | 普通编辑默认保留历史；版本化来源匹配已修正，缺专用 UI 回归 |
| W08 | 记录事实纠正→确认陈述/派生成果→AI 与规划 | pass | `test_b403_record_correction_marks_versioned_source_stale`：`correction=true` 标记待复核 |
| W09 | 来源更正→重新确认→隐私删除 | partial | 现有 `test_remediation_privacy.py` 覆盖删除强清理，未重跑全部组合 |
| W10 | 检索同一 claim 不同历史片段 | partial | 来源选择器已明示单片段限制；多片段复合身份按规范可延后 |
| W11 | 预览恢复→目标发生变化→正式恢复 | pass | `test_b405_preview_fingerprint_binds_target_before_restore`：目标变化后拒绝写入 |
| W12 | 旧备份→删除/撤权/待复核→恢复 | pass | `test_backup_restore_guard.py`：删除与凭证恢复需分别确认，披露冲突仍拒绝 |
| W13 | 复盘引用陈述→撤销用途→再次 AI/导出 | pass | `require_review_disclosure` 统一入口 + `test_b407_review_disclosure_blocks_claim_without_export` |
| W14 | 近期报告/历史报告→删除直接或间接来源 | partial | B309/B407 递归检查通过；未新增报告正文相似度删除能力 |
| W15 | 未登录/无模型→首页→个人工作区 | partial | 新增 `/home` 聚合只读投影并静态导出；公开 E2E 未针对新路由重跑 |
| W16 | 新手样例→导入→确认→时间线 | partial | B408 重复 key 修复；导入页有筛选/进度，完整新手走查待 T45 |
| W17 | 1000+ 合成消息→筛选→分批提取 | partial | 后端筛选/进度接口已实现；1000+ 合成数据走查尚未执行 |
| W18 | 多批提取成功/失败→刷新→恢复 | partial | 复用原有模型任务幂等与恢复；本轮未新增断网组合回归 |
| W19 | 批处理期间取消/撤权/删除 | partial | 单次授权与在途撤权保留；自动批次外发未实现，故无批量取消场景 |
| W20 | 候选重复/冲突/未知日期→审核 | partial | 候选编辑/日期校验沿用既有测试；未新增批量审核冲突报告 |
| W21 | 访谈暂停/恢复/结束→候选→档案 | partial | 第三轮 E2E 与既有测试通过；本轮仅增强下一步衔接说明 |
| W22 | 当前+历史+假设→AI 个人说明书 | pass | `test_manual_analysis_adopts_artifact_with_typed_sources`：事实/洞察/未知分区与来源回查 |
| W23 | 资料稀少→说明书/决策报告 | partial | 输出 schema 强制 unknowns；稀疏资料真实语义评分未执行 |
| W24 | AI 结果引用不存在或未授权 ID | pass | `_result` 对 Manual/Brief source_ids 做授权集合校验 |
| W25 | 三个月路线→两个不同方案→当前周 | pass | `test_stage_plan_adoption_creates_week_draft`：路线实质差异、当前周程序校验 |
| W26 | 方案采纳→旧目标版本/账本变化→激活 | pass | 阶段采纳用当前 `PlanRevisions` 生成草稿；旧证明不可复用 |
| W27 | 已实际投入→路线调整→暂停/恢复 | partial | 计划 lineage 与 pinned 逻辑保留；路线调整专门回归未新增 |
| W28 | 单个决策→模型失败/依据不足→保存 | partial | `decision_analysis` 后端与产物链路已实现；UI 与真实语义用例未补 |
| W29 | 复盘建议→草稿→确认→新一周 | partial | 复盘产物可编辑；建议到行动草稿的专用入口待下一小批 |
| W30 | 新报告生成→网络中断→恢复→采用 | partial | 模型任务 recover/stream 保留；新产物类型未做断网重放测试 |
| W31 | 复用选材→改变用途/模型/账户 | pass | 选材复用只在会话内保存引用；每次发送仍由指纹和预览复核 |
| W32 | 历史隔离→追问→选材变化 | pass | 第三轮 T31/T32 与本轮保留的预览绑定测试 |
| W33 | 编辑报告→下载→刷新→历史版本 | pass | 产物中心区分阅读/编辑、未保存编辑与已保存版下载 |
| W34 | 报告引用→来源详情→返回 | pass | 产物 typed 输入清单带来源链接；无权限时服务端拒绝 |
| W35 | 恶意 Markdown/提示注入/模型输出 | partial | 规则提示与源引用校验保留；产物用纯文本渲染，不执行 HTML/脚本 |
| W36 | Windows/Web/窄屏/无模型操作 | partial | 前端 lint、18 项单测、生产与桌面静态导出通过；浏览器公开 10 项通过、登录态 5 项因环境跳过；窄屏真机走查未执行 |
| W37 | 合成完整产品案例从安装到导出 | partial | `docs/release/assets/fourth-round-case.json` 已提供；完整 8 步走查待独立执行 |
| W38 | 真实模型 A01–A15 与人工语义评测 | blocked | 本地 Ollama qwen2.5:0.5b 基础链路已验证；A01–A15 与商业模型未评测 |
| W39 | 独立新手任务+跨日/周回访 | blocked | 第三轮任务表已准备；第四轮 5 位未参与开发的新手尚未招募 |
| W40 | PR CI→main CI→候选资产→文档 | partial | PR #16 已创建（`321ad40` → `0eb401b`）；PR CI、main CI、新候选资产和 Release 尚未执行 |
