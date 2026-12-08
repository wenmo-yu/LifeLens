# S8 统一架构收敛矩阵

基线：`stage/s8-deep-insights` / `f0dec30becd458a61aa8fa043f0444136f35ea4f`，迁移 head `c7e2f5a91b34`。
规范：`开发文档/LifeLens_S8_统一架构收敛与跨模块整改总规范.md`（已保存到项目本地）。
本矩阵把 D01–D27、V01–V06 绑定到真实代码改动和 X01–X48 反例；状态只在可运行证据存在时改变。

## 工作包与不变量

| 工作包 | 覆盖不变量 | 主要权威 |
| --- | --- | --- |
| C0 统一证据/依赖 | I01/I03/I05/I06/I08/I09/I17/I18 | `personal_evidence_policy.py`、`personal_dependency.py` |
| A 导入与身份 | I01–I07/I11/I17 | `ChatImportJob` + staging + 发布屏障 |
| B 任务/预算/覆盖 | I07/I10–I14/I18/I19 | `ChatAnalysisAttempt` + 单一预算账本 + 完整 coverage 键 |
| C1 生命周期 | I08/I15/I16/I17/I18 | 同一 Claim 实体、双时间、依赖失效 |
| D 综合 | I09/I14/I15/I19 | 精确 span/role、支持与反例、能力门禁 |
| E 产品 | I20 | 总览/Inbox/分析中心/跨页选择 |
| F 评测 | I19 | 独立留出集 + 绑定当前 target 的报告 |
| G 外部条件 | I20 | 微信/OCR/Tauri 按证据登记 |
| H1 迁移 | I01–I20 | 单 head 迁移 + 组合反例 |

## D/V → 解决位置 → 组合验收

| ID | 解决位置 | X | 状态 |
| --- | --- | --- | --- |
| D01 | `chat_archive.create_import_job` 拆分正式 preview/commit；前端向导迁移 | X01/02/05 | implemented |
| D02 | 分块 manifest + 有界 staging；发布屏障 | X04/05/06 | implemented |
| D03 | staging `(job_id, session_key, source_key)` + 冲突报告 | X03/07 | implemented |
| D04 | source hash 绑定 zone/title/parser/顺序；过期清理 | X05/08 | implemented |
| D05 | `ChatSourceAccount`/`ChatParticipantBinding`、identity preview/confirm | X09/10/11 | implemented |
| D06 | `/capture` 类型分流 + `source_note` | X12 | implemented |
| D07 | `coverage_identity` 完整键 + 读写同键 | X13 | implemented |
| D08 | attempt receipt + 当前 coverage 投影更新 | X14/15 | implemented |
| D09 | 先统计后均衡分配，零分配会话保留 | X16 | implemented |
| D10 | 所有 JobSession 保留，真实计数 | X16/17 | implemented |
| D11 | `control_job` 按可执行集合分动作 | X17/18/19 | implemented |
| D12 | attempt lease/fence + 公平领取 | X18/20 | implemented |
| D13 | `_finish` 按 RunInsight 当前关系 | X21 | implemented |
| D14 | 精确 span/role、支持反例分组、独立片段 | X22/23/24 | partial |
| D15 | 综合身份状态分流 + 用户友好主题列表 | X24/34 | partial |
| D16 | 证据时间/角色/版本与 `evidence()` 字段 | X25/26 | implemented |
| D17 | 同一 Claim 实体修订 + 双时间/statement hash | X26/27/28 | implemented |
| D18 | 失效先于 Insight 循环、硬删清理、派生依赖 | X15/29/30/31 | implemented |
| D19 | 类型化 EvidenceRef + 精确引用 + 正确字段 | X32/33 | implemented |
| D20 | Inbox 精确分页/计数/孤儿 Claim | X34/35 | implemented |
| D21 | 复盘先过滤后取摘要 + 版本化快照 | X30/36 | partial |
| D22 | `_validate_sources`/`decide_claim` 统一 gate | X27/30/33 | implemented |
| D23 | 当前 target 绑定的能力门禁覆盖所有入口 | X37/38/39 | implemented |
| D24 | v2 独立语义模板留出 | X37 | implemented |
| D25 | 个人导入重叠批次多来源关联 | X40 | implemented |
| D26 | import-item/interview resolver + 导出整合 | X40/41/42 | implemented |
| D27 | 分析中心父任务 UI、采集与 OCR 降级 | X12/17/43/44/45 | partial |
| V01 | 双 worker 领取/预算竞态验证 | X19/20 | partial |
| V02 | 无关追加不扩大固定授权 | X10/13/19 | implemented |
| V03 | 聊天派生规划/职业/复盘失效传播 | X29/30/31 | partial |
| V04 | 非空 S7/S8 数据迁移 | X46/47 | implemented |
| V05 | 删除/取消与在途调用竞态 | X19/31/42 | partial |
| V06 | 真实微信/OCR/模型样本 | X38/43/45 | blocked（外部条件） |

## 复核收尾 C1–C5（基于 a7fb6de 的源码审查）

| 收尾项 | 复核指出的问题 | 本轮修复 | 反例 | 状态 |
| --- | --- | --- | --- | --- |
| C1 | 旧 `(job_id, source_key)` 唯一约束未删；旧键/账号未回填导致重导重复 | 新迁移 `a9d4e1f7c352` 显式重建表删除旧约束；发布时认领旧会话并回填 account/source_generation，按旧消息键复用 | `test_s8_c1_migration.py`（3 项） | implemented |
| C2 | 导入缺 `include_groups`/`kinds`、只看第一页、改范围未清预览；暂存正文残留 | `ImportSelection` 补字段并在预览/提交共用 `_in_scope`；前端分页拉全+群聊确认+类型筛选+改范围清预览；发布/删除/过期清暂存正文 | `test_s8_c2_import_delete.py`（3 项） | implemented |
| C3 | 助手/规划/复盘未接入统一 gate；project 未注册派生依赖；旧版本失效边永久阻止新版本 | `selected_claims` 与 Evidence Policy 接入 dependency 并按版本判定；`active(child_version=)` 按当前版本；`project` 注册 adopted_target | `test_s8_c3_unified_gate.py`（2 项） | implemented |
| C4 | 身份纠错只失效新发送者；授权查 revision 非身份版本；覆盖只比内容哈希 | 纠错失效旧本人+新本人两端；selection 写入并校验 identity_revision/source_generation；`_covered_ids` 比较身份/代次 | `test_s8_c4_version_consistency.py`（3 项） | implemented |
| C5 | `endpoint`/`base_url` 指纹不一致；L2/L3 未进运行门禁；评测指标恒 0；capture 未传来源 | 端点指纹归一并在 authorize/authorize_job 加 `require_capability`；runner 计算 precision/recall/f1/越权；v2 数据集正文去重；source_note 全链路 | `test_s8_c5_capability.py`（3 项） | implemented |

说明：C5 的 L3 语义综合指标仍为初始化值，因该能力本就未实现，不冒充评测通过；运行门禁对无报告的受限 L1 试验放行，仅在报告存在且绑定当前模型但等级未通过时阻断。

## 外部条件（不冒充 pass）

- X38 代表性模型真实质量：本机小模型未达质量门禁；无经复核的报告。
- X43 真实微信客户端复制/导出：无脱敏真实样本。
- X44 Tauri 托盘/快捷键：无安装包与实机环境。
- X45 实际 OCR：无已审计离线中文引擎与模型文件。

每项需写清「代码未完成」或「代码完整但条件未验收」，不允许把 503/合成数据当成功。
