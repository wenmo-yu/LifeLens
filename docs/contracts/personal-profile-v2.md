# S2 个人档案与受控上下文契约（v2）

2026-12-02 · 适用于 `stage/s2-platform-compatibility` 上的 S2 正式工作包

本契约细化工作区开发文档中的蓝图 §6.2a–6.4b 与实施计划 §5 S2。数据库仍是唯一事实源；个人说明书、上下文包和索引都是派生视图，不能反向写入事实。

## 所有权与写入口

| 语义 | 权威所有者 | 本阶段写入口 |
| --- | --- | --- |
| 手动记录原文与事件日 | PersonalRecord | `POST /api/v1/personal/records`（S1，不变） |
| 导入原文与消息 | PersonalImportBatch / PersonalImportMessage | `POST /api/v1/personal/imports` |
| 非履历个人陈述、偏好与反思 | PersonalClaim / PersonalClaimVersion | `POST /api/v1/personal/profile/claims` 与 `/{id}/decision` |
| 周容量、目标、行动与实际投入 | PersonalWeek | S1 入口，不变 |
| 继承履历与职业产物 | 继承档案服务 | 只读引用，不复制成第二份可编辑事实 |

`subject_key` 由服务内注册表约束基数：`self_report.current_focus` 与 `preferences.learning_method` 为单值，`self_report.import`、`reflection.note` 与 `custom.*` 为多值。未登记的键返回 409。所有写请求按用户隔离，确认和撤回都带版本校验，写入使用 `Idempotency-Key` 实现幂等。

## 时间与审核语义

- `valid_from` / `valid_to` 表示现实中的生效区间；`known_from` / `known_to` 表示系统何时知道该版本。二者独立返回，不用 `recorded_at` 代替。
- 候选状态为 `proposed`，用户确认后生成新的 `confirmed` 版本，拒绝生成 `rejected` 版本；旧版本的 `known_to` 被关闭，内容不原地改写。
- 单值键被新生效值替换时，若旧值先于新 `valid_from` 生效，会额外生成一个“现在对过去区间的认识”版本，保留 `valid_to` 边界。这样 `valid_at=历史时点, known_at=现在` 与 `valid_at=历史时点, known_at=历史时点` 返回不同且可复现的结果。
- 生效日期未知的已确认自述只进入“当前自述/起始未知”集合；带 `valid_at` 的精确历史查询不会把它当成从某年起有效。
- 已确认假设或反思不会因为审核通过而自动升级为客观事实；类型保持原值。

## 只读查询

| 端点 | 返回 |
| --- | --- |
| `GET /personal/profile/claims` | 当前陈述与候选；可传 `valid_at`、`known_at`。传 `valid_at` 时排除起始未知陈述 |
| `GET /personal/profile/claims/{id}` | 单条陈述与指定版本 |
| `GET /personal/profile/spec` | 个人说明书：已确认当前陈述、起始未知集合与来源计数 |
| `GET /personal/profile/context?purpose=self\|planning\|export` | 受控上下文：当前有效陈述、策略版本、清单与排除计数 |

`planning` 用途只返回 `personal` 范围；`self` 与 `export` 可返回已授权的 `sensitive` 内容。候选、拒绝、历史区间和未授权隐私范围的陈述不会进入上下文；清单只记录引用的 ID，不复制私密原文。

## 导入、隔离与撤回

- 支持 ChatGPT `conversations.json`（`mapping` / `parent` / `children` / `current_node`）、通用 JSON 消息数组和角色行 Markdown；ZIP 先校验路径穿越、符号链接、条目数和总解压体积，再读取其中的 JSON。
- 解析完全在本地，不执行导入内容，不调用模型。明显凭据模式在保存前遮罩，预览不返回原文密钥。助手、系统和工具消息只作背景，只有用户可见主分支消息生成候选。
- 消息身份来自来源 `message_id`；缺 ID 时按会话、父节点、角色和归一化内容哈希生成。相同身份与内容版本的重导复用记录，不重复生成候选。
- 撤回批次会删除消息、相关陈述及版本，立即阻断派生内容读取，并递增输入与删除代际。账户注销的导出与清理包含上述表。

## 本阶段边界

- 未接入真实、脱敏且获授权的 ChatGPT 导出样例；格式适配已用合成样例验证，真实样本校准仍是正式模型质量验收的前置条件。
- 可恢复访谈已在 S5 收尾中以独立草稿会话开放：问题可跳过，会话可暂停和恢复，答案不自动成为事实；受控模型提取与向量召回仍未启用，因此不声称模型路径或自托管 PostgreSQL/Qdrant 已验收。
- Web 端个人记录、每周计划、导入、档案、目标计划、复盘、导出和可恢复访谈入口已接通账号授权；两端共享同一构建与业务契约，正式自托管端到端仍待验证。
