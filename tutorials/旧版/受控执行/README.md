# 第 8 章 · 受控执行

这一章讲三层边界如何各管一段：MCP 准入决定"外部工具能不能进"，审批账本决定"写操作做几次"，AppContainer 决定"进程能碰到什么"。三层互相独立——业务代码正确不代表伤害有限，沙箱存在不代表可以跳过审批。

| 课 | 主题 | 学完能回答 |
| --- | --- | --- |
| [49](49-MCP连接器准入.md) | MCP 准入 | 注册与启用的区别、命名空间、配置指纹、默认 deny |
| [50](50-容器内的MCP工具调用.md) | 容器内调用 | stdio JSON-RPC 握手与调用、text-only 边界、错误码分类 |
| [51](51-AppContainer沙箱与攻击矩阵.md) | AppContainer | OS 强制的隔离、T14/T16 实测、暂存运行时为何不用 venv |
| [52](52-桌面宿主daemon与托盘.md) | daemon 与托盘 | 三层进程边界、控制协议、关窗为何不中断 Run |

**一句话定位**：这一章回答"外部工具和代码凭什么能在 Agent 机器上跑"——准入层判定、容器内调用、OS 沙箱、桌面宿主监督，四层各管一段且互不替代。

**先修课**：先读 [43 写工具审批与幂等账本](../Agent运行时/43-写工具审批与幂等账本.md) 理解应用层审批，再读 [38 MCP 服务与 ACP 对照](../接入与边界/38-MCP服务与ACP对照.md) 认识 MCP 协议。特别注意方向：**设计稿中的 31 课（本仓库现为 38 课）是 CareerLens 对外暴露 MCP server 给别人调用，本章 49 是 Agent 受控接入外部 MCP connector，方向相反，不要混用**。

**环境与前置命令**：49 只需 Python 3.11+ 与后端依赖，可从 `backend/` 跑 `python -m pytest tests/test_agent_mcp_connector.py -q`；50/51 需要 Windows 11 + 暂存运行时（ADR 0031），按顺序执行 `python tools/sandbox_stage.py --confirm --verify-only`、`python tools/sandbox_stage.py --confirm --grant-loopback`（管理员一次）、`python tools/mcp_sandbox_e2e.py --confirm`；52 需要本机构建产物，按 `desktop/README.md` 执行 `.\desktop\scripts\start.ps1`。带 `--confirm` 的脚本不给该参数会拒绝执行，`--verify-only` 也要和 `--confirm` 一起写。

**做完能检查什么**：准入层能说出同一个工具在"未启用 / 命名空间错 / 白名单外 / scope 不足 / 旧指纹 / 已撤销"六种情况下各自的拒绝码；调用层能从 `docs/evidence/mcp-sandbox-e2e.json` 指出 `fixture.echo` 成功、`fixture.boom` 为 `tool_error`、旧指纹为 `config_digest_mismatch`；沙箱层能从 `docs/evidence/appcontainer-attack-matrix.json` 读到 `violations=[]`，并解释为什么工作区与 loopback 放行而外网/注册表/UNC 拒绝；桌面层能验证关窗后后台 Run 继续、托盘退出才停 daemon。

**边界与未验证**：fixture server 不是真实第三方 MCP，真实 server 的版本协商与鉴权未验；没有逐 server 出站白名单，网络靠 AppContainer 粗粒度隔离；真实供应商账号、真人真机任务、真实安装与用户试学未做；签名与自动更新按用户决定不做。本机证据换机器要重建暂存运行时与 loopback 豁免，不能写成"任意环境安全"。

**对应 ADR**：0022（准入）、0029（隔离矩阵）、0031（容器内 CLI）、0033（容器内 MCP 执行）；桌面进程边界另见 0005/0007/0008/0009/0014/0025。
