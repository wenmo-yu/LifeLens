# M4 实施与 A01–Q08 证据矩阵

基线：M3 最终提交 `a80af43f3cdf59c00b6e88c34882d75081c27a51`（树 `9513977c65c29418edb39d3903400e0d2d13e3cc`）。
权威规范：`开发文档/LifeLens_产品级重构与完整交付总规范.md` §5.5、§10、§12、§14、§16 与里程碑 M4。
状态口径：`pass`=本轮/既有实际执行并有证据；`partial`=代码路径存在但有外部或组合缺口；`blocked`=外部条件不可得；`pending`=尚未实施。禁止用函数存在、collect-only 数量或 mock 冒充真实能力。

## 基线审计

| 契约 | 基线现状 | M4 缺口 |
|---|---|---|
| §5.5 OCR | `ingestion/media.py` 已有 PaddleOCR/ASR 可选提取；`evidence.py` 明示 OCR pending；Web 由通用媒体上传入口使用 | 微信截图页硬编码“待启用”，无能力探测；无本地 OCR 依赖时无法区分“不可用”和“识别失败”；真实中文截图未验证 |
| §5.5 桌面快速采集 | `/capture` 页面存在；Tauri 托盘只有“打开主窗口/退出”，无快捷键 | 缺用户主动托盘入口、可配置快捷键与注册冲突降级 |
| §10 评测 | v2 有 60+ 语义模板族与 split 隔离，Q02 错误 ID 真实扣分；M2 有 synthesis fixtures 与 L3 门禁 | 缺统一可重复的多任务入口与 Q08 性能/资源脚本；真实 L2/L3 报告仍 blocked |
| §12 迁移 | M1/M2/M3 迁移链单 head，已有非空库演练与备份恢复 | M4 需在最终 head 重跑并登记业务统计与回滚边界 |
| §14 J1–J6 | 生产 API 与浏览器旅程已覆盖 J1–J6，登录态 12 项通过 | M4 需复核正常/空态/失败/取消/恢复/权限变化，不重复造测试 |
| §16 用户说明 | README/contracts/CHANGELOG 已有大量历史记录 | 缺一份面向用户的操作说明，明确无模型/OCR/微信直连边界 |

## A 场景证据

| ID | 状态 | 证据与边界 |
|---|---|---|
| A01 | partial | 官方导出与 Codex/Claude/WorkBuddy 适配器有合成结构测试；真实用户导出样本 blocked |
| A02 | partial | JSON/JSONL/CSV/ZIP 可读存档解析与身份校对有测试；真实微信可读存档样本 blocked |
| A03 | pass | 主动粘贴、混合发送者校对、未知身份只归档由既有导入回归覆盖 |
| A04 | pass | 个人记录来源说明随版本保存、修改重核与混合聊天不抽取由既有回归覆盖 |
| A05 | pass | 同名会话/联系人不自动合并由 K01 身份回归覆盖 |
| A06 | pass | 非空 S8/S7 库迁移、旧键映射与重复导入由 M1 迁移演练覆盖 |
| A07 | pass | 持久导入预览、范围变化失效、未知日期策略由 S8/M1 回归覆盖 |
| A08 | pass | 终态清空暂存正文、过期拒绝与恢复安全由 K02/导入任务回归覆盖 |
| A09 | pass | 精确来源删除与同哈希不误伤由 K03 回归覆盖 |
| A10 | pass | 重叠批次与最后来源删除由 K11/批次回归覆盖 |
| A11 | pass | 身份 A→B→A、幂等与覆盖失效由 K04/M2 回归覆盖 |
| A12 | pass | 账号隔离与显式远程目标由权限/导入回归覆盖 |
| A13 | pass（本地口径） | `scripts/performance_benchmark.py` 实测 100k 解析（7.663s、13,048.9 条/s）与 100 万消息容量（94.646s、10,565.6 条/s、峰值 tracemalloc 21,166,362B、batch p95 694.245ms），证据 `q08-performance.json` 与 `q08-capacity-1m.json`；PostgreSQL 大库仍未实测 |
| A14 | partial | `/evidence/capabilities` 探测本地 OCR；`/evidence/ocr-preview` 只内存识别且不落盘，截图页按能力启用并要求人工校对；真实中文截图与 OCR 依赖 blocked |
| A15 | partial | Tauri 托盘「快速采集」打开 `/capture`，不监听剪贴板；全局快捷键需新增插件且本地无 Rust 工具链，实机测试 blocked |

## B/C/D/Q 证据

