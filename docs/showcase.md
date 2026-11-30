# CareerLens 界面展示

这些页面使用虚构经历和岗位演示 CareerLens。工作台使用确定性 Demo 模型。 [返回 GitHub 项目首页](https://github.com/wenmo-yu/careerlens)

## 页面导航

| 页面 | 设计重点 | 本地地址 |
| --- | --- | --- |
| 产品首页 | 项目定位、能力亮点、端到端流程 | `http://localhost:3000/` |
| 虚构案例 | 沿一份自述和 JD 理解完整链路 | `http://localhost:3000/demo` |
| 系统设计 | 分层、证据生命周期、Agent 与安全边界 | `http://localhost:3000/architecture` |
| 快速开始 | 启动命令、服务入口和模型模式 | `http://localhost:3000/start` |
| 工作台 · 导入与画像 | 文本/文件导入、Evidence、画像与能力证据卡 | `http://localhost:3000/workspace#profile` |
| 工作台 · 岗位匹配 | JD 分析、分数、缺口、课程与学习看板 | `http://localhost:3000/workspace#matching` |
| 工作台 · 报告 | 版本化八章报告与证据目录 | `http://localhost:3000/workspace#report` |
| 工作台 · Copilot | 多轮问答、检索诊断与引用回查 | `http://localhost:3000/workspace#copilot` |
| 工作台 · 自我探索 | 快测、三份自写量表、约束与自定义维度 | `http://localhost:3000/workspace#assessment` |
| 工作台 · 质量与数据控制 | 回归门禁、模型观测、导出/删除/审计 | `http://localhost:3000/workspace#quality`、`#privacy` |
| 持久 Agent | 会话、Run、写工具审批、计划、任务树与通知 | `http://localhost:3000/agent`，需[启用 scheduler](api-and-configuration.md#启动持久-agent) |
| 桌面设置 | 本机开机自启与当前程序路径 | [Windows 宿主内的 `/settings`](../desktop/README.md) |

## 1. 产品首页

首页用证据驱动的职业判断作为主线。标题下方内嵌工作台真实渲染截图，数据明确标注为虚构示例；它不是已登录用户的资料，完整交互看下一节。

![CareerLens 产品首页](assets/overview.jpg)

## 2. 虚构案例体验

案例页是帮助理解流程的静态内容。第一张截图只展示上半部的案例入口与两份虚构输入（自述 + 目标 JD）；逐项要求和缺口见第二张局部图。完整操作请进入工作台。

![案例页上半部：入口与两份虚构输入](assets/demo.jpg)

![案例页岗位要求表：Kubernetes 为 gap，其余多为 partial](assets/demo-requirements.jpg)

## 3. 系统设计

系统设计页顶部用四层概览说明交互层、服务层、决策层与数据层的职责；JD 匹配与 Copilot 检索两条请求链、Run/Worker 和权限边界见页面下半部及[架构文档](architecture.md)。

![系统设计页顶部：交互层 / 服务层 / 决策层 / 数据层四层概览](assets/architecture.jpg)

## 4. 快速开始与工作台

快速开始页顶部给出 Docker 启动与验收命令，服务入口与三种生成模型模式在下半页。工作台保留真实业务接口，预填虚构内容，无需 API Key 即可走默认 Demo 模式。

![快速开始页顶部：Docker 启动与验收命令](assets/start.jpg)

![工作台总览：预填的导入、画像、岗位、报告与 Copilot 区域](assets/workspace.jpg)

## 5. 导入结果卡与证据回查

上传用户另存的 HTML 后，后台任务中心显示“已完成”，打开结果即出现导入结果卡：可读证据 1、待 OCR 0、重复跳过 0、可定位条目 1。展开证据定位后可直接看到正文、来源文件名和 Evidence ID；脚本标签里的 Kubernetes 标记不会进入正文，这正是证据边界的示例。

![导入结果卡：可读数、待 OCR、重复数和可定位条目](assets/import-result.jpg)

![展开的证据原文：来源为 hy4-lin-api.html，正文不含 script 标记](assets/evidence-card.jpg)

## 6. 构建职业画像

画像概览包含类别分布、证据覆盖度、L1–L5 技能矩阵与证据时间线。技能用五格刻度、可信度高/中/低和证据条数表示；单条自述通常只有 `L2 / 1 条证据 / 可信低`，不会画成“掌握度 100%”。能力证据卡把条目拆成动作、环境与证据 ID；画像模式只改展示和软排序，不改事实、证据或匹配分。

![画像概览：类别分布、证据覆盖度、技能矩阵与证据时间线](assets/profile.jpg)

![能力证据卡：动作、环境与可回查证据 ID](assets/capability-cards.jpg)

![画像模式、显示模块开关与面试故事库](assets/profile-modes.jpg)

## 7. 岗位逐项匹配、课程与学习看板

分数卡给出本轮规则匹配分（本例 70%）和“不是录用概率”的提示；逐项表标出 `partial` / `gap` 与证据条数。学习计划按周排布，写回的状态有五种；课程目录展示技能、学时、先修、许可与验收方式，职业方向只按可回查技能覆盖排序，不使用人格测评结果。

![规则匹配分卡：70%，不是录用概率](assets/score-card.jpg)

![逐项匹配结果与 Gap 学习路径：partial / gap、证据条数与按周计划](assets/job-match.jpg)

![学习看板：按周阶段、状态选择与作品验收](assets/learning-board.jpg)

![本地课程目录：技能、学时、先修、许可与核对日期](assets/course-catalog.jpg)

![相邻职业方向：必需技能覆盖、缺口与可回查证据](assets/role-suggestions.jpg)

## 8. 版本化职业报告

报告把当前画像和一次岗位分析整理成八个固定章节，每次生成都会留一个版本，方便回看判断是怎么变化的。截图里的报告用的是 Demo 确定性模型，只引用了 1 条证据——这个数字是真实的，不是演示效果。点开“证据目录”，每个 Evidence ID 和它的来源都列得很清楚，顺着就能回到原文。

![报告版本、Provider 诊断与四个摘要项](assets/report.jpg)

![报告证据目录展开：列出引用的 Evidence ID 与来源](assets/report-evidence.jpg)

## 9. Career Copilot 与证据引用

对话区展示回答、引用来源 chip 与检索诊断（`local` / `retrieval fallback` / `model fallback`）；本次为确定性回答，不应描述为真实大模型生成效果。点开引用后显示原文与 Evidence ID，回答里的每个结论都能沿着这条链回查。

![Copilot 回答卡：RAG 来源 chip 与检索诊断](assets/copilot.jpg)

![点开引用后展开的原始 Evidence 与 ID](assets/copilot-evidence.jpg)

## 10. 自我探索与测评边界

工作台先问真实选择，再做可选测评。三份量表是项目自写的工作偏好、RIASEC 兴趣与大五 20 题：结果单独保存，标 `self_report`，不进入事实画像、不改匹配分。自填 MBTI 标签只作线索；项目**不复制 MBTI® 官方题目，也不声称官方类型**。许可比对和计分规则见[测评题库与许可](assessments.md)。

![自陈测评：三份量表切换、大五结果与许可边界](assets/assessment.jpg)

## 11. 质量评测与模型观测

回归门禁用合成开发基准衡量画像抽取、证据召回、支持结论率和岗位匹配，不让模型给自己打分；右侧展示请求数、成功率、延迟、Token 与估算成本。合成基准不等于真实用户准确率，真实模型效果需另行验收，详见[评测与运维](evaluation-and-operations.md)。

![质量门禁与模型观测：四项指标、PASS 状态与调用健康度](assets/quality-observability.jpg)

## 12. 隐私与数据控制

数据控制区提供 Owner Token 初始化、JSON 数据导出、单条 Evidence / 整账号删除和审计日志。审计只记录动作与资源，不含 Evidence 原文或 Token 哈希；截图里的 `user_data_exported` 是本次实拍产生的合成事件。详见[接入、MCP 与安全](integrations-and-security.md)。

![隐私与数据控制：Token、导出、删除和审计列表](assets/data-control.jpg)

## 13. 持久 Agent 工作台

林澈在 `/agent` 向 Agent 询问一条项目经历。消息历史记录问题与答复，运行时卡片显示 scheduler 心跳，事件面板显示同一轮 Run 的进度和终态。待审批项、计划、任务树与通知也从业务库读取。

![持久 Agent 会话，包含中文答复、调度器状态与已完成的 Run](assets/agent-workbench.jpg)

截图来自 Windows 源码启动后的真实 Demo Run，使用合成经历。浏览器启用相同的 scheduler 后也可运行这条链路。 [桌面与持久 Agent 指南](desktop-and-agent.md)

## 14. Windows 桌面设置

在桌面宿主内打开 `/settings`，可以核对开机自启状态和指向的本机程序路径。启用后，宿主随当前用户登录在托盘启动，由 daemon 管理后台进程。 [Windows 源码启动](../desktop/README.md)

每条业务链路的实现边界见[架构说明](architecture.md)和[Agent、检索与模型](agent-and-retrieval.md)。
