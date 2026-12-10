# M1 实施与组合验收矩阵

基线：`20f5a0d161f90a1ab1e60ae1942ee7341a073bf2`。实施分支：`stage/product-intelligence`。
实施范围：**M1.0–M1.3 + M1.4 隐私/ADR 部分**已落地并通过本地真实构建与测试；M1.4 旧数据回填/旧写入口停写、M1.5 完整 36 项外部组合验收按下方“未完成”如实登记，不冒充通过。

状态口径：`pass`=本轮实际执行并通过；`partial`=代码路径已实现但缺外部条件/完整矩阵；`unchanged`=旧实现已满足且本轮回归通过；`pending`=尚未实施。stub provider 只替代远程网络调用，不绕过 Gateway/Worker/Policy/DB。

## 交付物与命令

| 类别 | 实际内容 | 命令与结果 |
|---|---|---|
| 迁移 | `m1a1b2c3d4e5` 新建 11 张表（Finding/Job 系列），单 head | `alembic heads`=`m1a1b2c3d4e5`；fresh `upgrade head` 通过 |
| 核心服务 | `services/intelligence/{source_refs,findings,adoption,analysis,segment,extraction,worker}.py`、`services/intelligence_capability.py` | Ruff 通过 |
| API | `/api/v1/personal/intelligence` 8 个 canonical 端点 | HTTP 旅程测试通过 |
| 模型 | `models/personal_finding.py`、`models/intelligence_job.py` | 入 `Base.metadata`，`app` 导入通过 |
| 隐私 | `privacy.export_intelligence_data` / `purge_intelligence` | 隐私 24 通过/2 跳过 |
| 前端 | `lib/intelligence.ts`、`insights/page.tsx` 统一候选面板、`api.ts` POST helper | lint 通过；18 单测通过；Web 生产构建通过 |
| 调度 | scheduler 新增独立认知 tick (`_intelligence_once`) | 随后端全量通过 |
| 后端全量 | 805 通过 / 13 跳过，覆盖率 85.63% | `COVERAGE_CORE=sysmon pytest -q --cov --cov-fail-under=78`，270.55s |

## 新增测试与覆盖的验收点

| 测试文件 | 覆盖 ID | 关键断言 |
|---|---|---|
| `test_intelligence_findings.py` | M09/M10/M19/M21/M22 | 精确 span/hash 校验；同证据幂等复用；跨源不合并；确认建单一 Claim；拒绝不建 Claim；越权/伪造引用拒绝 |
| `test_intelligence_api.py` | M09/M13/M22/M34(API 等价) | 生产 HTTP 全链：记录→L0 Finding→capabilities→确认→档案出现→幂等重放；伪造 span 409 |
| `test_intelligence_pipeline.py` | M13/M14/M19/M36 | preview 冻结清单/变更指纹不同；无报告 L2 拒绝；stub provider 经真实 Worker 产出 Finding；L1 只存原句；Attempt 结算、Coverage success |
| `test_intelligence_journeys.py::test_j1_to_confirmed_claim` | J1/M01/M21/M22 | 去掉 skip，真实服务链路：记录→选句→确认→Claim 出现在权威列表；J2–J6 保持通过 |

## M01–M36 状态

