# ADR 0033：在 AppContainer 内执行 MCP 工具

- 状态：Accepted（协议层与容器内真实调用均已实测）
- 日期：2026-11-29
- 相关：ADR 0022（准入层）、ADR 0029（隔离矩阵）、ADR 0031（容器内 CLI）；`backend/app/runtime/agent/mcp_client.py`、`mcp_execution.py`；`docs/evidence/mcp-sandbox-e2e.json`

当前普通会话可由受信网关获取同工作区已启用的只读工具。网关把模型工具名绑定到配置指纹，并在调用时再次核对准入。进程启动、握手与调用共用配置中的超时预算。 [桌面与持久 Agent](../desktop-and-agent.md)

## 问题

ADR 0022 把 MCP 的准入做成了默认 deny，但准入通过后仍返回 `execution_unavailable`。要判断"高风险工具能否开放"，必须证明外部 MCP server 的代码不在可信进程里运行，并且调用结果能安全回到网关。

## 决定

**1. 执行只有一条路径：容器内 stdio。** `mcp_execution.execute()` 先走 ADR 0022 的 `admit()`（已启用、未撤销、配置指纹匹配、命名空间/白名单/scope 均正确），再用 `sandbox.popen()` 启动 connector 登记的 server。没有主机侧 `create_subprocess_exec` 回退；`sandbox.supported()` 为假或暂存运行时缺失时返回 `sandbox_unavailable`，绝不降级执行。

**2. 启动配置是审核对象的一部分。** connector 新增 `launch_command`/`launch_cwd`（可选）。`config_digest` 现在覆盖命名空间、工具白名单、scope、命令和工作目录——换 binary 或换 cwd 都会让旧指纹失效。没有 launch spec 的记录仍可准入，但返回 `execution_unavailable`，保留旧数据创建时的 fail-closed 语义。注册时校验：1–32 个非空参数、无控制字符、cwd 不超过 512 字符；`launch_cwd` 不能脱离 `launch_command` 单独存在。

**3. 客户端刻意做小。** `StdioMcpClient` 只实现 `initialize`、`tools/list`、`tools/call` 与 `notifications/initialized`；忽略服务器主动请求和通知，不实现 sampling/roots。每次调用新建进程，结束后 `terminate()` + `wait(10s)` + `close()`；单帧上限 64 KiB，文本结果上限 20k 字符、50 个内容块，非文本块计数后丢弃，避免把 base64 塞进模型上下文。

**4. 环境是白名单，不是继承。** `sandbox.popen()` 只给子进程最小 Windows 变量加 `PYTHONUNBUFFERED`；API key 和 capability 令牌留在可信网关，不进容器。网络策略沿用 ADR 0029：外网/注册表/UNC/宿主文件全拒，loopback 仅用于 CLI 调可信网关。

**5. 错误是可判定的返回值。** 超时 → `tool_timeout`；协议/帧错误 → `tool_protocol_error`；进程启动或 I/O 失败 → `tool_failed`；server 报 `isError` → `tool_error`；成功才返回 `ok` 与规整后的 `result`。网关把 `result` 原样透给 CLI，`ok: false` 时没有伪造内容。

## 验证

- `tests/test_mcp_client.py`（10 项）：握手、工具列表、文本回传、工具错误、慢工具超时、超大结果截断、非法帧、进程提前关闭。
- `tests/test_agent_mcp_execution.py`：无 launch spec 的 fail-closed、无沙箱拒绝、成功结果透传、四类失败映射、`tool_error` 不算成功、旧指纹拒绝、网关把结果返回 CLI。
- `tests/test_agent_mcp_connector.py`：启动配置校验、命令/cwd 都进入指纹、非法参数拒绝。
- **真实容器内调用**：`tools/mcp_sandbox_e2e.py --confirm` 刷新 app 快照，在 AppContainer 内以暂存 Python 启动 fixture MCP server，完成 `initialize` + `tools/call`；`fixture.echo` 返回 `hello from the container`，`fixture.boom` 返回 `tool_error`，旧指纹返回 `config_digest_mismatch`。证据见 `docs/evidence/mcp-sandbox-e2e.json`。
- 全量门禁：487 passed / 5 skipped，覆盖率 80.22%。

## 未验证（必须明说）

- 接的是仓库内的 fixture server，不是真实第三方 MCP server；真实 server 的协议差异、版本协商与鉴权仍未验证。
- 没有实现 sampling/roots 和服务器主动请求；按设计忽略，不声称完整 MCP 客户端。
- 网络 policy 仍由 AppContainer 的粗粒度隔离提供，没有做"按 server 配置审核"的逐连接白名单。
- 没有在真实供应商/真实用户任务中验证工具语义与计费；与 ADR 0026 的传输层结论一致。

## 回滚

`connector.launch_command = NULL`（或删掉该列并回到 ADR 0022 状态）即可让所有已准入工具回到 `execution_unavailable`；`AGENT_SANDBOX=off` 不会让 MCP 执行退到主机进程，因为执行路径没有 unsandboxed 分支。
