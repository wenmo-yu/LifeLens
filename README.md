# LifeLens

LifeLens 是本地优先的个人成长工作台。开发从 Windows 本地场景切入，目标是把个人记录、当前约束、行动计划和复盘连起来。

当前为 S0 工程基线。已有工作台来自 CareerLens，提供资料、画像、岗位、学习、产物及受控运行时。LifeLens 的个人记录与复盘将在 S1 开发。

## 本地运行

使用 Python 3.12、uv、Node.js 和 pnpm。Windows 桌面宿主另外需要 Rust MSVC、Windows SDK 和 WebView2。

~~~powershell
Set-Location backend
uv sync --locked --extra dev
Set-Location ..
pnpm --dir frontend install --frozen-lockfile
.\desktop\scripts\start.ps1 -Python .\backend\.venv\Scripts\python.exe
~~~

桌面源码预览用于合成示例。桌面 API 使用 127.0.0.1:8223。默认数据保存在当前用户的 LifeLens 桌面目录。运行正式验证和本地开发说明见[桌面启动](desktop/README.md)与[贡献指南](CONTRIBUTING.md)。

## 本地 Web 部署

~~~powershell
docker compose up --build
~~~

LifeLens 的本地 Web 使用 localhost:3100，API 使用 localhost:8100。默认 Compose 仅供本机开发。自托管部署使用生产配置、独立凭证和受控网络边界。[部署安全事项](SECURITY.md)

## 继承与许可证

保留 CareerLens 的 MIT 版权，独立记录来源提交和 LifeLens 的应用边界。继承的知识和教学文档用于维护现有职业能力。[继承决策](docs/adr/0034-lifelens-foundation.md) · [MIT 许可证](LICENSE)
