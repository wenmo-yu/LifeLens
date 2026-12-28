# LifeLens 版本化契约

本目录保存跨进程、跨端与跨版本的机器可读契约，涵盖个人工作台记录、公开 HTTP API、Runtime JSONL、桌面 daemon 控制面与 Agent 运行时协议。兼容性以契约文件与对应版本为准。

| 契约 | 版本 | 用途 |
| --- | --- | --- |
| [personal-record-v1.schema.json](personal-record-v1.schema.json) | Personal Record v1 | 手写记录条目的输出契约 |
| [`openapi-v0.4.0.json`](openapi-v0.4.0.json) | OpenAPI 3.1.0 / API 0.4.0 | 从 FastAPI 应用导出的 API 快照 |
| [`api-baseline-v0.4.0.json`](api-baseline-v0.4.0.json) | baseline schema 1 | 路径、方法、operationId、标签与兼容规则清单 |
| [`runtime-jsonl-v1.schema.json`](runtime-jsonl-v1.schema.json) | Runtime JSONL v1 | Scheduler ↔ CLI 的双向 RPC 帧契约 |
| [`runtime-jsonl-v1.examples.jsonl`](runtime-jsonl-v1.examples.jsonl) | Runtime JSONL v1 | request、response、event 样例 |
| [`runtime-jsonl-v1.methods.json`](runtime-jsonl-v1.methods.json) | Runtime JSONL v1 | 方法注册表、方向与 ID 空间、错误码与可重试位 |
| [`daemon-control-v1.json`](daemon-control-v1.json) | Daemon Control v1 | 本机管道控制面：握手、命令、错误码与 ACL 要求 |
| [`agent-runtime-v1.json`](agent-runtime-v1.json) | Agent Runtime v1 | 会话/Run 事件、ACK→settled→committed、capability、池状态、工具账本与错误码 |
| [`agent-api-additions-v1.json`](agent-api-additions-v1.json) | API additions v1 | 公开 Agent 路径增量；对 v0.4.0 只增不改 |
| [`agent-multi-v1.json`](agent-multi-v1.json) | Agent Multi v1 | 任务树、角色工具范围、结果投影与团队邮箱去重 |
| [`agent-schedule-v1.json`](agent-schedule-v1.json) | Agent Schedule v1 | 持久计划、occurrence 幂等、错过策略与授权约束 |
| [`agent-role-v1.json`](agent-role-v1.json) | Agent Role v1 | 持久角色、配置版本快照、工具收窄与防提权约束 |
| [`agent-inbox-v1.json`](agent-inbox-v1.json) | Agent Inbox v1 | 应用内通知派生、已读回执与用户隔离任务搜索 |
| [`agent-mcp-connector-v1.json`](agent-mcp-connector-v1.json) | Agent MCP Connector v1 | MCP 受控接入：默认禁用、命名空间、配置指纹、默认 deny 与 fail-closed 执行接线 |
| [`agent-wake-v1.json`](agent-wake-v1.json) | Agent Wake v1 | 停机/睡眠窗口对账：启动时自动对账、错过策略复用与只读报告 |
| [`agent-file-broker-v1.json`](agent-file-broker-v1.json) | Agent File Broker v1 | 工作区文件读写、路径白名单、审批与原子写入约束 |

Runtime JSONL 是 LifeLens 自定义协议：不兼容 ACP，不使用 Pi 的事件名、方法名或会话结构，也不把 JSONL 日志当作业务事实来源。调度器到 CLI 的请求 ID 使用 `s-<n>`，CLI 到调度器的网关请求 ID 使用 `c-<n>`，两个方向各自递增；响应与流式回执回显对应请求的完整 ID。

## 兼容规则

1. 现有 API method/path、必填请求字段、成功状态码和 Run SSE 游标语义只可新增兼容字段，不可静默改变。
2. 破坏性 API 变化必须先提升 API 版本并更新本目录快照；前端和桌面端不根据未发布的接口先行开发。
3. Runtime 帧采用 `v` 字段版本化。v1 冻结帧 envelope、请求/响应关联、事件字段与方法注册表（见 `runtime-jsonl-v1.methods.json`）。
4. 请求 ACK 只表示接收，`settled` 表示 CLI 产生结果，只有业务库事务提交后的 `committed` 才是 UI 最终成功。

## 重新生成 API 快照

在 `backend/` 下激活已安装依赖的 Python 环境：

```bash
python - <<'PY'
import json
from pathlib import Path
from app.main import app
schema = app.openapi()
Path("../contracts/openapi-v0.4.0.json").write_text(
    json.dumps(schema, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
    encoding="utf-8",
)
PY
```

重新生成后必须核对 API 基线清单；不要只覆盖文件而不解释差异。
