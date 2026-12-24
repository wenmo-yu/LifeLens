# 参与 LifeLens 开发

欢迎提交 Issue 和 Pull Request。变更应从实际用户入口验证；涉及数据库、隐私、契约或安装流程时，请一并检查失败与兼容路径。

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

Windows 上使用锁定的 Python 3.12 环境跑覆盖率时，在 pytest 前执行 `$env:COVERAGE_CORE = 'sysmon'`，以正确记录异步代码执行。

桌面构建和本机 API 验证见[桌面启动](desktop/README.md)。提交前请确认检查命令与改动对应同一版本，共享改动中不包含样本、日志或生成资产里的敏感数据。

## 分支与版本

- `main` 为稳定分支，功能与修复通过 PR 合入。
- 版本采用 SemVer。`vX.Y.Z` 标签用于正式发行，发行前核对工作流、目标提交和安装资产。
- 安全问题请通过维护者的私下渠道反馈，见[安全说明](SECURITY.md)。
