# 安装与升级

本页描述 S5 候选的安装入口。安装和部署是否通过验收，以该候选的实际构建记录和场景结果为准。

## 从源码运行（Windows 本地工作台）

前置条件：Windows x64、Python 3.12、Node.js、pnpm、WebView2。桌面宿主另需 Rust MSVC 与 Windows SDK；仅运行本机 API 与前端时不需要 Rust。

~~~powershell
Set-Location backend
uv sync --locked --extra dev
Set-Location ..
pnpm --dir frontend install --frozen-lockfile
.\desktop\scripts\start.ps1 -Python .\backend\.venv\Scripts\python.exe
Invoke-RestMethod http://127.0.0.1:8223/health/ready
~~~

本地 API 只监听 `127.0.0.1:8223`。默认数据目录为 `%LOCALAPPDATA%\LifeLens\Desktop`，数据库为 `lifelens.sqlite3`。可用 `-DataDir` 指向隔离目录，用 `-Demo` 启动独立合成演示。

## Windows 安装包

安装包使用 Rust MSVC、Windows SDK 和桌面静态导出产物。每次静态导出使用独立构建目录，成功后更新 `frontend/out`，上一次静态产物留在忽略的构建目录。S5 候选安装器使用版本 `0.1.0-rc.2`。

在有构建工具的环境中，按桌面脚本生成资产后，用带版本标签的资产清单核对 SHA256：

~~~powershell
Get-FileHash -Algorithm SHA256 -Path '.\<实际安装包文件名>'
~~~

校验值必须与同一快照的 `SHA256SUMS.txt` 一致。未签名包会触发系统提示，不要求关闭全局安全设置。没有对应平台资产时不列该资产，也不把源码归档当作 Windows 安装包。

## 自托管 Web

~~~powershell
docker compose -f docker-compose.yml -f docker-compose.production.yml up --build -d
~~~

Web 使用部署环境自己的 PostgreSQL、Qdrant 与账号数据；默认 `docker-compose.yml` 只用于本机开发。生产配置必须使用独立凭证和受控网络边界。`PERSONAL_WORKSPACE_ENABLED=true`（生产 Compose 默认值）会向已登录账号开放个人记录、资料导入、档案、目标计划、复盘与导出；设为 `false` 可关闭 Web 个人工作区。本机无 Docker 引擎，此路径在 S5 候选中保持待验证。

## 升级与迁移

1. 停止 LifeLens 桌面或 Web 服务，备份当前数据目录和数据库；升级前保留可恢复副本。
2. 更新到目标快照后执行数据库迁移。本候选的迁移顺序为 `f1a2b3c4d5e6`（个人档案）→ `9a1b2c3d4e5f`（目标与计划）→ `9b2c3d4e5f6a`（复盘与产物）→ `9c1d2e3f4a5b`（周期复盘调度）→ `ad1e2f3b4c5d`（可恢复访谈）。
3. 启动后读取 `/health/ready`，再按场景矩阵抽查记录、计划、复盘和隐私导出。
4. 升级失败时使用备份回到原版本，并保留失败日志；不要在未核验备份前删除旧库。

## 恢复与回滚

应用不自动覆盖用户另存的导出或备份。恢复时先在隔离目录验证备份可读，再决定覆盖目标目录。来源凭证、活动租约和启用中的调度状态不参与迁移导出；本候选不提供自动回滚安装包，回滚以版本化备份和旧版本资产为准。
