# LifeLens 文档

从[快速开始](../README.md#快速开始)运行 Web 或 Windows 桌面端，再按需阅读下面的说明。[Web 启动](api-and-configuration.md#本地启动) · [Windows 安装与源码](../desktop/README.md) · [界面展示](showcase.md)

| 文档 | 主要内容 |
| --- | --- |
| [产品能力与数据格式](product-capabilities.md) | 按输入、操作与输出核对资料、个人档案、岗位和简历 |
| [界面展示](showcase.md) | Web 首页、工作台、持久 Agent 和 Windows 设置 |
| [系统架构](architecture.md) | Web 部署、桌面进程、Copilot、后台 Worker 和 Agent Run 的时序 |
| [桌面与持久 Agent](desktop-and-agent.md) | Windows 启动、会话、审批、计划、通知与外接 MCP |
| [数据与证据生命周期](data-and-evidence.md) | Evidence、画像、岗位分析、报告、Wiki 引用与扩展数据的关联、更新与删除 |
| [画像、推荐与自陈探索](profile-and-recommendations.md) | 导入结果卡、画像概览、职业/课程目录、多 JD 对比、学习看板与多 Agent |
| [评分与学习路线](job-matching-and-planning.md) | 权重、算例、排期、课程目录、作品验收与历史分析失效机制 |
| [Agent、检索与模型](agent-and-retrieval.md) | LangGraph 条件路由、默认检索路径、本地回退、模型切换与降级 |
| [接入、MCP 与安全](integrations-and-security.md) | 来源注册表、浏览器采集、公开链接卡、GitHub 令牌、MCP 接口与权限 |
| [测评题库与许可](assessments.md) | 三份自写量表的题目来源、许可比对、计分规则与新增量表流程 |
| [GitHub 仓库导入](github-token-import.md) | 自备只读令牌的做法、读取范围、令牌不落库的约束与故障排查 |
| [API 与配置参考](api-and-configuration.md) | 按任务组织的接口速查、非 Docker 启动、迁移、模型接入与生产配置 |

- **零基础入门**：从[教程开始页](../tutorials/从这里开始.md)进入，按基础选路线。
- **想快速上手**：从[部署与配置](api-and-configuration.md#本地启动)开始；想看 Agent 的完整链路，请读[桌面与持久 Agent](desktop-and-agent.md)。
- **想理解设计**：按"[架构](architecture.md) → [数据与证据](data-and-evidence.md) → [Agent 与检索](agent-and-retrieval.md) → [API 与配置](api-and-configuration.md)"阅读。
- **想动手复刻**：走[实现教程](../tutorials/README.md)，按依赖顺序逐层实现。查词用[术语表](../tutorials/附/术语表.md)，卡住看[常见问题](../tutorials/附/常见问题.md)。
- **集成外部客户端**：参阅[接入、MCP 与安全](integrations-and-security.md)；接口入口见[API 与配置参考](api-and-configuration.md)，完整参数以 Swagger 为准。

如果文档与代码不一致，以代码和实际运行结果为准，欢迎通过 Issue/PR 指出具体差异。
