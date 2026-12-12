# LifeLens

LifeLens 是本地优先的开源个人成长工作台。整理经历和个人档案，按实际可用时间安排目标与行动，再根据投入复盘。

![LifeLens 目标与计划页，使用合成目标演示周容量和剩余时间](docs/release/assets/weekly-planning.png)

## 输入、行动与产出

| 任务 | 当前入口与产出 |
| --- | --- |
| 我的主页 | `/home` 读取待确认资料、本周余额、进行中目标、未完成行动、最近洞察与经历；读取失败与实际零值分开显示，不生成虚假评分 |
| 保存经历 | 手写记录，可选事件日期，保留版本。时间线可按来源与日期筛选，支持选定记录导出 |
| 整理资料 | 预览 ChatGPT 聊天导出 JSON 或受支持的 ZIP，以及 Markdown。按会话、日期、关键词筛选消息，区分已采用/已分析/待确认/失败/未分析，提供本地分批队列，仍逐条授权 |
| 自我探索 | 离线模板访谈、已选答案的 AI 追问和陈述提取，以及可续问、可恢复、引用所选记录与目标的个人助手 |
| 管理档案 | 确认、拒绝或撤回陈述，查看当前个人说明书和受控用途的上下文；可生成带来源与未知项的可编辑 AI 个人说明书 |
| 安排计划 | 设置工作区时区、周起始和可用时间，比较经资源校验的本周方案；阶段路线可对比 4–12 周并把采纳路线的一周行动生成草稿 |
| 复盘和导出 | 周、月、年复盘、周期内历史目标版本和 Markdown / JSON 产物；阅读态、来源回查、版本与已保存版下载分开呈现 |
| 职业发展 | 履历、岗位分析、学习路径、职业报告和受控运行时沿用 CareerLens 的入口 |

可以从日常记录开始，设置本周容量、安排目标并记一次实际投入，再从复盘导出结果。配置受支持的模型后，手工任务可预览、授权与撤回。排程可单独授权发送周期统计，AI 建议由用户核对。模型质量和费用以所配置的服务为准。[合成资料演示](docs/release/SYNTHETIC_DEMO.md)

个人说明书、规划报告和决策备忘录提供可编辑的结构化事实汇总。可选的 AI 说明书、阶段路线、决策分析和复盘建议都沿用同一套选材、预览、授权与恢复链路；已确认事实由本地程序从授权快照生成，模型只产出带来源的洞察和未知项。结果只保存为可编辑草稿，不自动写入事实或激活计划。选材缓存只保存引用并按账号隔离，退出即清理；产物来源链接绑定具体版本。周期统计以工作区记录为准。

## Windows 桌面和自托管 Web

Windows 桌面和自托管 Web 使用同一套业务服务。桌面默认使用本机工作区，也可以连接已有的 Web 服务。Web 生产构建已通过登录态个人工作台验收。生产环境隔离、模型评测和安装候选状态见发布材料。[用户使用说明](docs/user-guide.md) · [发布候选说明](docs/release/README.md) · [变更记录](CHANGELOG.md)

## 本地运行

使用 Python 3.12、uv、Node.js 和 pnpm。Windows 桌面宿主另外需要 Rust MSVC、Windows SDK 和 WebView2。

~~~powershell
Set-Location backend
uv sync --locked --extra dev
Set-Location ..
pnpm --dir frontend install --frozen-lockfile
.\desktop\scripts\start.ps1 -Python .\backend\.venv\Scripts\python.exe
~~~

桌面默认启用本机身份，API 使用 127.0.0.1:8223。数据保存在当前用户的 LifeLens 桌面目录。个人记录和计划在左侧工作台中打开。合成演示使用 -Demo 和独立数据目录。[桌面启动](desktop/README.md) · [贡献指南](CONTRIBUTING.md)

## 本地 Web 部署

~~~powershell
docker compose up --build
~~~

LifeLens 的本地 Web 使用 localhost:3100，API 使用 localhost:8100。通过账号授权进入个人工作区，生产 Compose 的 `PERSONAL_WORKSPACE_ENABLED=true` 控制该入口。默认 Compose 用于本机开发，正式自托管使用生产配置、独立凭证和受控网络边界。[部署安全事项](SECURITY.md) · [支持矩阵](docs/release/SUPPORT_MATRIX.md)

如需在个人助手中为选定记录排序，设置 `PERSONAL_RETRIEVAL_BASE_URL` 和适用的 `PERSONAL_RETRIEVAL_API_KEY`，再填写 `PERSONAL_EMBEDDING_MODEL` 或 `PERSONAL_RERANK_MODEL`。服务分别提供 OpenAI 兼容的 `/embeddings` 或 Cohere 兼容的 `/rerank`，路径拼接在配置的基础地址之后。提交前预览本次查询和记录正文。[隐私数据流](docs/release/PRIVACY_DATA_FLOW.md)

## 继承与许可证

保留 CareerLens 的 MIT 版权，独立记录来源提交和 LifeLens 的应用边界。继承的知识和教学文档用于维护现有职业能力。[继承决策](docs/adr/0034-lifelens-foundation.md) · [MIT 许可证](LICENSE) · [第三方说明](docs/release/THIRD_PARTY_NOTICES.md)

## 发布候选状态

候选版本、安装与升级、隐私数据流和逐项验收结果见发布文档。[发布候选文档](docs/release/README.md) · [场景矩阵](docs/release/SCENARIO_MATRIX.md) · [第二轮组合验收](docs/release/SECOND_AUDIT_Q_MATRIX.md) · [第三轮组合验收](docs/release/THIRD_AUDIT_Z_MATRIX.md) · [第四轮产品价值验收](docs/release/FOURTH_AUDIT_W_MATRIX.md)

## 架构收敛

整体架构与业务链路收敛的统一契约、调用点清单和逐项实施记录见架构文档。[收敛实施矩阵](docs/evidence/convergence-implementation-matrix.md) · [产品智能 ADR](docs/contracts/product-intelligence-adr.md) · [用户使用说明](docs/user-guide.md)
