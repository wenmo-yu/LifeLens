# AI 聊天历史导入格式证据（M1-a）

用途：记录 `personal_import` 新增的三种 AI 工具适配器的格式依据。样本均为合成数据，结构对齐本机观察到的真实文件字段；不保存任何真实私人正文。

## 支持矩阵

| 来源 | 文件形态 | 探测特征 | 角色来源 | 分支/时间 |
|---|---|---|---|---|
| ChatGPT 官方导出 | `conversations.json` 或 ZIP | 顶层 `conversations[]`，每项含 `mapping` | `message.author.role`，主分支按 `current_node` 回溯 | `create_time` |
| Codex CLI | `rollout-*.jsonl` | 行 `type=session_meta` / `response_item` | `payload.role`（仅 user/assistant，developer/system 丢弃），`payload.content[].text` | 顶层 `timestamp`，`session_id` |
| Claude Code | `*.jsonl` | 行 `type=user/assistant` 且含 `message` 对象 | `message.role`，`message.content` 文本块 | `timestamp`，`sessionId` |
| WorkBuddy | `*.jsonl` | 行 `type=message` 且 `role=user/assistant` | `role`，`content[].text` | `timestamp`，`sessionId` |
| 通用消息 | `*.json` | 消息数组或 `{messages:[]}` | `role`/`author` | `create_time`/`timestamp` |
| Markdown | `*.md` | `角色: 正文` 行 | 标签映射 | 无 |

## 本机真实结构核对（2026-12-09）

- Codex：`~/.codex/sessions/2026/**/rollout-*.jsonl` 实测存在。行结构 `timestamp / ordinal / type / payload`；`session_meta.payload` 含 `session_id`；`response_item.payload` 含 `type=message, role, content`；user 用 `input_text`，assistant 用 `output_text`，均为 `{type, text}`。`developer` 为系统指令，适配器明确丢弃。
- WorkBuddy：`~/.workbuddy/projects/<project>/<session>.jsonl` 实测存在。行结构含 `type=message, role, content, sessionId, timestamp, id`；`content` 为 `[{type:input_text, text}]`。部分历史会话的 jsonl 为空（正文已清理或存于别处），此类文件解析出 0 条消息，属正常空态。
- Claude Code：本机未安装，无真实样本。格式依据 Claude Code 公开 transcript 约定（`type`、`message.content`、`sessionId`、`timestamp`）；标记为「依据公开格式、待真实样本校准」，不冒充已用真实数据验证。

## 边界

- 不自动登录、不索取账号密码、不读取加密备份，仅解析用户主动提供的可读文件。
- 凭据脱敏（`sk-*` / Bearer / 长十六进制）在 `_message()` 统一执行，对所有适配器生效。
- 单次导入沿用 20 MB / 50 MB ZIP / 10k 消息上限；超大会话（如数百 MB 的 WorkBuddy 单文件）当前会被大小上限拒绝，需在 M4 提供本地拆分指引，不静默截断。
- 第三方消息、AI 回答、系统指令只作为上下文，不会被当作本人自述（由后续统一 Gate 保证）。
