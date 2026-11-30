# Windows 桌面与持久 Agent

网页和桌面共享 Next.js 工作台。Windows 预览可以使用自带的本机服务，或在「设置」连接启用了鉴权的 HTTPS 服务。网页与连接同一服务器的客户端可使用同一个账号和历史。Windows 桌面还负责本机进程监督、托盘、开机自启和系统通知。

| 需求 | 入口 | 能看到什么 |
| --- | --- | --- |
| 在 Windows 安装预览或运行源码 | [桌面安装与源码指南](../desktop/README.md) | Tauri 窗口、本机私有工作区、模型设置及日志 |
| 在浏览器运行 Agent | [启动持久 Agent](api-and-configuration.md#启动持久-agent) | 会话、审批、事件、运行时心跳与计划 |
| 查看路径和权限 | [系统架构](architecture.md) · [API 与配置](api-and-configuration.md) | API、Worker、scheduler、CLI 与模型网关的边界 |

## 从消息到一次 Run

1. 在 `/agent` 选择会话后提交消息。API 核对 scheduler 心跳，将用户输入保存在待领取的 Run 中。重复请求使用同一个 `Idempotency-Key` 时返回原 Run。
2. Scheduler 领取 Run 时将输入追加到会话，再把截至本轮输入的最新历史交给 Python CLI。CLI 用 JSONL 回传 ACK 和增量事件，模型与工具请求走 FastAPI 内部网关。
3. 内置写工具如 `save_career_note` 需要用户审批。等待审批时会话仍保留这一轮。批准后，CLI 从检查点继续执行本轮工具，账本记录已批准写入的结果。
4. 工作台从 SSE 读取生成中的文字和步骤，用最后一条序号重连。重新打开会话可从历史任务继续看。终态以 `GET /api/v1/runs/{run_id}` 为准。

模型可用 `delegate_experts` 委派最多三个专家。父 Run 保存工具断点，让出调度槽位，随后用各专家独立会话的结果和邮箱摘要继续。专家使用分配的预算和受限工具。取消父 Run 会传播到相关子任务。

工作台审批预览显示完整的拟写入内容。文件覆盖还绑定读取时的版本。证据卡可以打开当前账号仍有权访问的原文与来源。标记为逐字引用的片段经过原文核对，建议与结论仍由使用者判断。

计划以数据库保存下次时间和错过策略，角色配置按 Run 固定版本。工作台展示计划状态、待处理通知及搜索结果。创建和绑定角色、计划可从 [API 参考](api-and-configuration.md#启动持久-agent)找到入口。

## 外部 MCP 工具

CareerLens 可以通过 [MCP 服务](integrations-and-security.md#mcp-暴露什么)向外部客户端提供业务工具。Windows Agent 还支持消费已审核的 stdio MCP 工具。

- 在受信本机注册连接器、允许工具名、启动参数和工作目录。只有显式启用并带启动配置的只读连接器才会出现在同用户、同工作区的普通会话里。
- 网关将工具映射为模型可接受的名称，并在调用前检查连接器状态、权限和审核指纹。角色会话按自己的工具清单运行。
- 调用仅通过 AppContainer 启动 stdio 进程。握手和执行共享 `AGENT_MCP_TIMEOUT_SECONDS`，结果截断为有界的文本，并在结束后回收子进程。
- 模型需要支持工具调用。参数以目标工具文档为准。默认 Demo 便于体验本地会话与内置工具。

配置步骤与错误码见[外部 MCP 配置](api-and-configuration.md#agent-调用外部-mcp)。已有验收用项目自带样例验证进程隔离与执行路径。实际部署请再核对目标服务器的权限、参数和兼容性。 [AppContainer 说明](adr/0033-mcp-execution-in-appcontainer.md)

## 本地运维

| 情况 | 从哪里看 |
| --- | --- |
| 窗口已经打开，API 仍在启动 | 检查 `http://127.0.0.1:8123/health/ready`，确认端口未被其他进程占用。 |
| 发送键不可用 | 看 `/agent` 的调度器心跳，核对 API 和 scheduler 使用同一个数据库且启用了 Agent。 |
| 关闭窗口后任务仍在处理 | 从托盘重新打开。需要退出时用托盘菜单，应用会回收它启动的后台进程。 |
| 要备份数据库 | 用[备份命令](api-and-configuration.md#启动持久-agent)生成一致性快照并校验，再单独保管文件。 |
| 要确认自启 | 在 `/settings` 核对当前可执行文件的路径与开关状态。系统睡眠期间的任务由计划错过策略在恢复后对账。 |
