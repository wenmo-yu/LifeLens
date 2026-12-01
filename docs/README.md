# CareerLens 技术文档

可以先运行 Web 或 Windows 安装预览，使用合成资料体验从导入到岗位分析。桌面与 Web 各自的运行和发行入口见下面的文档。 [Web 启动](api-and-configuration.md#本地启动) · [Windows 安装与源码](../desktop/README.md) · [界面展示](showcase.md) · [版本与验证](https://github.com/wenmo-yu/careerlens#版本与验证)

| 文档 | 主要内容 |
| --- | --- |
| [产品能力与数据格式](product-capabilities.md) | 按输入、操作与输出核对资料、个人档案、岗位和简历 |
| [界面展示](showcase.md) | Web 首页、工作台、持久 Agent 和 Windows 设置 |
| [系统架构](architecture.md) | Web 部署、桌面进程、Copilot、后台 Worker 和 Agent Run 的时序 |
| [桌面与持久 Agent](desktop-and-agent.md) | Windows 启动、会话、审批、计划、通知与外接 MCP |
| [数据与证据生命周期](data-and-evidence.md) | Evidence、画像、岗位分析、报告、Wiki 引用与扩展数据的关联、更新与删除 |
| [画像、推荐与自陈探索](profile-and-recommendations.md) | 导入结果卡、画像概览、职业/课程目录、多 JD 对比、学习看板、测评边界与多 Agent |
| [评分与学习路线](job-matching-and-planning.md) | 权重、算例、排期、课程目录、作品验收与历史分析失效机制 |
| [Agent、检索与模型](agent-and-retrieval.md) | LangGraph 条件路由、默认检索路径、本地回退、模型切换与降级 |
| [后台任务与恢复（第三期）](phase-3-runtime.md) | Worker、Run/Step/Event、审批、取消、重放、索引补偿与多 Agent |
| [接入、MCP 与安全](integrations-and-security.md) | 来源注册表、浏览器采集、公开链接卡、GitHub 令牌、MCP 接口与权限 |
| [Wiki 与早期验收](phase-1-2-validation.md) | A–D 验收、Wiki 编译与版本、工作台操作、迁移与配置 |
| [测评题库与许可](assessments.md) | 三份自写量表的题目来源、许可比对、计分规则、结果边界与新增量表流程 |
| [GitHub 仓库导入](github-token-import.md) | 自备只读令牌的做法、读取范围、令牌不落库的约束与故障排查 |
| [评测与运维](evaluation-and-operations.md) | 评测口径、本地验收、监控指标和故障定位 |
| [API 与配置参考](api-and-configuration.md) | 按任务组织的接口速查、非 Docker 启动、迁移、真实模型与生产配置 |
| [架构决策记录](adr/README.md) | 版本与协议、Agent 调度、审批与幂等、多任务、沙箱和本地运维 |

- **零基础入门**：从[教程开始页](../tutorials/从这里开始.md)进入——3 分钟零安装做完第一道证据判断题，再按基础选路线。
- **想快速上手**可以从[部署与配置](api-and-configuration.md#本地启动)开始。想看 Agent 的完整链路，请读[桌面与持久 Agent](desktop-and-agent.md)。
- **想理解设计**：按"[架构](architecture.md) → [数据与证据](data-and-evidence.md) → [Agent 与检索](agent-and-retrieval.md) → [后台任务](phase-3-runtime.md) → [评测](evaluation-and-operations.md)"阅读。
- **想动手复刻**：走[实现教程](../tutorials/README.md)，按依赖顺序逐层实现。查词用[术语表](../tutorials/附/术语表.md)，卡住看[常见问题](../tutorials/附/常见问题.md)。
- **集成外部客户端**：参阅[接入、MCP 与安全](integrations-and-security.md)；接口入口见[API 与配置参考](api-and-configuration.md)，完整参数以 Swagger 为准。
- **想看新增功能**：自陈测评与 MBTI 边界见[测评题库与许可](assessments.md)；GitHub 只读令牌见[GitHub 仓库导入](github-token-import.md)；画像模式、课程目录、多 JD 对比与学习看板见[画像、推荐与自陈探索](profile-and-recommendations.md)；所有页面截图见[界面展示](showcase.md)。

## 运行与验证范围

- 基础 Compose 已完成 Web → FastAPI → PostgreSQL/Qdrant → 画像 → JD 分析 → 报告 → 对话闭环验证；CI 的 `docker-smoke` 以双 Worker 覆盖后台 run 幂等、SSE 续看、Wiki 审批与取消、模式切换。
- [Quality Gate](https://github.com/wenmo-yu/careerlens/actions/workflows/quality.yml)对后端设覆盖率门槛，运行前端静态检查、Agent Core 协议用例、Windows 运行时、Playwright 和 Docker 冒烟。[Desktop Host](https://github.com/wenmo-yu/careerlens/actions/workflows/desktop-release.yml)独立验证静态导出、Rust 宿主与 Windows 构建。每次运行的日志记录对应提交和结果。
- 数据接入支持自述粘贴，PDF / DOCX / XLSX / CSV / TSV / TXT / Markdown，用户另存 HTML 与导出 ZIP，图片 OCR / 音视频 ASR，公开链接证据卡、GitHub 只读令牌，以及八个平台的当前页采集。XLSX 由标准库解析，无需 openpyxl；旧 `.doc` 需转换，扫描 PDF 页标为待 OCR，互动只作兴趣线索。
- DeepSeek/OpenAI-compatible、本地 Qwen、PaddleOCR/Faster-Whisper 与可观测性属于可配置集成；真实模型质量需按[路线图](../ROADMAP.md)在授权或合成样本上单独验收，不把开发集分数当成真实准确率。
- 公网部署与本地运行具有不同的安全边界，详见[接入、MCP 与安全](integrations-and-security.md)。

如果文档与代码不一致，以代码和实际运行结果为准，并欢迎通过 Issue/PR 指出具体差异。
