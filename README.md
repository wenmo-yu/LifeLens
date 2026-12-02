# LifeLens

LifeLens 是本地优先的开源个人成长工作台。整理经历和个人档案，按实际可用时间安排目标与行动，再根据投入复盘。

## 输入、行动与产出

| 任务 | 当前入口与产出 |
| --- | --- |
| 保存经历 | 手写记录，可选事件日期，保留版本。时间线可按来源与日期筛选，支持选定记录导出 |
| 整理资料 | 预览 ChatGPT 聊天导出 JSON 或受支持的 ZIP，以及 Markdown。主分支用户发言可生成逐条审核的候选 |
| 管理档案 | 确认、拒绝或撤回陈述，查看当前个人说明书和受控用途的上下文 |
| 安排计划 | 设置周容量和目标，激活经资源校验的多目标计划，记录实际用时 |
| 复盘和导出 | 周、月、年复盘及版本化 Markdown / JSON 产物。选择性上下文包逐项选择，保存前预览正文 |
| 职业发展 | 履历、岗位分析、学习路径、职业报告和受控运行时沿用 CareerLens 的入口 |

可以从一条日常记录开始，在每周计划设置可用分钟，安排一个目标并记录一次实际投入，最后到复盘与产物查看统计和导出。个人复盘和产物使用确定性汇总与模板。真实模型语义提取、动态访谈和自动生成多路径计划仍待集成验收。[合成资料演示](docs/release/SYNTHETIC_DEMO.md)

## Windows 桌面和自托管 Web

桌面和 Web 使用同一套业务服务，分别使用部署环境中的数据。历史 Windows x64 发布候选完成过新装、重装、卸载和原地升级验证，最新源码仍需重新打包。生产 Web 自托管与正式发布待验收。[发布候选说明](docs/release/README.md) · [变更记录](CHANGELOG.md)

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

## 继承与许可证

保留 CareerLens 的 MIT 版权，独立记录来源提交和 LifeLens 的应用边界。继承的知识和教学文档用于维护现有职业能力。[继承决策](docs/adr/0034-lifelens-foundation.md) · [MIT 许可证](LICENSE) · [第三方说明](docs/release/THIRD_PARTY_NOTICES.md)

## 发布候选状态

候选版本、安装与升级、隐私数据流和逐项验收结果见发布文档。[发布候选文档](docs/release/README.md) · [场景矩阵](docs/release/SCENARIO_MATRIX.md)
