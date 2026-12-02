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

Windows 上使用锁定的 Python 3.12 环境跑覆盖率时，在 pytest 前执行 `$env:COVERAGE_CORE = 'sysmon'`。此配置让覆盖率工具记录异步恢复后的代码执行，仍按 78% 门槛判断。

桌面构建和本机 API 验证见[桌面启动](desktop/README.md)。检查命令和结果应对应同一目标版本。报告明确写明环境与待验证项。

## 分支与版本

- `main` 为稳定分支。阶段开发从已验证基线分出 `stage/sN-主题`，提交使用如 `feat(personal)` 的英文类型与范围，以及简体中文标题。后续更新稳定分支通过 PR，核对当前提交的检查结果。
- 阶段验收后推送该阶段分支及 `milestone-sN` 附注标签。用 `git ls-remote origin` 核对分支和标签对应提交。修正后的冻结快照追加 `-r2` 等后缀，保留原标签。
- 产品版本独立采用 SemVer。当前 Windows 安装候选为 `0.1.0-rc.1`。`vX.Y.Z` 与 `desktop-vX.Y.Z-rc.N` 用于授权发行，创建前核对工作流、目标提交和安装资产。用户可见变化记录在 [CHANGELOG](CHANGELOG.md)。
- 共享改动前检查样本、日志和生成资产中的敏感数据。内部计划、试用记录和本地数据库留在工作区。安全问题通过维护者的私下渠道反馈。[安全说明](SECURITY.md)
