# 0034 LifeLens 继承基线和应用隔离

## 来源和范围

LifeLens 从 CareerLens 第六轮提交 67d02d565e70943223bddd0aefe1669d69e11a9f 分出独立工作树，Git tree 为 ff88ec74c4423413475ff2f9e2ac91368ce02c01。沿用源项目 MIT 许可证和版权声明。保留证据解析、检索、职业工作台、API、Worker、Agent、桌面宿主、测试和教学参考。个人记录与计划从 S1 开发。[来源提交](https://github.com/wenmo-yu/careerlens/commit/67d02d565e70943223bddd0aefe1669d69e11a9f) · [许可证](../../LICENSE)

| 锁定输入 | 来源 Git blob | LifeLens 变更 |
| --- | --- | --- |
| Python backend/uv.lock | 2c43666b0f0f19117e27704a1f75fa972fa93fe2 | 沿用依赖和内部发行包标识 |
| Web frontend/pnpm-lock.yaml | 913bd2e0dff6f94d1c6c33732dc5486a49dd018d | 沿用 |
| Desktop Cargo.lock | e3ed1fbae8ebe8ee57e2ebafeff84b7343393a62 | 更名根包为 lifelens-desktop，第三方不变 |

继承迁移 head 为 a6b5f4c9d321。S0 依赖验证覆盖独立源码环境。NSIS 随包依赖清单随实际构建生成。继承的桌面安装流程对 PDF 采用 pypdf，走独立安装器和第三方许可检查。

## 身份与资源

| 边界 | 默认值及入口 |
| --- | --- |
| 安装和界面 | LifeLens、com.lifelens.desktop、lifelens-desktop.exe，使用独立 Web 与 Windows 图标。Tauri 配置在 desktop/src-tauri/tauri.conf.json |
| 桌面目录 | 当前用户的 LifeLens\Desktop。lifelens.sqlite3 以及该目录的 logs 和 backups 独立管理。源码验收使用显式临时目录 |
| 凭证 | lifelens-desktop-session.dpapi 和 lifelens-desktop-model.dpapi，位于 LifeLens 数据目录。凭证由本机创建，Web 会话存储键单独命名 |
| 后台进程 | lifelens-daemon 管道、Global\LifeLens.Daemon 互斥、每个 daemon 拥有自己的匿名 Job Object，Windows 调度项和 AppContainer 使用 LifeLens 名称 |
| 桌面端口 | 回环 8223。在宿主、静态前端输出、CSP、daemon 及其测试中保持一致 |
| Web 端口 | Web 3100、API 8100、MCP 8101、PostgreSQL 25432、Qdrant 26333/26334，内部容器端口沿用 |
| Web 数据 | Compose 项目 lifelens，使用独立卷、数据库及 lifelens_evidence 集合。生产部署提供独立密钥 |

API 路由、工具协议和职业语义沿用已有契约。继承时以新数据目录运行。选择性导入旧产品资料在后续阶段实现，迁移范围以实际导出文件为依据。完整的双应用安装、升级及卸载使用目标发行资产验收。

## 验证入口

在 backend 运行 uv 冻结安装、Ruff、pytest 和 Alembic。frontend 使用 pnpm 冻结安装、单测、静态检查及生产和桌面构建。Windows 宿主与安装验证入口在 desktop/README.md。质量检查汇总使用 scripts/check_quality_results.py。[贡献指南](../../CONTRIBUTING.md) · [桌面启动](../../desktop/README.md)
