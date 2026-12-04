# LifeLens 发布候选

本目录记录 S5 发布候选及其验收边界。

## 当前候选

- 第二轮在 PR #14 合并后的 `eb2b83f` 上整改。阶段提交使用 `stage/s5-second-audit` 分支与 `milestone-s5-audit2` 标签追踪。
- 本地安装候选延续 `0.1.0-rc.2` 版本，升级含 Alembic 迁移 `a38f7b9d2604`。候选资产的构建版本和 SHA256 单独记录。
- 产品范围包括 Windows 桌面和自托管 Web。两端共用业务契约，桌面可选择本机工作区或连接服务器。

## 文档索引

| 文档 | 内容 |
| --- | --- |
| [安装与升级](INSTALL.md) | 从源码运行、Windows 安装包构建、升级迁移与校验值核对 |
| [隐私数据流](PRIVACY_DATA_FLOW.md) | 数据位置、导出、删除、上下文包边界 |
| [支持矩阵](SUPPORT_MATRIX.md) | 已验证、待验证与不属于本版阻断项的能力 |
| [场景矩阵](SCENARIO_MATRIX.md) | 蓝图 A01–H16 共 91 项场景的逐项状态 |
| [第二轮组合验收](SECOND_AUDIT_Q_MATRIX.md) | Q01–Q28 修复、证据与真实环境门禁 |
| [版本记录](RELEASE_NOTES_0.1.0-rc.2-candidate.md) | 候选范围、变更与已知边界 |
| [第三方说明](THIRD_PARTY_NOTICES.md) | 许可证与依赖清单的真实来源 |
| [合成演示](SYNTHETIC_DEMO.md) | 不使用真实个人资料的演示路径 |

## 门禁结论口径

第二轮生产 Web 登录态流程与合成模型验收的范围见 Q 矩阵。GitHub Quality Gate 和 Desktop Host 在阶段分支上记录对应提交的状态。正式发行仍需要真实提供者评测、生产部署环境和安装资产验证。
