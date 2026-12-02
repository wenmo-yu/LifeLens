# LifeLens

LifeLens 是本地优先的个人成长工作台，帮助你把个人记录和可用时间变成一周行动，并根据实际投入调整计划。

私有桌面支持个人记录、历史版本、选定记录导出、每周计划、实际投入和周复盘。资料、画像、岗位、学习、职业产物及受控运行时继承自 CareerLens。

当前源码为 S5 发布候选 `0.1.0-rc.2-candidate`，已按授权合并到 `main`（合并提交 `406a2fe`，源码头 `b66bc4a`）。构建快照 `c6bdc7a` 的 Windows x64 安装包已在新装、重装、卸载和 `rc.1` 原地升级中通过；后续源码修复尚未重新打包。自托管 Web 端到端与正式发布仍未取得通过证据，也没有 GitHub Release。[发布候选说明](docs/release/README.md) · [变更记录](CHANGELOG.md)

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

LifeLens 的本地 Web 使用 localhost:3100，API 使用 localhost:8100。Web 工作台提供继承的职业功能，并通过账号授权提供个人记录、资料导入、档案、每周计划、目标与计划、复盘与产物入口；生产 Compose 的 `PERSONAL_WORKSPACE_ENABLED=true` 控制该入口。桌面与 Web 各自使用部署环境中的数据。默认 Compose 用于本机开发，正式自托管使用生产配置、独立凭证和受控网络边界；本机未取得 Docker 下的端到端通过证据。[部署安全事项](SECURITY.md) · [支持矩阵](docs/release/SUPPORT_MATRIX.md)

## 继承与许可证

保留 CareerLens 的 MIT 版权，独立记录来源提交和 LifeLens 的应用边界。继承的知识和教学文档用于维护现有职业能力。[继承决策](docs/adr/0034-lifelens-foundation.md) · [MIT 许可证](LICENSE) · [第三方说明](docs/release/THIRD_PARTY_NOTICES.md)

## 发布候选状态

候选版本与 91 项场景逐项结果见[场景矩阵](docs/release/SCENARIO_MATRIX.md)。安装与升级、隐私数据流、版本记录和合成演示分别见[发布文档](docs/release/README.md)。当前本机有已验证的 `0.1.0-rc.2` 安装包，但它不包含最新源码修复；自托管 Web 端到端与正式发布门禁仍未完成，也没有创建 GitHub Release。不要把源码候选当成正式发布。
