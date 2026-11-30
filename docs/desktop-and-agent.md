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
3. 内置写工具如 `save_career_note` 需要用户审批。批准只对指定的审批 ID、这次工具调用及其参数生效。取消或过期会清理待批记录。文件写入遇到结果不确定的中断时，账本标记为需人工核对。
4. 工作台从 SSE 读取生成中的文字和步骤，用最后一条序号重连。重新打开会话可从历史任务继续看。终态以 `GET /api/v1/runs/{run_id}` 为准。

模型可用 `delegate_experts` 按剩余输入、输出预算发起多批委派。单次 Run 最多委派三批，每批最多三个专家。研究专家可以再委派一层，二级专家使用独立会话和更窄的预算、工具权限。任务树展示委派来源。队列名额不足时，Agent 收到 `available_children`，可缩减团队或继续单独处理。

每批完成后父 Run 根据结果继续，包括再发起下一批或请求审批。审批、专家等待和已完成的工具轮共用一个持久断点。取消任务会沿委派关系向下传播，成功完成的记录保留。专家重试仍受原分配与当前调用者权限约束。

取消执行中的 Run 时，网关会重新核对租约并关闭仍在等待的上游模型流。工作台最终以业务库的取消状态为准。

工作台审批预览显示完整的拟写入内容。文件覆盖还绑定读取时的版本。证据卡可以打开当前账号仍有权访问的原文与来源。标记为逐字引用的片段经过原文核对，建议与结论仍由使用者判断。

计划遇到队列满时保留该次时间并延后重试。令牌失效或绑定角色不可用时，调度器记录原因并暂停计划。角色专属会话的普通消息也会固定角色版本、可用工具、模型策略、预算和输出 schema。创建和绑定角色、计划可从 [API 参考](api-and-configuration.md#启动持久-agent)找到入口。

长任务的检查点保留本轮输入、近期完整工具交换和较早结果摘录。完成一轮后，会话摘要提取明确的用户约束和决策摘录，并在后续轮次为这些内容优先留出上下文空间。模型始终以本轮请求为准。清除资料会让旧代际记忆及工具结果失效。

工具参数、缺失资料、队列配额等可恢复错误会作为工具结果交回模型。权限失效、租约丢失、未知文件副作用会结束当前执行。工作台的「核对文件状态」可查看写入前版本、预期版本及实际内容。确认需匹配预期版本，放弃操作会记录用户决定。后续操作可通过新的用户消息发起。

## 职业工具

| 用户目标 | 可用工具 |
| --- | --- |
| 核对经历能支持什么 | `search_evidence`、`get_evidence`、`search_wiki`、`get_profile` |
| 发现已保存的业务记录 | `list_saved_jobs`、`get_saved_job`、`list_job_analyses`、`list_learning_plans`、`list_artifacts` |
| 读 JD 和比较岗位 | `get_job_requirements`、`get_job_analysis`、`compare_jobs`、`analyze_skill_gap` |
| 规划下一周的学习 | `get_learning_plan`、`propose_learning_plan`、`get_learning_progress` |
| 整理报告和画像建议 | `generate_career_report`、`save_career_report`、`propose_profile_update` |

这些工具使用当前账号的默认职业工作区。Agent 中的领域计算使用现有规则服务，生成与推理使用当前 Run 的模型网关。较大结果返回 `result_ref`，可用 `read_tool_result` 按章节和偏移读取。正式报告从已核对的草稿创建版本，用户在审批卡批准后可在报告页导出。

## Windows 安装版隔离

安装版 daemon 为 AppContainer 下的 CLI 授予打包运行时的读取与执行权限。CLI 通过继承的标准输入输出管道请求模型、工具和检查点。Scheduler 将请求转发到固定的内部端点，并在宿主保管 capability。转发模型流时，调度器持续读取 CLI 事件并提交给 SSE。沙箱无法配置时，Agent 提交返回 503，工作台仍可使用导入、分析和报告。

设置 `AGENT_REUSE_SESSION_RUNTIME=true` 可试用同一会话内的 CLI 复用。一次成功提交后，CLI 清理本轮历史和请求对象。下次执行重新绑定代际和权限。其他会话使用自己的运行时，空闲进程可因超时或容量压力退出。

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
