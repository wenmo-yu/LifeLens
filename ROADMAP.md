# CareerLens 路线图

每项以当前源码、对应工作流和发布标签为准。新功能会先进入 `main`，再由 Release 固定版本。

## 当前交付

| 模块 | 当前入口 | 能验证什么 |
| --- | --- | --- |
| Web 基础功能 | [快速开始](README.md#快速开始) | 导入、证据回查、画像、JD 逐条匹配、报告、Copilot 与 Wiki |
| 第三期后台运行时 | [`v0.4.0` 源码发行](https://github.com/wenmo-yu/careerlens/releases/tag/v0.4.0) | 双 Worker、事件重放、审批、取消、租约恢复与索引补偿 |
| 画像与推荐增强 | [`main` 的画像与推荐说明](docs/profile-and-recommendations.md) | 导入结果卡、画像视图、本地职业和课程目录、多 JD 对比、学习看板和三份自陈量表 |
| Windows 桌面 | [安装预览与源码启动](desktop/README.md) · [Desktop Host](https://github.com/wenmo-yu/careerlens/actions/workflows/desktop-release.yml) | Tauri、托盘、本机模型、HTTPS 服务器切换、私有 SQLite、后台进程及迁移备份 |
| 持久 Agent | [桌面与持久 Agent](docs/desktop-and-agent.md) | 会话恢复、SSE 续订、审批预览、证据回查、专家子任务、角色、计划与通知 |
| 外部 MCP | [Agent 配置](docs/api-and-configuration.md#agent-调用外部-mcp) | 普通会话使用已启用的同工作区只读工具，样例验证容器内协议，调用共用超时预算 |
| 从零入门 | [在线教程](https://wenmo-yu.github.io/careerlens/) · [课程目录](tutorials/README.md) | 从证据题、运行工作台到阅读和跟做代码 |

## 按当前目标继续验证

| 工作 | 验收标准 |
| --- | --- |
| 整理下一次源码 Release | 固定提交、写清升级与回退步骤、对应 CI 结果、更新默认 Release。桌面继续走源码交付，Actions 保存未签名开发构建。 |
| 第三方工具与模型 | 用获授权的样例验证真正使用的供应商、外部只读 MCP 工具参数和兼容情况。 |
| 检索和材料质量 | 对扫描 PDF、OCR、ASR 及多模态检索记录脱敏样本、失败类型和资源用量。 |
| 生命周期与真实任务 | 用可分享的合成或脱敏案例测试资料更新、删除后的派生内容、多个专家执行的结果质量。 |

系统睡眠后的任务按已实现的错过策略对账。Windows 的可选唤醒定义、登录启动和本机通知需看[桌面与持久 Agent](docs/desktop-and-agent.md)的实际使用范围。
