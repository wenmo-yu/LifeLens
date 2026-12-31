<div align="center">

![LifeLens：记录经历，安排下一步](docs/assets/readme-banner.svg)

**本地优先的个人成长工作台 · 把经历、档案、目标、投入与复盘连成一条可核对的链路**

[下载 Windows 预览版](https://github.com/wenmo-yu/LifeLens/releases/tag/desktop-v0.1.0-rc.3) · [免安装交互示例](https://wenmo-yu.github.io/LifeLens/demo/) · [关于 LifeLens](docs/about.md) · [界面展示](docs/showcase.md) · [使用说明](docs/user-guide.md) · [快速开始](#快速开始)

`Python` · `FastAPI` · `Next.js` · `React` · `Tailwind CSS` · `Tauri` · `SQLite / PostgreSQL` · `MIT`

[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE)
[![Python 3.12](https://img.shields.io/badge/Python-3.12-blue.svg)](backend/pyproject.toml)
[![Node.js 20+](https://img.shields.io/badge/Node.js-20%2B-green.svg)](frontend/package.json)

<table align="center">
  <tr>
    <td align="center"><b>5 步</b><br>记录到复盘闭环</td>
    <td align="center"><b>0 项</b><br>强制云账号依赖</td>
    <td align="center"><b>双端</b><br>Web 与 Windows 桌面</td>
    <td align="center"><b>100%</b><br>开源可审阅</td>
  </tr>
</table>

</div>

---

## 为什么是 LifeLens

多数记录工具只存下文字，多数计划工具只堆待办。真正让人卡住的，是中间那段：

> 「我经历过什么」→「我到底确认了哪些关于自己的事实」→「这周我真的能安排多少」→「实际做了多少」→「复盘之后下一步怎么调」

LifeLens 把这段链路做成一个完整工作台，并且每一步都回答同一个问题：**这条结论从哪来？**

| | 记笔记 / 日记 | 待办与日历 | LifeLens |
| --- | --- | --- | --- |
| 记录 | 存文本，难与后续决定关联 | 只有任务，没有经历背景 | 记录带日期、来源与版本，可被后续引用 |
| 认知 | 靠自己回翻 | 不涉及 | 候选陈述逐条确认/拒绝，可回查精确来源 |
| 计划 | 手工列清单 | 容易一次排太满 | 先设本周可用时间与目标，再排行动，超额自动拦下 |
| 投入 | 靠感觉 | 勾完成即算 | 计划分钟与实际投入分开，实际投入只来自本人记录 |
| 复盘 | 写完就结束 | 少有回看 | 汇总认知变化、反馈与实际投入，导出可编辑报告 |

它不是「更漂亮的笔记软件」，而是一套**把自我认识落实到真实时间**的工作方式。

## 免安装，先玩五分钟

不想先配环境？直接打开[免安装交互示例](https://wenmo-yu.github.io/LifeLens/demo/)（也可在本地打开 `docs-site/demo/index.html`）：

- **五步实操**：用一份示例记录，点击完成证据确认、本周可用时间调整、实际投入记录与复盘导出预览。
- **两关小实验**：判断哪条摘录配成为本人证据；在 300 分钟可用时间里做取舍，亲手触发时间冲突。

页面完全在浏览器内运行，不连接后端，也不会写入你的个人工作区。想进一步看完整界面，读[界面展示](docs/showcase.md)。

想要完整桌面端？Windows 10/11 可以下载[LifeLens 桌面预览版](https://github.com/wenmo-yu/LifeLens/releases/tag/desktop-v0.1.0-rc.3)（未签名的早期预览包，随包附带运行环境，安装后即可离线使用）。

## 真实产品长什么样

默认深色 Warm Obsidian，也可一键切换浅色 Warm Paper（顶栏、设置页或桌面托盘，支持跟随系统）；网页端与 Windows 客户端共用同一套主题逻辑。

![LifeLens 浅色主题个人主页](docs/assets/screens/personal-home-light.png)

![LifeLens 个人主页：写一条记录、本周行动与还可安排的时间](docs/assets/screens/personal-home.png)

左侧是稳定的工作区导航，中间把「写一条记录 / 本周行动 / 待确认 / 本周还可安排」放在同一屏，打开就能判断下一步做什么。

![LifeLens 每周计划：本周可用时间、目标、来源记录与行动清单](docs/assets/screens/week.png)

每周计划页把本周可用时间、目标、来源记录与行动清单放在一起。调整可用时间或行动时，系统会重新校验「还可安排」；实际投入与计划分钟分列，不会互相覆盖。

![LifeLens 个人记录：带发生日期与来源说明的已保存记录](docs/assets/screens/records.png)

所有记录都保留发生日期、来源说明与版本，按时间线回看，也能选定范围导出。

## 一条可核对的链路

![LifeLens 从记录到复盘的闭环](docs/assets/product-flow.svg)

| 阶段 | 你做什么 | 系统守住什么 |
| --- | --- | --- |
| **01 记录与导入** | 手写记录、导入 AI 对话导出与微信可读存档、主动复制聊天文本 | 保留来源、日期与版本；本人、他人、AI 建议与引用分别标记 |
| **02 证据确认** | 逐条确认、修订或拒绝候选陈述 | 只有本人确认的内容进入档案；来源撤回时沿依赖链传播 |
| **03 可用时间与计划** | 设置时区、本周可用时间与目标，安排本周行动 | 采纳方案时重读最新可用时间与认知版本，超额即停止 |
| **04 实际投入** | 记录实际分钟、完成项与结果 | 模型不能代写实际投入；实际投入只来自本人记录或明确导入 |
| **05 复盘与导出** | 生成周/月/年复盘，回看历史目标版本，导出 Markdown / JSON | 变化摘要区分认知变化、用户反馈与实际投入 |

每一步的完整操作见[使用说明](docs/user-guide.md)，能力清单见[产品能力](docs/product-capabilities.md)。

## 核心能力

| 场景 | 入口 | 产出 |
| --- | --- | --- |
| 个人记录 | `/records`（旧入口 `/capture` 自动跳转） | 带日期、来源与版本的历史记录，支持时间线筛选与选定导出 |
| 资料导入 | `/import`、`/import/wechat` | ChatGPT 导出与微信可读存档/主动复制，按会话与日期预览，逐条授权 |
| 证据与档案 | `/profile`、`/insights` | 已确认个人陈述、个人说明书、主题时间线、支持与反例回查 |
| 自我探索 | `/interview`、`/insights` | 离线模板访谈、已选答案的追问候选、可选自陈量表 |
| 目标与计划 | `/planning`、`/week` | 目标优先级、本周可用时间与阶段路线，采纳为经资源校验的本周行动 |
| 复盘与导出 | `/review` | 周期复盘、历史目标版本、导出报告与 Markdown / JSON 导出 |
| 个人助手 | `/agent` | 本地推荐选材，预览外发范围与预算，确认后生成可编辑草稿 |
| 数据控制 | `/settings` | 账号导出、精确来源删除、审计记录 |

## 系统架构

![LifeLens 架构总览：Web 与桌面共用业务 API，证据内核与栅栏贯穿决策层](docs/assets/architecture-overview.svg)

桌面与 Web 共用一套业务服务，避免双份实现漂移：

| 层 | 职责 | 入口 |
| --- | --- | --- |
| 交互层 | Next.js Web 工作台、Windows 桌面宿主与本机 daemon | [界面展示](docs/showcase.md) · [桌面与持久 Agent](docs/desktop-and-agent.md) |
| 业务服务 | FastAPI 统一接口，记录、导入、档案、计划、复盘、导出 | [API 与配置](docs/api-and-configuration.md) |
| 决策与栅栏 | 统一证据内核、授权预览、可用时间校验、预算与租约 | [数据与证据生命周期](docs/data-and-evidence.md) · [Agent、检索与模型](docs/agent-and-retrieval.md) |
| 模型与存储 | L0 本地规则始终可用；外部模型按需授权；版本化 SQLite / PostgreSQL | [架构说明](docs/architecture.md) |

## 快速开始

环境：Python 3.12、uv、Node.js 20+、pnpm。Windows 桌面宿主另需 Rust MSVC、Windows SDK 与 WebView2。

### 桌面端（Windows）

~~~powershell
Set-Location backend
uv sync --locked --extra dev
Set-Location ..
pnpm --dir frontend install --frozen-lockfile
.\desktop\scripts\start.ps1 -Python .\backend\.venv\Scripts\python.exe
~~~

桌面默认启用本机身份，API 使用 `127.0.0.1:8223`，数据保存在当前用户的 LifeLens 桌面目录。详见[桌面启动说明](desktop/README.md)。

### 自托管 Web

本机体验：

~~~powershell
docker compose up --build
~~~

Web 使用 `localhost:3100`，API 使用 `localhost:8100`；此默认配置面向本机开发。公开部署时叠加生产配置并启用账号鉴权：

~~~powershell
docker compose -f docker-compose.yml -f docker-compose.production.yml up --build -d
~~~

生产环境请使用独立凭证与受控网络配置，详见[安装与升级](docs/release/INSTALL.md)与[部署安全](SECURITY.md)。

### 可选：外部检索服务

如需为选定记录排序，设置 `PERSONAL_RETRIEVAL_BASE_URL` 与 `PERSONAL_RETRIEVAL_API_KEY`，再配置 `PERSONAL_EMBEDDING_MODEL` 或 `PERSONAL_RERANK_MODEL`。服务分别提供 OpenAI 兼容 `/embeddings` 或 Cohere 兼容 `/rerank`。提交前会预览本次查询与记录正文，详见[隐私数据流](docs/release/PRIVACY_DATA_FLOW.md)。

## 文档地图

| 想做什么 | 从这里开始 |
| --- | --- |
| 了解产品理念与设计取舍 | [关于 LifeLens](docs/about.md) |
| 免安装试玩完整链路 | [交互示例](https://wenmo-yu.github.io/LifeLens/demo/) |
| 看图认识每个页面 | [界面展示](docs/showcase.md) |
| 上手使用全部功能 | [使用说明](docs/user-guide.md) · [产品能力](docs/product-capabilities.md) |
| 理解系统与数据模型 | [架构](docs/architecture.md) · [数据与证据生命周期](docs/data-and-evidence.md) |
| 本地运行与配置 | [安装与升级](docs/release/INSTALL.md) · [API 与配置](docs/api-and-configuration.md) |
| 理解 Agent 与检索 | [Agent、检索与模型](docs/agent-and-retrieval.md) · [桌面与持久 Agent](docs/desktop-and-agent.md) |
| 参与项目 | [贡献指南](CONTRIBUTING.md) · [行为准则](CODE_OF_CONDUCT.md) · [安全策略](SECURITY.md) |

完整索引见[文档首页](docs/README.md)；按课号学习实现原理见[实现教程](tutorials/README.md)。

## 常见问题

**不配置模型还能用吗？**
能。导入、归档、搜索、人工确认、手工记录、本周可用时间规划、实际投入与复盘都在本地完成，不依赖外部模型。

**我的数据会默认上传到云端吗？**
不会。桌面端默认用本机身份与本地数据库；任何外部模型或检索服务调用，都要先预览选材与接收方并逐次授权。

**计划里的行动会自动变成「已完成」吗？**
不会。计划分钟与实际投入分开记录，只有你亲手记录或明确导入的真实事件才进入实际投入记录。

**来源删掉之后，基于它生成的结论还留着吗？**
依赖链会一起撤回或进入待复核，不复活旧结论；历史记录与实际投入日志仍保留，便于回看发生了什么。

**Web 和桌面端是两套不同实现吗？**
不是。两端共用同一套 FastAPI 业务服务与数据模型，桌面宿主负责本机进程、托盘与身份管理。

## 许可

LifeLens 保留 CareerLens 的 MIT 版权。详见[MIT 许可证](LICENSE)与[第三方说明](docs/release/THIRD_PARTY_NOTICES.md)。
