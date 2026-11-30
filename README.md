<div align="center">

# CareerLens

**把简历、项目记录和岗位要求放在一起。每条匹配结论都可以回到证据。**

[运行 Web Demo](#快速开始) · [Windows 桌面源码](desktop/README.md) · [界面展示](docs/showcase.md) · [技术文档](docs/README.md) · [在线教程](https://wenmo-yu.github.io/careerlens/)

[![Quality Gate](https://github.com/wenmo-yu/careerlens/actions/workflows/quality.yml/badge.svg?branch=main)](https://github.com/wenmo-yu/careerlens/actions/workflows/quality.yml)
[![Release](https://img.shields.io/github/v/release/wenmo-yu/careerlens)](https://github.com/wenmo-yu/careerlens/releases)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)

</div>

想申请 AI 应用开发岗位时，可以把做过的项目导入 CareerLens，再贴上岗位描述。它会从经历里抽取技能和项目证据，把岗位要求逐项标成「有依据」「部分符合」「待补足」，并按你每周能投入的时间排学习任务。点开一条结论，就能核对使用了哪份材料和哪段原文。

默认 Demo 使用确定性模型，开箱可以用虚构案例跑一轮。调试真实回复时，可接入 DeepSeek、其他 OpenAI-compatible API 或本机模型。

## 先看一条使用路线

| 你的问题 | 可以在项目里做什么 |
| --- | --- |
| 我的经历能证明哪些能力？ | 粘贴自述，上传 PDF、DOCX、XLSX、文本或沿用浏览器采集等授权来源。从导入结果、技能矩阵和时间线回查证据。 |
| 两份岗位哪份更适合我？ | 保存并对比岗位，查看逐项判断和扣分依据，生成职业报告。把缺口拆到学习看板，记录课程和作品进度。 |
| 我做的项目能支持这条回答吗？ | 在 Copilot 切换 RAG、Wiki 或混合检索，展开引用。Wiki 支持版本、来源和回滚。 |
| 我能让 Agent 保留工作进度吗？ | `/agent` 可以继续会话、查看 Run 事件、处理写工具审批、搜索任务和查看计划、通知。启动方式见[持久 Agent](docs/desktop-and-agent.md)。 |
| 我的工作和兴趣偏好怎么记录？ | 三份项目自写的自陈测评可以辅助探索。偏好与能力证据分别保存，JD 匹配分由证据和岗位规则计算。 |
| 数据能带走或删除吗？ | 使用细粒度令牌、JSON 导出、单条证据删除、账号清理及审计。详见[数据与证据生命周期](docs/data-and-evidence.md)。 |

![CareerLens 产品首页，提供证据导入、画像和岗位分析的入口](docs/assets/overview.jpg)

[查看工作台、岗位对比、Agent 和桌面设置](docs/showcase.md)

## 快速开始

### Web 工作台

准备 Docker Desktop，或 Docker Engine 与 Compose v2。在仓库根目录运行以下命令。

```powershell
docker compose up -d --build
```

打开 [Web 工作台](http://localhost:3000/workspace)，用预填的虚构经历和岗位完成「导入 → 画像 → 岗位匹配 → 报告」。API 的 OpenAPI 交互文档在 [Swagger](http://localhost:8000/docs)。

维护者可在 PowerShell 运行 `./scripts/docker-smoke.ps1`，用一次性合成数据验收 API、后台 Worker 和 MCP。向量服务出现异常时，可从 [API 与配置](docs/api-and-configuration.md#本地启动)核对当前检索模式及健康状态。

### Windows 桌面

Windows 客户端复用 Web 工作台。安装预览包含本机运行环境和 SQLite，打开后即可在 Demo 中试用。桌面设置可配置本机模型，也可连接已有 CareerLens HTTPS 服务。在 GitHub Releases 找 `desktop-v*` 预览及校验值，或者按桌面指南从源码启动。 [安装与源码指南](desktop/README.md) · [GitHub Releases](https://github.com/wenmo-yu/careerlens/releases)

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
  Scheduler --> CLI["绑定单轮的 Python Agent CLI"]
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
