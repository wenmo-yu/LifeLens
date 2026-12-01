# 参与 LifeLens 开发

先读 [AGENTS.md](AGENTS.md) 与 [AI_CONTEXT.md](AI_CONTEXT.md)。变更应从实际用户入口验证。业务契约、数据库、隐私和安装变更同时记录受影响的失败与兼容路径。

## 本地检查

~~~powershell
Set-Location backend
uv sync --locked --extra dev
.\.venv\Scripts\ruff.exe check --config pyproject.toml . ../examples/tutorials
.\.venv\Scripts\python.exe -m pytest -q --cov --cov-fail-under=78
.\.venv\Scripts\python.exe -m alembic heads
Set-Location ../frontend
pnpm install --frozen-lockfile
pnpm lint
pnpm test
pnpm build
pnpm build:desktop
~~~

桌面构建和本机 API 验证见[桌面启动](desktop/README.md)。检查命令和结果应对应同一目标版本。报告明确写明环境与待验证项。

提交使用如 chore(runtime) 的英文类型与范围，以及简体中文标题。共享改动前检查样本、日志和生成资产中的敏感数据。安全问题通过维护者的私下渠道反馈。[安全说明](SECURITY.md)
