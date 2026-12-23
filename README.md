<div align="center">

# LifeLens

**本地优先的个人成长工作台 —— 把经历、档案、目标、投入与复盘连成一条可核对的链路。**

[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE)
[![Python 3.12](https://img.shields.io/badge/Python-3.12-blue.svg)](backend/pyproject.toml)
[![Backend Tests](https://img.shields.io/badge/backend-970%20passed-brightgreen.svg)](docs/release/RELEASE_NOTES_0.1.0.md)
[![Coverage](https://img.shields.io/badge/coverage-84.60%25-brightgreen.svg)](docs/release/RELEASE_NOTES_0.1.0.md)

[快速开始](#快速开始) · [功能](docs/product-capabilities.md) · [架构](docs/architecture.md) · [用户指南](docs/user-guide.md) · [发布说明](docs/release/RELEASE_NOTES_0.1.0.md)

![LifeLens 目标与计划页：使用合成目标演示周容量与剩余时间](docs/release/assets/weekly-planning.png)

</div>

---

## 为什么是 LifeLens

多数记录工具只存下文字，多数计划工具只堆待办。LifeLens 想解决的是中间那段：**从"我经历过什么"到"我接下来做什么、实际做了多少、复盘得到什么"**，并且每一步都能回答"这条结论从哪来"。

- **本地优先**：数据留在你自己的设备和工作区；桌面端默认用本机身份，不依赖云端账号。
- **证据可核对**：确认的个人陈述绑定具体来源版本；派生内容可回查原文，来源删除会沿依赖链撤回。
- **授权才外发**：任何模型调用都先预览选材与接收方、明确授权，可撤回；结果只落成可编辑草稿，不自动写入事实或激活计划。
- **诚实的能力边界**：模型质量、真实样本、真机验收按证据登记；达不到门禁的能力明确标为不可用，不靠合成测试冒充通过。

## 它能做什么

| 场景 | 入口与产出 |
| --- | --- |
| 记录经历 | 手写记录、事件日期、版本历史；时间线按来源与日期筛选，支持选定导出 |
| 整理资料 | 导入 ChatGPT 聊天导出 JSON/ZIP 与 Markdown，按会话/日期/关键词筛选，区分已采用/已分析/待确认/失败/未分析，本地分批队列、逐条授权 |
| 自我探索 | 离线模板访谈、已选答案的 AI 追问、引用所选记录与目标的个人助手 |
| 管理档案 | 确认/拒绝/撤回陈述，查看个人说明书与受控用途上下文，生成带来源与未知项的可编辑说明书 |
| 安排计划 | 设置时区与周容量，比较经资源校验的本周方案；4–12 周阶段路线可采纳为一周行动草稿 |
| 复盘与导出 | 周/月/年复盘、周期内历史目标版本、Markdown/JSON 产物与来源回查 |
| 职业发展 | 履历、岗位分析、学习路径、职业报告，沿用 CareerLens 的只读继承入口 |

从一个日常记录开始：设置本周容量 → 安排目标 → 记一次实际投入 → 从复盘导出结果。完整路径见[合成资料演示](docs/release/SYNTHETIC_DEMO.md)与[用户指南](docs/user-guide.md)。

## 快速开始

环境：Python 3.12、uv、Node.js 20+、pnpm。Windows 桌面宿主另需 Rust MSVC、Windows SDK 与 WebView2。

### 桌面端（Windows）

~~~powershell
Set-Location backend
uv sync --locked --extra dev
Set-Location ..
pnpm --dir frontend install --frozen-lockfile
.\desktop\scripts\start.ps1 -Python .\backend\.venv\Scripts\python.exe
~~~

桌面默认启用本机身份，API 使用 `127.0.0.1:8223`，数据保存在当前用户的 LifeLens 桌面目录。合成演示使用 `-Demo` 与独立数据目录。详见[桌面启动说明](desktop/README.md)。

### 自托管 Web

~~~powershell
docker compose up --build
~~~

Web 使用 `localhost:3100`，API 使用 `localhost:8100`；通过账号授权进入个人工作区。正式自托管请使用生产配置、独立凭证与受控网络边界，详见[部署安全](SECURITY.md)与[支持矩阵](docs/release/SUPPORT_MATRIX.md)。

### 可选：外部检索服务

如需为选定记录排序，设置 `PERSONAL_RETRIEVAL_BASE_URL` 与 `PERSONAL_RETRIEVAL_API_KEY`，再配置 `PERSONAL_EMBEDDING_MODEL` 或 `PERSONAL_RERANK_MODEL`。服务分别提供 OpenAI 兼容 `/embeddings` 或 Cohere 兼容 `/rerank`。提交前会预览本次查询与记录正文，详见[隐私数据流](docs/release/PRIVACY_DATA_FLOW.md)。

## 架构一览

- **单一业务服务**：桌面与 Web 共用同一套业务服务与 API，避免双份实现漂移。
- **统一证据内核**：Finding/Claim/访谈/复盘共享证据资格与精确版本解析；来源变更沿依赖链传播，失效不会复活旧结论。
- **任务与预算栅栏**：分析任务从预览、授权、租约、计费到回执是一条状态机；预算不足、来源失效、模型或接收方变化都会在派发前 fail-closed。
- **可选模型层**：L0 归档与人工核对始终可用；L1 受限结构试验在模型可用时开放；L2/L3 只有在目标模型通过质量报告后才解锁。

细节见[架构文档](docs/architecture.md)、[数据与其证据](docs/data-and-evidence.md)、[智能体与检索](docs/agent-and-retrieval.md)、[统一契约](docs/evidence/convergence-implementation-matrix.md)。

## 验证与边界

**已自动化验证**：后端 970 通过 / 13 跳过、覆盖率门禁通过、Ruff 全绿、Alembic 单 head；前端 tsc / lint / 22 项单测 / 生产构建 / 桌面端静态导出；浏览器端公开与登录态全链路、320/390/768 多宽度窄屏、Docker Compose 冒烟、Windows 与 Tauri NSIS 构建；主线必需检查全部通过。UI 已升级为 Tailwind v4 + shadcn/ui 风格原语 + Motion 的 Warm Obsidian 全深色设计系统，变更见[变更记录](CHANGELOG.md)。证据见[发布说明](docs/release/RELEASE_NOTES_0.1.0.md)、[场景矩阵](docs/release/SCENARIO_MATRIX.md)与各[质量矩阵](docs/evidence/)。

**明确未通过 / 受限**：本机 `qwen2.5:3b` 真实评测结构解析 100%，但召回 0.59（门禁 0.80）、2 次越权，L2/L3 保持锁定；真机安装到导出、物理窄屏设备、真人试用、真实授权样本、中文 OCR、全局快捷键、正式 Release 资产等按证据登记，不以合成测试冒充通过。逐项清单见[支持矩阵](docs/release/SUPPORT_MATRIX.md)与[发布说明未完成项](docs/release/RELEASE_NOTES_0.1.0.md)。

## 文档

- [用户指南](docs/user-guide.md) · [产品能力](docs/product-capabilities.md) · [API 与配置](docs/api-and-configuration.md)
- [架构](docs/architecture.md) · [数据与其证据](docs/data-and-evidence.md) · [评测与运维](docs/evaluation-and-operations.md)
- [发布说明](docs/release/RELEASE_NOTES_0.1.0.md) · [变更记录](CHANGELOG.md) · [安装与安全](docs/release/INSTALL.md)
- [贡献指南](CONTRIBUTING.md) · [行为准则](CODE_OF_CONDUCT.md) · [安全策略](SECURITY.md) · [路线图](ROADMAP.md)

## 继承与许可

LifeLens 保留 CareerLens 的 MIT 版权，独立记录来源提交与应用边界，继承的知识和教学文档用于维护现有职业能力。详见[继承决策](docs/adr/0034-lifelens-foundation.md)、[MIT 许可证](LICENSE)与[第三方说明](docs/release/THIRD_PARTY_NOTICES.md)。
