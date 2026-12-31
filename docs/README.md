# LifeLens 文档

![LifeLens 从记录到复盘的闭环](assets/product-flow.svg)

从[快速开始](../README.md#快速开始)运行 Web 或 Windows 桌面端；Windows 用户也可以直接下载[桌面预览版安装包](https://github.com/wenmo-yu/LifeLens/releases/tag/desktop-v0.1.0-rc.2)；不想先安装，可以打开[免安装交互示例](https://wenmo-yu.github.io/LifeLens/demo/)，在浏览器里走完五步链路。

## 按目标选择

| 你想做什么 | 从这里开始 |
| --- | --- |
| 认识产品与设计理念 | [关于 LifeLens](about.md) |
| 免安装体验完整链路 | [交互示例](https://wenmo-yu.github.io/LifeLens/demo/) |
| 看图认识每个页面 | [界面展示](showcase.md) |
| 上手使用全部功能 | [使用说明](user-guide.md) · [产品能力](product-capabilities.md) |
| 本地运行与部署 | [安装与升级](release/INSTALL.md) · [API 与配置](api-and-configuration.md) |
| 理解数据如何关联与撤回 | [数据与证据生命周期](data-and-evidence.md) |
| 理解系统分层与调度 | [系统架构](architecture.md) · [Agent、检索与模型](agent-and-retrieval.md) |
| 按课号学习实现原理 | [实现教程](../tutorials/README.md) |

## 文档索引

| 文档 | 主要内容 |
| --- | --- |
| [关于 LifeLens](about.md) | 产品定位、适合谁、四条设计原则、产品地图与技术一览 |
| [界面展示](showcase.md) | 产品首页、案例体验、个人主页、记录、计划、复盘与认知中心实拍 |
| [使用说明](user-guide.md) | 导入、身份核对、分析与认知、助手授权、复盘纠错与隐私删除 |
| [产品能力与数据格式](product-capabilities.md) | 按输入、操作与输出核对记录、证据、本周可用时间、实际投入与复盘导出 |
| [系统架构](architecture.md) | Web 部署、桌面进程、Copilot、后台 Worker 与 Agent Run 的时序 |
| [数据与证据生命周期](data-and-evidence.md) | Evidence、个人陈述、计划、复盘与导出之间的关联、更新与撤回 |
| [桌面与持久 Agent](desktop-and-agent.md) | Windows 启动、会话、审批、计划、通知与外接 MCP |
| [Agent、检索与模型](agent-and-retrieval.md) | 条件路由、默认检索路径、本地回退、模型切换与降级 |
| [接入、MCP 与安全](integrations-and-security.md) | 来源注册表、浏览器采集、GitHub 令牌、MCP 接口与权限 |
| [测评题库与许可](assessments.md) | 自陈量表的题目来源、许可比对、计分规则与新增量表流程 |
| [GitHub 仓库导入](github-token-import.md) | 自备只读令牌的做法、读取范围与令牌不落库的约束 |
| [画像、推荐与自陈探索](profile-and-recommendations.md) | 继承来源中的画像聚合、推荐与自陈探索参考 |
| [评分与学习路线](job-matching-and-planning.md) | 继承来源中的岗位评分规则与学习排期参考 |
| [API 与配置参考](api-and-configuration.md) | 按任务组织的接口速查、非 Docker 启动、迁移与生产配置 |

- **零基础入门**：从[教程开始页](../tutorials/从这里开始.md)进入，按基础选路线。
- **想快速上手**：从[部署与配置](api-and-configuration.md#本地启动)开始；想看 Agent 的完整链路，请读[桌面与持久 Agent](desktop-and-agent.md)。
- **想理解设计**：按「[关于](about.md) → [架构](architecture.md) → [数据与证据](data-and-evidence.md) → [Agent 与检索](agent-and-retrieval.md)」阅读。
- **集成外部客户端**：参阅[接入、MCP 与安全](integrations-and-security.md)；接口入口见[API 与配置](api-and-configuration.md)，完整参数以 Swagger 为准。

如果文档与代码不一致，以代码和实际运行结果为准，欢迎通过 Issue/PR 指出具体差异。
