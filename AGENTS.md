# LifeLens 源码工作规则

- 先读 [AI_CONTEXT.md](AI_CONTEXT.md)，定位生产入口、现有契约和测试。处理前端时遵循 [frontend/AGENTS.md](frontend/AGENTS.md)。
- 以代码与已登记验收为实现依据。保持 CareerLens 继承行为，检查改动的权限、数据生命周期、兼容性和实际入口。
- 保持 LifeLens 的桌面身份、端口、存储和凭证边界。测试用合成资料与隔离目录。
- 完成受影响的验证。提交使用英文类型标记和简体中文描述。范围和验证方式见[贡献指南](CONTRIBUTING.md)。
- 仓库仅保留可共享的源码和说明。开发台账、私人样本和内部验收材料由外层工作区管理。阶段源码推送、PR 和发行按[贡献指南](CONTRIBUTING.md)及当前授权执行。