| ID | 状态 | 证据/说明 |
|---|---|---|
| M01 | partial | codex/claude/workbuddy/chatgpt 适配已有回归（`test_ai_chat_import_adapters.py`）；本轮未新增真实授权样本 |
| M02 | unchanged | K01/K02/K03/K04 既有回归通过；精确旧键复用仍由 S8 覆盖 |
| M03 | unchanged | import 预览/commit 范围绑定既有测试通过 |
| M04 | unchanged | 暂存终态清理既有回归通过 |
| M05 | unchanged | K03 跨会话不同正文不误删既有回归通过 |
| M06 | partial | 有效来源边解析在 `source_refs._import_item` 实现；A/B 双向撤回完整矩阵未单独重跑 |
| M07 | partial | 身份 CAS/幂等既有 S8 回归通过；A→B→A 本轮未重跑 |
| M08 | partial | record_kind=source_note 参与候选身份判定；混合聊天分流缺专门新反例 |
| M09 | pass | `test_intelligence_findings` / `test_intelligence_api` 越权与伪造引用断言 |
| M10 | partial | emoji/组合字符未逐个测；精确 span/hash 与伪造拒绝已通过，Unicode 边界见下节未完成 |
| M11 | partial | 只有 `subject=self` 进入 Finding/L0；第三方外发在 M1 默认关闭，完整角色混合矩阵未重跑 |
| M12 | partial | L1 只取原句、模态保留；愿望/否定/条件完整分类矩阵未重跑 |
| M13 | pass | 无报告 L2 拒绝、L0/L1 可用、L3 不可用（API + 服务双断言） |
| M14 | partial | preview 指纹绑定版本/身份/模型；source/权限变化后重预览由指纹断言覆盖，账号删除在途栅栏代码存在但无专门集成测试 |
| M15 | partial | 单一 attempt/CAS 领取已实现；两 worker 并发领取的同库争用测试未重跑 |
| M16 | partial | unknown 保守计费与 fence 检查代码存在；超时/重启/迟到结算专项测试未重跑 |
| M17 | partial | 结算前 `check_write_scope(expected_deletion)` 存在；在途删除集成测试未重跑 |
| M18 | pass | `test_intelligence_pipeline` 非法 input_id/伪造引句整片段拒绝，Attempt 仍计费，Coverage 不记成功 |
| M19 | pass | 同证据+span 幂等复用；不同来源独立候选；拒绝不复活 |
| M20 | pending | Finding 写入事务原子性已由单事务设计保证，DB 故障注入未执行 |
| M21 | pass | 记录/导入来源经统一 `findings.create`；旧表新生产数为 0（新代码路径不写 ChatInsight）；访谈来源接口已具备但本轮测试只覆盖两类 |
| M22 | pass | 同 key+同摘要重放；同 key+不同内容 409；只建单一 Claim 实体 |
| M23 | partial | 期望版本断言 + owner 栅栏已实现；事务中途故障注入未执行 |
| M24 | pending | `independent_self_report` edit_mode 在 schema 中声明，独立自述分流实现未完成 |
| M25 | partial | 依赖精确注册到新片段；部分失效/全失效/重核完整矩阵未重跑 |
| M26 | partial | `upsert_from_finding` 保留不相交片段、单调版本；多片段专门反例未新增 |
| M27 | pending | 旧 `/insights/{id}/decision` 尚未委托统一事务（旧读路径保持兼容） |
| M28 | partial | dependency.active 版本精确判定；缺边 fail closed 既有回归通过 |
| M29 | unchanged | 目标/复盘/导出失效消费既有回归通过 |
| M30 | partial | 新表纳入导出/删除；新旧全副本清单与在途栅栏专项未重跑 |
| M31 | partial | fresh `upgrade head` 通过；非空 S7/S8/当前库升级与回滚演练未执行 |
| M32 | pending | 旧深链接/旧 job/task 查询兼容适配未完成 |
| M33 | pending | 维护态重启/备份恢复演练未执行 |
| M34 | partial | API 全链等价旅程通过；真实浏览器 Playwright 操作未完成 |
| M35 | unchanged | J2–J6 7 项旅程测试全部通过；职业/Agent/规划/复盘全量回归通过 |
| M36 | partial | 完整 coverage key 已实现；分段前后增量对比专项未重跑 |

## 未完成项（不得据此宣称 M1 完整完成）

1. M1.4 旧生产写入口（`chat_analysis._store_candidates`、`personal_model.adopt_extraction`、`personal_import.commit_source` 的 `create_proposals`）尚未切换为委托统一 Finding；切换态旧 API adapter 与旧深链接未适配。
2. ChatInsight 历史数据回填 Finding、旧任务 cancel/requires_reauthorize、非空库升级回滚演练（M31–M33）未执行。
3. M20/M23/M24/M25/M26 的故障注入、独立自述分流与多片段专项反例未补齐。
4. M34 真实浏览器操作、M10 Unicode 边界（emoji/组合字符/CRLF）、M15–M17 并发/在途删除、M01 真实授权样本未执行。
5. PostgreSQL 并发/迁移路径与真实模型 L2 质量评测未在本轮执行；L2 代码门禁已 fail-closed 但不代表质量通过。
6. 未开 PR、未合并 main、未发 Release；远端同步待本轮收尾按授权执行。

依据 M1 规范 §13.1，当前状态为 **code_complete（内核） + external_unverified（外部条件）**，不是完整质量验收通过。
