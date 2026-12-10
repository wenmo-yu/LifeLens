# M1 正式切换记录（基于 55c7c11e）

## 目标

消除"旧 Worker 已停、旧 API 仍创建无人处理任务"的过渡态，使新旧体系完成一次完整切换：
只有统一 Finding 内核生产认知，旧表仅供历史读取与隐私清理。

## 数据库兼容

- 恢复已发布迁移 `m1a1b2c3d4e5` 到 `d25ca3aa` 的原始内容，不再修改历史迁移。
- 新增独立 revision `m2b2c3d4e5f6`：为 `intelligence_jobs` 增加 `authorization_fingerprint`，
  为 `personal_record_versions` 增加 `material_subject`，为 `chat_insights` 增加
  `migration_state`（回填标记）。
- 三条升级路径实测：全新库、S8 非空库（`b6f0a3c8d142`）、上一版 M1 非空库
  （`m1a1b2c3d4e5`）——均收敛至 `m2b2c3d4e5f6`，历史正文与任务保留。

## 生产入口切换

- `/api/v1/personal/analysis/*`（preview、runs、jobs、control、coverage、insights）
  全部经 `legacy_adapter` 适配为 `IntelligenceJob`；旧 ChatAnalysisJob/Run 不再创建。
  预览指纹绑定当前 token、接收方、预算与删除代次；确认时重算并比对。
- `chat_analysis.process_one` 成为兼容入口，实际调用统一 Worker；Scheduler 只调度统一 Worker。
- `personal_model.adopt_extraction`：认知类候选创建 Finding 并确认；目标类（goal/career/event）
  仍走目标服务，不再产出认知 Claim。
- `personal_import.commit_source(create_proposals)`：改为生成待审核 Finding，不再创建 proposed Claim。
- `chat_analysis._store_candidates` 去掉双写分支；配置开关 `m1_unified_writes` 删除。
- `chat_insight_synthesis`：本地确定性汇总仍保留，但产物只进入 Finding 与 Finding 主题成员。

## Worker 状态机与授权契约

- 领取查询只选择父 Job 可执行的 Unit，暂停/过期任务不再阻塞队列。
- `before_dispatch` 在网络调用前用新事务重验 token、账号删除代次、能力、接收方和来源版本。
- 派发即写 `dispatch_state=sent` 回执；租约过期保留 `unknown` 计费，不盲目重试。
- 迟到结果按当前 `job.revision` 与 fence 判定；暂停/取消/重新授权/删除后不得发布。
- `resume` 不延长原授权；`reauthorize` 必须重算预览并回显指纹，同时推进 revision。
- 预算按整个 Job 结算为实际消耗；Coverage 在预览与授权时真正排除已成功覆盖的片段。

## 消费者与前端

- Inbox、复盘快照、旧洞察读/审/证据/投影/related 路由统一读取 Finding；
  证据注册层、`finding:` 引用、隐私导出/注销覆盖新表。
- 来源删除触发精确依赖失效：Finding 转 `needs_revalidation`/`withdrawn`，
  对应 Claim 撤回，派生目标删除。
- 前端新增完整产品入口：个人记录选择 → 预览外发内容 → 明确授权 → 任务执行 →
  片段进度 → 暂停/继续/取消/重新授权，并与统一候选审核面板联动。
- 资料导入成功后不再跳 `/profile`，改为 `/insights?finding=<id>` 直接定位本次生成的 Finding；
  确认后提供“打开刚确认的正式档案陈述”链接，跳转到 `/profile?claim=<id>` 查看正式 Claim。
  `lib/intelligence.ts` 的 canonical API 路径同时修正为相对 `/api/v1/personal` 的 `/intelligence/*`。

## 历史迁移

`migration.py`：稳定旧 ID→Finding UUID 映射（uuid5）、按 `(created_at,id)` 分页、
内核同源身份去重、审核历史转不可变版本、Claim 关联校验、无有效引文的行隔离并在对账中报告；
新增 `migrate_all`、`reconcile`、`run_upgrade` 与 `--upgrade`/`--reconcile`/`--all` CLI。测试覆盖分页、幂等、历史版本与对账。

正式升级顺序（显式维护命令，不依赖启动时自动回填）：

1. `alembic upgrade head`——只升级结构，到 `m2b2c3d4e5f6`。
2. `python -m app.services.intelligence.migration --owner <user_id> --upgrade --limit 500`——在同一事务内依次执行
   `migrate_all` → `reconcile` → `retire_legacy_runs`；对账不平衡时抛错，旧任务不退役。
3. `python -m app.services.intelligence.migration --owner <user_id> --reconcile`——只读复核。

回填完成前，旧的 `/insights` 读取器在没有对应 Finding 时继续从 `chat_insights` 回退读取，
历史认知不会因结构升级而消失。非空 SQLite 演练从 `b6f0a3c8d142` 升级到单 head，
1 条历史认知映射为 1 条 Finding、1 条有效引文，旧 Run 转 `requires_reauthorize`、
Shard 转 `cancelled`，对账 `balanced=true`；重复执行 `--upgrade` 不新增 Finding，退役计数为 0。

## 验收口径

内部可验证项（构建、反例、组合旅程、非空库升级/对账、备份恢复、在途删除、故障注入、
Playwright 浏览器 E2E）以本轮实际运行结果为准：后端 822 通过/13 跳过、覆盖率 84.76%；
前端 18 单测、lint 与生产构建通过；公开 10 项与登录态 10 项浏览器场景通过；
GitHub `LifeLens required checks` 聚合检查 success（运行 48495233636；首次运行因运行器端口冲突失败的作业已重跑通过）。
真实模型质量、真实授权聊天样本、PostgreSQL 与桌面 Runtime 仍登记 `external_unverified`。
