<div align="center">

# CareerLens

**把职业资料、求职决定和个人产出放在同一个工作台。**

[快速体验](#快速开始) · [功能一览](#功能一览) · [Windows 桌面](desktop/README.md) · [界面展示](docs/showcase.md) · [技术文档](docs/README.md) · [在线教程](https://wenmo-yu.github.io/careerlens/)

[![Quality Gate](https://github.com/wenmo-yu/careerlens/actions/workflows/quality.yml/badge.svg?branch=main)](https://github.com/wenmo-yu/careerlens/actions/workflows/quality.yml)
[![Release](https://img.shields.io/github/v/release/wenmo-yu/careerlens)](https://github.com/wenmo-yu/careerlens/releases)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)

</div>

学生、在职工作者和转行者都可以在 CareerLens 整理教育与项目经历，核对招聘资格和技能证据，跟踪学习进度。个人档案可用于制作简介、自我介绍和可编辑的简历。准备投递时，可以为具体岗位调整经历顺序，并把分析保存为一份可回查来源的职业报告。

默认 Demo 使用确定性模型，开箱可以用虚构案例跑一轮。调试真实回复时，可接入 DeepSeek、其他 OpenAI-compatible API 或本机模型。

## 功能一览

| 提供资料或操作 | 能得到的结果 |
| --- | --- |
| 上传简历、项目文档，粘贴自述或导入现有资料 | 证据资料库、可按新资料更新的画像、技能矩阵与时间线 |
| 用只读令牌预览 GitHub 仓库并勾选 | 仓库元数据、README 摘录与来源证据，可在档案中补充本人职责和成果 |
| 填写教育、实习、工作、项目、科研、奖项、证书和技能 | 可继续维护的个人档案。可逐字段采纳资料，也可只填已有经历 |
| 填写工作风格、职业兴趣与大五特质自评 | 个人结果与历史。自评只用于探索与反思，不计入岗位能力分 |
| 保存目标岗位，核对资格和技能组 | 并排对比已存 JD、岗位分析、学习路线与 Markdown 职业报告 |
| 登记学习状态、实际时间、成果证据和备注 | 刷新后可恢复的学习进度 |
| 从档案选经历、用途、语言与目标岗位 | 可编辑的个人简介、面试自我介绍和简历。简介可复制文本或下载 Markdown，简历可另下载可编辑 DOCX |
| 选择一段已确认的经历 | 写出有出处的 STAR 面试故事，可在工作台编辑草稿并保存 |
| 使用 Copilot 或持久 Agent | 证据问答、Wiki、可恢复会话、专家任务和受控写入审批 |

文档入口支持 PDF、DOCX、XLSX、TXT、Markdown、CSV、TSV、HTML/HTM 和特定导出的 ZIP。扫描 PDF 显示待 OCR。图片 OCR、音视频 ASR 需要单独配置。可从 B 站、微博导出资料，也可导入手动浏览器采集结果。GitHub 预览读取选中仓库的元数据与 README 摘录。公开链接卡保存用户提供的内容。 [完整功能与格式](docs/product-capabilities.md) · [数据与证据生命周期](docs/data-and-evidence.md)

![CareerLens 产品首页，提供证据导入、画像和岗位分析的入口](docs/assets/overview.jpg)

[查看工作台、岗位对比、Agent 和桌面设置](docs/showcase.md)

## 快速开始

### Web 工作台

准备 Docker Desktop，或 Docker Engine 与 Compose v2。在仓库根目录运行以下命令。

```powershell
docker compose up -d --build
```

想先体验，可从首页进入独立虚构案例。打开 [Web 工作台](http://localhost:3000/workspace) 可从空白档案开始，填写经历或上传带文字的简历。随后可以更新画像、分析岗位，也可直接进入「我的产出」生成简介和简历。API 调试见 [Swagger](http://localhost:8000/docs)。

维护者可在 PowerShell 运行 `./scripts/docker-smoke.ps1`，用一次性合成数据验收 API、后台 Worker 和 MCP。向量服务出现异常时，可从 [API 与配置](docs/api-and-configuration.md#本地启动)核对当前检索模式及健康状态。

### Windows 桌面

Windows 客户端复用 Web 工作台。安装预览包含本机运行环境和 SQLite，打开后即可在 Demo 中试用。桌面设置可配置本机模型，也可连接已有 CareerLens HTTPS 服务。在 GitHub Releases 找 `desktop-v*` 预览及校验值，或者按桌面指南从源码启动。 [安装与源码指南](desktop/README.md) · [GitHub Releases](https://github.com/wenmo-yu/careerlens/releases)

档案和新版产出工作流可从本页对应的源码启动。Windows 安装包包含其标签对应的源码功能，下载前请核对发布说明。

### 持久 Agent 和教程

想看会话恢复、审批和实时事件，可以按[启动持久 Agent](docs/api-and-configuration.md#启动持久-agent)跑 `/agent`。想跟着项目写代码，从[在线教程](https://wenmo-yu.github.io/careerlens/)或[仓库学习路线](tutorials/README.md)开始。

## 系统架构

```mermaid
flowchart LR
  Web["浏览器 · Next.js"] --> API["FastAPI · 业务和事件 API"]
  Desktop["Windows · Tauri WebView"] -->|"本机回环或 HTTPS"| API
  Desktop -. "命名管道" .-> Daemon["本机 daemon"]
  Daemon -. "监督" .-> API
  Daemon --> Worker["业务 Worker"]
  Daemon --> Scheduler["Agent scheduler"]
  API --> DB[("业务库")]
  Worker <--> DB
  Scheduler <--> DB
  Scheduler --> CLI["Python Agent CLI · 会话、续跑与工具调用"]
  CLI -->|"模型和工具请求"| API
  API --> Q[("Qdrant · 可重建索引")]
```

Web 部署使用 PostgreSQL 和 Qdrant，本机工作区使用 SQLite 和本地检索。Worker 执行文档导入、Wiki 编译、岗位分析和报告。Scheduler 负责持久 Agent 会话，进度通过 SSE 传回，写入需要审批。Agent 可以委派职业专家查证，用户可从工作台打开对应的证据原文。 [系统架构](docs/architecture.md) · [桌面与持久 Agent](docs/desktop-and-agent.md)

## 技术栈

| 技术 | 在项目里的用途 |
| --- | --- |
| Next.js 16 · React · Tauri 2 | Web 和 Windows 复用工作台，桌面增加托盘、开机自启和 Windows 通知。 |
| FastAPI · SQLAlchemy · Alembic | API、鉴权、事务和数据库迁移。 |
| LangGraph · Qdrant · RRF | Copilot 意图路由、混合排序和引用回查，支持 Wiki 和本地降级。 |
| Python Agent CLI · Runtime JSONL v1 · SSE | 会话绑定、预热池、租约和 fencing、审批写入、事件重放与终态核对。TypeScript 的 Agent Core 提供独立协议原型和测试。 |
| MCP · AppContainer | 支持外部客户端读取 CareerLens 工具。Windows 的持久 Agent 也能在 AppContainer 内调用已审核的外部只读工具。 |
| GitHub Actions · Docsify · Prometheus | 测试、源码发布、在线教程和运行指标。 |

## 教程目录

项目带一套**从零基础到源码实现**的完整教程。在线阅读请到[在线教程站](https://wenmo-yu.github.io/careerlens/)，仓库内的 Markdown 是同一套内容的源文件。

| 阶段 | 内容 | 在线阅读 |
| --- | --- | --- |
| 入门 | 3 分钟证据判断题、八篇概念课（Agent、提示词与证据、RAG、数据模型、LangGraph、LangChain、混合检索、Wiki） | [从这里开始](https://wenmo-yu.github.io/careerlens/#/tutorials/从这里开始.md) · [概念课目录](https://wenmo-yu.github.io/careerlens/#/tutorials/入门/01-什么是Agent与证据.md) |
| 跑产品 | 本机第一次运行，接上真实工作台 | [第一次跑起来](https://wenmo-yu.github.io/careerlens/#/tutorials/上手/09-第一次跑起来.md) |
| Agent 源码 | 从空目录写证据助手，再逐节读请求状态、路由、工具、MCP、会话、子 Agent 与综合跟做 | [入门练习](https://wenmo-yu.github.io/careerlens/#/tutorials/Agent基础/13-从空目录写证据助手.md) · [源码课目录](https://wenmo-yu.github.io/careerlens/#/tutorials/Agent基础/README.md) |
| 数据与知识库 | 数据模型、文件解析、证据去重、检索引用、Wiki 编译/版本/回滚 | [第四章目录](https://wenmo-yu.github.io/careerlens/#/tutorials/数据与知识库/README.md) |
| 任务与接入 | 后台运行时、匹配排期、MCP 服务 | [后台运行时](https://wenmo-yu.github.io/careerlens/#/tutorials/运行时/35-后台任务Run与幂等.md) · [MCP](https://wenmo-yu.github.io/careerlens/#/tutorials/接入与边界/38-MCP服务与ACP对照.md) |
| Agent 运行时 | 工作台、会话结算、模型网关、审批账本、角色、计划、任务树、通知、搜索 | [第 7 章目录](https://wenmo-yu.github.io/careerlens/#/tutorials/Agent运行时/README.md) |
| 受控执行 | MCP 准入、容器内调用、AppContainer 攻击矩阵、桌面 daemon | [第 8 章目录](https://wenmo-yu.github.io/careerlens/#/tutorials/受控执行/README.md) |
| 画像实战 | 用同一份合成材料做导入回查、岗位对比与学习进度 | [导入与可回查画像](https://wenmo-yu.github.io/careerlens/#/tutorials/画像与成长/54-导入与可回查画像.md) · [岗位对比与学习计划](https://wenmo-yu.github.io/careerlens/#/tutorials/画像与成长/55-岗位对比与学习计划.md) |
| 进阶 | 真实模型配置、评测、自陈测评与 GitHub 导入、贡献与结课 | [真实模型](https://wenmo-yu.github.io/careerlens/#/tutorials/接入与边界/39-真实模型与一致性服务器.md) · [自陈测评](https://wenmo-yu.github.io/careerlens/#/tutorials/画像与成长/53-自陈测评与约束.md) |
| 查阅 | 术语表、常见问题、更新记录、旧编号跳转表 | [术语表](https://wenmo-yu.github.io/careerlens/#/tutorials/附/术语表.md) · [常见问题](https://wenmo-yu.github.io/careerlens/#/tutorials/附/常见问题.md) · [旧编号跳转表](https://wenmo-yu.github.io/careerlens/#/tutorials/附/旧编号跳转表.md) |

完整顺序与每篇的练习成果见[学习路径](https://wenmo-yu.github.io/careerlens/#/tutorials/README.md)。每篇都带可运行的练习与"先想想 → 参考思路 → 去哪核对"的闭环。

## 版本与验证

- **`main`** 发布当前 Web、桌面源码和技术文档。**`desktop-v*`** 单独标记 Windows 安装预览。 [技术文档](docs/README.md)
- **`v0.4.0`** 是第三期后台运行时的源码快照。该标签之后加入的画像增强与桌面功能需要使用包含相应变更的提交。查看 [GitHub Releases](https://github.com/wenmo-yu/careerlens/releases)和[变更记录](CHANGELOG.md)。
- [Quality Gate](https://github.com/wenmo-yu/careerlens/actions/workflows/quality.yml)覆盖后端、前端、Agent Core、Windows daemon 与 Agent、Playwright 和 Docker 全栈。桌面宿主在 [Desktop Host](https://github.com/wenmo-yu/careerlens/actions/workflows/desktop-release.yml)构建，在线站点在 [Docsify Pages](https://github.com/wenmo-yu/careerlens/actions/workflows/docs-pages.yml)校验部署。测试口径见[评测与运维](docs/evaluation-and-operations.md)。

## 参与贡献

如果你在练习里发现一处断链、能提供去标识的失败样本，或想改进一个源码练习，可以先读[贡献指南](CONTRIBUTING.md)，再到 [Issues](https://github.com/wenmo-yu/careerlens/issues)附上使用版本、操作步骤和期望结果。安全问题请按[安全政策](SECURITY.md)报告。

## 许可

[MIT](LICENSE)。本项目为学习和研究用途，求职决策仅供参考。
