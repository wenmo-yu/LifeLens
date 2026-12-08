# S8 开发验收矩阵

基线：`6becd90`。状态按实际证据登记：`pass` 为本地自动化或真实构建通过，`partial` 为部分链路有证据，`blocked` 为缺少外部条件。合成样本不替代真实微信、真实模型或真人试用。

| 编号 | 对应任务 | 范围 | 状态 | 证据或边界 |
| --- | --- | --- | --- | --- |
| S801 | T83 | 来源入口与远程提示 | pass | 三种入口、虚构样例、远程工作区提示已在导入页；真实微信复制形态 pending |
| S802 | T84 | 粘贴身份校对 | pass | `test_chat_s8_r1.py`：本地发送者候选可确认并进入分析 |
| S803 | T84 | 同昵称与未知发送者 | partial | 本地 key 按会话隔离、无时间行未知；跨会话同名合并规则未实现 |
| S804 | T84/T90 | 身份纠错撤销旧权限 | implemented | 收敛阶段实现显式 binding revision、受影响的引用失效与派生暂停；真实微信身份样本仍 blocked |
| S805 | T84 | 日期默认与时区 | pass | 指定日期默认排除未知，显式勾选可包含；后端按 IANA 半开区间 |
| S806 | T85 | 多用户 scan 配额 | pass | 每账号 2 个、全局 8 个，超额 429，不淘汰他人预览 |
| S807 | T85 | 持久化导入恢复 | partial | 暂存与任务状态落库，支持列表/详情/取消；中断续传与正式提交待补 |
| S808 | T85 | 恶意文件与部分成功 | pass | 沿用 S7 安全解析与逐文件警告 |
| S809 | T85 | 稳定 ID 跨格式去重 | partial | 回复与格式字段已存；跨格式冲突审核未新增 |
| S810 | T85 | 回复目标持久化 | pass | `test_chat_s8_r1.py`：staging 保留 `reply_to`，缺失不伪造 |
| S811 | T85 | 10 万/百万压力 | blocked | 10 万 S7 基线保留；百万压力目标未按本轮重跑 |
| S812 | T86 | 多会话一次授权、共享预算、子任务部分失败 | pass | `test_chat_analysis_jobs_s8.py`：父任务、两个子任务、单次 token 锁定 |
| S813 | T86 | 并发领取与预算 CAS | partial | 父任务与子任务同事务创建、预算分配有测试；双 worker 并发领取未实测 |
| S814 | T86 | 暂停/恢复/超时与凭证失效 | partial | 父任务 pause/resume/cancel 与子任务原凭证校验通过；真实超时/unknown 重试未测 |
| S815 | T86 | 内容变化 fingerprint 拦截 | pass | 会话 revision 与身份修订进入预览指纹，变化需重新预览 |
| S816 | T86 | run-insight 多对多与 revision | partial | 新增 run-insight 关系与 effect 记录；同一 run 多 shard 合并记录，细粒度 shard 效果待补 |
| S817 | T87 | 增量覆盖 | pass | 30 秒处理回执与 incremental 预览跳过已覆盖消息 |
| S818 | T87 | no_candidate 与失败区分 | pass | 覆盖状态含 completed/no_candidate/failed/unknown，测试验证 no_candidate |
| S819 | T88 | 注入/错归属/第三方拒绝 | pass | 沿用 S7 的本人身份与精确引句强校验 |
| S820 | T88 | 多证据汇总与反例 | partial | 本地确定性汇总需 2 条独立原文并标记为 observation；模型驱动语义综合与自动反例召回未实现 |
| S821 | T89 | 历史/当前/否定区分 | partial | 认知层新增 temporal_scope、level；字面相反主题可回看，跨时间语义变化判定未实现 |
| S822 | T89 | 双时间与用途校验 | partial | 确认仍走现有 claim 版本与用途；用户编辑后的语义越界检测未新增 |
| S823 | T89 | 周期快照与 freshness | pass | SQL 窗口直接过滤消息日期，旧周期认知不再受最近 48/50 限制；freshness 含 chat_insights |
| S824 | T90 | 多批来源撤回 | pass | 重叠批次保留共享消息，S7 回归通过 |
| S825 | T90 | 部分证据删除重核 | pass | `test_chat_lifecycle_s8.py`：剩余引用保留、状态 needs_revalidation、任务与覆盖失效 |
| S826 | T90 | 账号清除新增表 | pass | purge 覆盖导入任务、暂存、父任务、覆盖、run-insight 与认知 |
| S827 | T90/T91 | 助手/规划/复盘/导出联动 | partial | 复盘与来源检查接入；needs_revalidation 在助手/规划全链路拦截待专项 E2E |
| S828 | T91 | 认知总览与审核统计 | partial | `/insights/overview` 返回真实状态/证据/会话计数；主题、账号、时间多维筛选未实现 |
| S829 | T92 | 模型评测与等级 | partial | v1 回归与 v2 的 240 独立片段/48 独立留出、可执行 runner、按当前 target 绑定的门禁已建立；真实模型质量评测 blocked |
| S830 | T93 | 快速采集 | partial | Web `/capture` 只保存本次主动输入，远程目标显式提示，无剪贴板监听；Tauri 托盘/快捷键未实现 |
| S831 | T94 | 截图 OCR | partial | 无本地 OCR 依赖时明确 503 且不保存/上传图片；识别、校对与清理流程待依赖 |
| S832 | T95 | 多源 EvidenceRef | partial | 解析 chat-insight/record/claim 并校验 owner 与当前状态；import-item/interview resolver 待补 |
| S833 | T96 | 审核聚合 | partial | `/inbox` 聚合聊天认知、档案候选与来源复核并去重；其他模块审核类型待接入 |
| S834 | T96 | 证据驱动自我探索 | blocked | 现有访谈入口保留，证据主题追问未实现 |
| S835 | 全部 | 迁移与全量兼容 | partial | 单 head `f3a7c9d2e614`，非空 SQLite 旧库升级实测通过；PostgreSQL 并发与回滚仍未实测 |
