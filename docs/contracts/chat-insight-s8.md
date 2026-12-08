# S8 聊天归档与深度认知契约

S8 在 [S7 契约](chat-archive-s7.md) 上扩展，不替代原有聊天库、模型网关或权限运行时。所有新增入口仍按账号、当前用途和来源有效性检查。

## 来源与身份

- 粘贴文本按 `[日期 时间] 显示名: 正文` 生成会话内 `local:` 发送者候选；显示名不是平台身份，未核对只归档。
- 指定日期后默认排除日期未知消息，用户可显式包含；时区按工作区 IANA 规则计算半开区间。
- 导入任务把解析结果保存到账号隔离的暂存表，状态可查询、可取消；旧内存预览按账号 2 个、全局 8 个限额，超额返回 429，不淘汰其他账号。
- 稳定消息 ID、回复目标、格式与版本随消息保存；缺失回复目标保持未知，不伪造关联。

## 分析与覆盖

- `AnalysisJobSelection` 支持多选会话、时间范围、模式（quick/incremental/full）和共享预算。父任务只调用一次模型授权，子任务共享 token，分配之和不超过总预算。
- 覆盖回执以消息内容、身份版本、策略版本、模型身份和上下文指纹为唯一键；状态为 completed/no_candidate/failed/unknown/stale。no_candidate 表示处理完毕，不表示识别成功。
- run-insight 关系记录 created/evidence_added/reused、认知版本和待复核状态；同一 run 内对同一认知只保留一个关系，效果取最强事件。

## 认知与生命周期

- 认知区分 self_report/observation/hypothesis，带 topic_key、temporal_scope、scene_scope、evidence_revision 和 counter_evidence_count。
- 多证据汇总只按显式主题的本地确定性归并进行，要求至少两条独立本人原文，输出为待审核 observation，不自动写入档案。
- 证据失效时只删除失效引用：没有剩余支持则撤回认知与派生；有剩余支持则进入 needs_revalidation，暂停档案、助手、规划和导出使用，等待用户重新确认。
- 周期复盘在 SQL 中按消息自然日窗口关联认知与引用，不再受最近 48 条认知或每条 50 条日期限制；freshness 纳入认知与证据版本。
- 账号清除覆盖导入任务、暂存、父任务、覆盖、run-insight、认知与引用。

## 新入口

- `GET /personal/insights/overview`、`GET /personal/insights/synthesis`、`POST /personal/insights/topics/{topic}/synthesize`
- `GET /personal/evidence/resolve?ref=...`：只读解析 `chat-insight:`、`record:`、`claim:` 等来源，拒绝其他账号与失效版本。
- `GET /personal/inbox`、`GET /personal/inbox/counts`：仅聚合已有审核项，具体操作仍由原领域服务完成。
- `GET /personal/model-capabilities`：模型能力等级由已复核报告决定；仅有连接不等于证据提取或语义综合能力可用。
- `POST /personal/conversations/ocr/scan`：缺少本地 OCR 依赖时返回 503，不保存或上传图片。

## 统一收敛后的替代规则

- 正式导入以持久 `ChatImportJob` 为唯一入口；旧 scan/preview/imports 仅为兼容适配。暂存不直接参与分析，只有一次事务发布的 batch 可用。
- 账号、会话、原始发送者标识和本人确认分层；昵称不跨会话认证，身份纠错产生修订并立即传播失效。
- `ChatAnalysisAttempt` 是调用事实；执行、审核、预算是三个独立投影。覆盖键绑定内容、身份、策略、模型与完整上下文，失败重试可更新当前状态但不改写历史。
- 类型化 `EvidenceRef` 与用途 gate 是所有业务消费者的唯一入口；派生依赖图负责失效传播，旧 `targets` JSON 仅作历史记录。
- 综合输出保留精确非空引句、角色、来源版本和独立场景；本地汇总不等同语义综合，不自动写档案。
- `v1` 评测集仅作回归；`v2` 按语义模板族独立留出。能力等级绑定当前模型与 pipeline 指纹，配置变化即失效。

## 不支持

- 不自动读取微信、监听剪贴板、抓取屏幕或绕过加密。
- 不把第三方原话、转发、引用、假设、提示注入写成本人事实。
- 不把合成评测、mock 测试或 CI 通过当作真实模型语义质量。