| ID | 状态 | 证据与边界 |
|---|---|---|
| B01–B11 | pass | M1–M2 的本人/模态/引用/任务/覆盖/并发回归与证据矩阵 |
| B12 | pass（代码门禁） | L2/L3 fail-closed、能力报告绑定；真实模型解锁 blocked |
| C01–C10 | pass | M2 主题、综合、访谈与变化矩阵 |
| D01–D09 | pass | M3 助手、采纳、账本、复盘、依赖矩阵；D10 并发写回见下 |
| D10 | pass（本地口径） | `tests/test_d10_delete_writeback.py` 端到端反例：在途 worker 持有旧 `deletion_epoch`/`input_epoch`，注销 bump DELETION+DELETED_ACCOUNT 后，`save_document` 与 `check_write_scope` 均被 `StaleInput` 阻断，证据正文清除、在途 run 删除；真实多进程并发仍未实测 |
| D11 | pass（既有入口） | 旧 API 委托统一服务、深链接可达由 J1–J6 E2E 覆盖 |
| D12 | pass | 职业/通用 Agent/MCP/周计划回归由全量与 E2E 覆盖 |
| Q01 | pass | `chat_insight_fixtures_v2.jsonl` 60+ 模板族、split 隔离与 `validate_fixtures` |
| Q02 | pass | 错误 message_id/非法 span/注入计为错误并阻断通过，见 `test_intelligence_quality.py` |
| Q03/Q04 | blocked | 无经复核的代表性模型与真实授权样本；合成 runner 不解锁 L2/L3 |
| Q05 | blocked | 无真实模型，无法产出固定预算下的新旧对照与真实成本/延迟 |
| Q06 | pass | Playwright 公开 10 项、登录态 12 项；J1–J6 在生产接口运行 |
| Q07 | partial | `test_migrations.py`、`test_s8_c1_migration.py` 覆盖 SQLite 升级/旧约束删除/非空库；PostgreSQL 真实路径 blocked |
| Q08 | pass（本地口径） | `q08-performance.json`：100k 消息解析 7.663s、13,048.9 条/s、batch p50 457.611ms/p95 504.608ms、峰值 tracemalloc 20,961,773B；10k SQLite 分页 p50 1.375ms/p95 2.201ms |

## 本轮实际交付

| 类别 | 实际内容 | 命令与结果 |
|---|---|---|
| OCR 分级 | `/evidence/capabilities` 探测本地依赖；`/evidence/ocr-preview` 内存识别、不落盘、不外发；微信截图页按能力启用并强制人工校对 | `test_evidence_api.py` 2 项新增 + M4 浏览器断言通过 |
| 桌面入口 | Tauri 托盘「快速采集」打开 `/capture`，不监听剪贴板；页面明确全局快捷键未启用 | Rust 源码改动限于 `tray.rs`；实机快捷键 blocked |
| 评测清单 | `app/evaluation/unified_eval.py` 汇总 v2/synthesis 数据集 hash、split 与能力门禁；真实 L2/L3 保持 blocked | `test_intelligence_quality.py` 3 项通过；`q01-q02-evaluation-manifest.json` |
| 性能 | `scripts/performance_benchmark.py` 100k 消息解析 + 10k SQLite 分页 | `q08-performance.json`，见 Q08 |
| 用户说明 | `docs/user-guide.md` 覆盖导入、身份、分析、访谈、助手、行动、复盘、隐私与外部边界 | 随本轮提交 |
| 全量门禁 | Ruff 全绿；Alembic 单 head `m3a1b2c3d4e5`；后端 839 通过 / 13 跳过、覆盖率 84.54%；前端 18 单测、lint、生产构建通过 | Playwright 公开 11 项、登录态 13 项全部通过；远端运行 `48730638725`，聚合检查 `LifeLens required checks` = success（含 E2E、backend/frontend-quality、docker-smoke 与 Windows jobs） |

收尾补强（同一分支后续提交 `ed62390c1f929667bc251234c4efed9c6e0c0368`，树 `0a49d00b6eb7e16efd256784cf397576c6c2d1c3`）：D10 端到端反例 `test_d10_delete_writeback.py` 通过；100 万消息容量 `q08-capacity-1m.json` 实测 94.646s、10,565.6 条/s、峰值 tracemalloc 21,166,362B、batch p95 694.245ms；A13/D10 按本地口径升级 pass；修复 J4 浏览器用例重复陈述去重的脆弱断言。后端 840 通过/13 跳过、覆盖率 84.52%；Playwright 公开 11 项、登录态 13 项通过；普通推送 502 后经 Git Data API 精确同步同 SHA。远端运行 `48735884006`，聚合检查 `LifeLens required checks` = success（含 E2E、backend/frontend-quality、docker-smoke 与 Windows jobs）。

真实模型质量、真实来源样本、PostgreSQL 大库、实机桌面与真实多进程并发仍按证据登记，不以合成测试冒充通过。
