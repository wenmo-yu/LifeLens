# 可读聊天存档与认知审核

在资料中心打开「导入微信聊天」。可上传 UTF-8 文件、目录中的可读文件或受限 ZIP，也可主动粘贴聊天文字。直接连接微信客户端和官方备份恢复属于微信侧功能。可读存档的覆盖范围取决于来源。

## 格式

- ChatLab JSON 或 JSONL，协议 0.0.1 和 0.0.2。参与者通过 `platformId` 和消息的 `sender` 对应；平台消息 ID 与回复关系使用原字段。[格式规范](https://github.com/ChatLab/ChatLab/blob/main/docs/cn/standard/chatlab-format.md)
- LifeLens JSONL 以 `type: manifest` 和 `schema: lifelens-conversation-v1` 开始。之后声明 `participant` 和 `conversation`，再写 `message`。消息使用 `conversation_id`、`sender_id`、`occurred_at`、`message_type`、`text` 和可选 `id`。文件中的本人标记仅供来源说明。
- CSV 必须有 `conversation_id`、`text`。可额外提供 `title`、`kind`、`sender_id`、`sender_name`、`occurred_at`、`message_type`、`message_id`、`reply_to`。日期可用 ISO 8601。缺失与夏令时歧义标记为日期未知。
- TXT、MD 和粘贴内容可仅归档。识别 `[日期 时间] 发送者: 正文` 显示文本时间与标签。正文无法可靠辨认发送者时保持身份未知。ZIP 内最多 50 个条目，展开体积上限 48 MiB。

## 授权和撤回

用户明确核对本人标识及群聊、日期、类型范围，再预览提交。预览短期存放在 API 进程内，重启或过期后重新扫描。仅选中记录进入数据库。无稳定消息 ID 时只对同文件同一位置做自动去重。稳定 ID 内容冲突时显示冲突并保留已有内容。

归档和模型授权是独立操作。分析按人、会话修订、目标模型、版本、原授权凭证及令牌预算绑定，默认仅使用本人文字，排除明确标记的引用及转发，并遮盖链接、邮箱和电话号码样式。分析任务使用窗口关闭后仍可查询的持久状态。预览中的令牌预留估算与模型实际报告用量分别展示，实际费用缺少回执时显示未知。

模型返回分类和原文引用后进入待审核。所有引用均检查消息范围、本人身份、精确文本和遮盖范围。已审条目通过既有双时间档案服务保存并按允许用途可用。具有规划用途的目标意向可经再次确认创建目标草稿，经历可以显式保存为职业项目。认知审核支持回看同一主题下的字面相反偏好。撤回批次后，有其他批次支持的同一逻辑消息仍有效。失去依据的认知与其派生档案条目撤回，相关分析授权失效。已发送至模型服务或已下载的资料由对应持有方管理。

API 位于 `/api/v1/personal/conversations`、`/api/v1/personal/analysis` 和 `/api/v1/personal/insights`。用户身份、私有响应缓存和档案用途授权沿用个人工作区。旧 ChatGPT 导入继续使用原入口。
