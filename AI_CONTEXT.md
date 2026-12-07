# LifeLens 代码导航

S0 基线继承自 CareerLens 第六轮固定提交。LifeLens 的新业务从 S1 开始。原职业功能和历史教程按继承版本保留，版本来源、应用身份及范围见[继承决策](docs/adr/0034-lifelens-foundation.md)。

| 任务 | 入口 |
| --- | --- |
| API、数据和迁移 | backend/app/main.py、backend/app/api/router.py、backend/app/core/config.py、backend/migrations/ |
| 资料与证据 | backend/app/services/source_ingestion.py、backend/app/services/evidence.py、backend/app/ingestion/、backend/tests/ |
| 职业档案与产物 | backend/app/api/routes/career_documents.py、backend/app/services/career_documents.py、backend/app/services/profile_updates.py |
| 岗位与学习 | backend/app/api/routes/learning.py、backend/app/services/jobs.py、backend/app/services/learning_progress.py、backend/app/models/learning.py |
| Agent、模型及工具 | backend/app/runtime/agent/、backend/app/api/routes/agent_internal.py、contracts/ |
| 本机桌面/后台服务 | desktop/scripts/start.ps1、desktop/src-tauri/tauri.conf.json、desktop/src-tauri/src/daemon.rs、backend/app/runtime/daemon/ |
| 隐私、授权与删除 | backend/app/security/auth.py、backend/app/services/privacy.py、backend/app/runtime/index_outbox.py |
| 前端 | frontend/AGENTS.md、frontend/app/、frontend/lib/api.ts、frontend/lib/desktop.ts |
| 检查与验证 | CONTRIBUTING.md、backend/pyproject.toml、frontend/package.json、.github/workflows/quality.yml |
| 个人工作区 S1 契约 | docs/contracts/personal-record-v1.md、docs/contracts/personal-week-v1.md、contracts/personal-record-v1.schema.json |
| 本地个人记录与每周计划 | frontend/app/records/、frontend/app/week/、backend/app/api/routes/personal_records.py、backend/app/api/routes/personal_weeks.py、backend/app/services/personal_record.py、backend/app/services/personal_week.py |
| S2 资料导入与个人档案 | frontend/app/import/、frontend/app/profile/、backend/app/api/routes/personal_imports.py、backend/app/api/routes/personal_profile.py、backend/app/services/personal_import.py、backend/app/services/personal_profile.py、docs/contracts/personal-profile-v2.md |
| S3 目标、决策与共享资源账本 | frontend/app/planning/、backend/app/api/routes/personal_planning.py、backend/app/services/personal_planning.py、backend/app/models/personal_planning.py、docs/contracts/personal-planning-v3.md |
| S4 复盘、产物与选择性迁移 | frontend/app/review/、backend/app/api/routes/personal_reflection.py、backend/app/services/personal_reflection.py、backend/app/models/personal_reflection.py、docs/contracts/personal-review-v4.md |
| S5 发布候选材料 | docs/release/、README.md、CHANGELOG.md、本地交付/S5（工作区外） |
| 第二轮选材与运行级授权 | docs/contracts/personal-source-selection-v6.md、backend/app/runtime/agent/personal_tools.py、backend/app/api/routes/personal_sources.py、frontend/app/agent/personal-briefing.tsx |
| 第二轮整改 Q 矩阵 | docs/release/SECOND_AUDIT_Q_MATRIX.md、backend/tests/test_second_audit_t21.py、backend/tests/test_second_agent_selection.py、backend/tests/test_second_audit_t22.py、backend/tests/test_second_audit_t23.py |
| 第三轮整改 Z 矩阵 | docs/release/THIRD_AUDIT_Z_MATRIX.md、backend/tests/test_third_audit_t31.py、backend/tests/test_third_audit_t31_stream.py、backend/tests/test_third_audit_t32.py、backend/tests/test_third_audit_t32_history.py、backend/tests/test_third_audit_b308.py、backend/tests/test_third_audit_b309.py、backend/tests/test_third_audit_t33.py、backend/tests/test_third_audit_t34.py |
| S7 聊天归档与认知 | backend/app/ingestion/conversations/archive.py、backend/app/services/chat_archive.py、backend/app/services/chat_analysis.py、frontend/app/import/wechat、frontend/app/conversations、frontend/app/insights、docs/contracts/chat-archive-s7.md |

历史技术文档、教程和样例在 docs、tutorials 和 examples。默认排除依赖、缓存、测试产物和数据库。
