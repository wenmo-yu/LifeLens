# 业务权威与调用点矩阵（收敛实施记录）

基线：`fca05c9`（PR #22 合并后）。本文件记录《全系统业务契约与最终收敛实施总规范》K01–K29 各项的处置状态与真实调用点，作为唯一收敛台账，不再另建规范。

状态口径：**已修复并回归** = 代码改动 + 针对性/全量回归通过；**已核查保留** = 源码确认当前实现已满足，无需改动；**未完成** = 本轮未实施，按真实缺口如实列出，不宣称已闭合。

## 一、已完成（A 因果链 + B/C 关键项）

| 编号 | 处置 | 真实调用点 / 实现 |
|---|---|---|
| K03 | 已修复并回归 | `intelligence/adoption.py::decide` 现用 `versions[-1]`（本次新片段）登记 approved 证据，不再用 `versions[0]`（可能是保留片段）。 |
| K04 | 已修复并回归 | `personal_profile.py::upsert_from_finding` 对保留片段按 `src_revision` 调用 `personal_dependency.clone_edges` 继承合法边；`_supersede`、`decide_claim`、`flag_source_claims` 复制片段时同步克隆边并保留 `provenance`。 |
| K05 | 已修复并回归 | `personal_profile.py::_validate_sources` 的 `finding` 分支只接受 `confirmed`，`needs_revalidation` 不再通过确认。 |
| K06 | 已修复并回归 | `PersonalClaimVersion`/`PersonalFindingVersion` 新增持久化 `provenance` 列（迁移 `m6a1b2c3d4e5`，nullable 兼容旧行）。`provenance_of` 区分 `manual:`/`finding:`；`eligibility` 以对象持久化 provenance 为准，派生族（derived/model_derived/…）严格，`legacy_unknown` 仅对 NULL 旧行兼容。 |
| K07 | 已修复并回归 | 生产写入显式声明：`create_claim`→manual_independent/model_derived；`upsert_from_finding`→model_derived（独立自述 manual_independent）；`findings.create` 的 FindingVersion→model_derived。 |
| K09 | 已修复并回归 | `findings.invalidate_sources` 的 remaining 以 `~and_(kind, id)` 精确排除；并对**全部 revision** 的失效节点 citation 置 invalidated，避免历史 citation 残留 active。 |
| K10 | 已修复并回归 | `findings.erase_finding_bodies` 对**引用被擦来源的每个版本**无条件擦正文（不再以“还有其他 support”保留混合正文），符合 INV09 保守规则；独立自述与真实行动不经 Finding，天然保留。 |
| K11 | 已修复并回归 | `personal_profile.withdraw_source_claims` 只关闭引用该来源的**片段**并失效其下游边、保留历史；仅当 claim 无剩余 live 片段才软删；其他独立片段不受影响。 |
| K02 | 已修复并回归 | `personal_model.adopt_plan` 不再重置 `evidence_version="1"` 或整体覆盖 `input_revision_set`；保留稳定 evidence_version 并合并业务约束证据，避免覆盖内容编辑已继承的权威。 |
| K13 | 已修复并回归 | `action_drafts.verify_generation_receipt` 必须匹配本次采纳的 `manifest_fingerprint` 与任务记录的 fingerprint；缺 `generated_refs` 拒绝；建议版本以服务端记录为准（客户端仅作对照）。 |
| K14 | 已修复并回归 | `personal_model.adopt_plan` 清理 `saved_result` 前写入 body-free `generation_receipt`（task/operation/fingerprint/evidence/suggestion_revision），后续可核验。 |
| K08 | 已修复并回归 | `source_changes.propagate` 的 correct/reclassify 对任意非空精确版本 `invalidate_edge`（不再仅 decimal），非匹配即 0 行，不会过失效。 |

## 二、已核查保留（源码确认满足）

- `personal_dependency.invalidate/invalidate_edge`：按 `(kind,id,version)` 精确传播，已满足 INV08。
- `personal_dependency.assert_registered`：非空 manifest 逐条精确匹配 active 边，已满足。
- `analysis`/`synthesis` 已有 per-unit `unit_digests`、L3 `payload_digest` 与授权指纹绑定、授权版本 Unit 唯一约束（PR #19–#22）。

## 三、未完成（如实列出，未宣称闭合）

| 编号 | 现状 | 原因 |
|---|---|---|
| K01 | 旧计划无 `evidence_version` 时 `evidence_version()` 回退 `"1"`；边绑 2/3 的旧计划会被判 `needs_review`（保守 fail-closed，不是数据损坏）。 | 需专门 data migration（F5）按历史边/回执确定稳定版本，且要非空库演练；本轮未做。 |
| K12 | 隐私擦除的派生副本范围（FindingDecision/Effect、Job snapshot、AgentRun payload/result、复盘快照、缓存/导出临时）尚未逐副本清理，仅覆盖 FindingVersion 正文与 Claim 片段。 | 需逐副本审计与事务化清理，改动面大。 |
| K15–K17 | L1/L2 `JobPreviewRead` 未返回每分片遮盖正文；`outbound.digest` 仍只覆盖 items 不含 system prompt/schema/完整参数；`extraction.validate` 未消费 redaction_map。 | 需 API schema/前端授权面板/渲染器统一改造。 |
| K18/K19/K20 | 预算按 reserve 粗估，未按真实 token 上界预留；预派发失败分支未统一聚合父状态；控制/结算锁顺序未统一。 | 需 worker 状态机重构与真实 tokenizer。 |
| K21/K22 | `_verify_refs` 仍直接调原文 resolver；Agent 非 Claim manifest refs 版本用 "0"。 | 需与 evidence policy 统一并贯穿 Agent。 |
| K23/K24–K26 | 旧 adapter mode、L3 独立性、召回池范围、访谈/复盘统一未处理。 | 未实施。 |
| K27–K29/F | 历史迁移状态机、账户恢复/备份/旧路由、非空库升级序列未完成。 | 需 F 工作包完整设计。 |
| §7 前端 | L3 授权面板仍只显示数量；未改为可查看分片正文。 | 前端改造未做。 |

## 四、验证事实

本轮改动后：后端 855 通过 / 13 跳过、覆盖率 83.92%、Ruff 全绿、Alembic 单 head `m6a1b2c3d4e5`；前端 lint/18 单测/构建通过；Playwright 登录态 13/13。迁移 `m6a1b2c3d4e5` 为 nullable 加列，空库与旧库均可升级。

> 说明：本文件不把“测试通过”等同“规范全部闭合”。第三节为真实剩余缺口，后续按规范以完整业务调用链继续，不以弱化权限或恢复旧写入维持表面可用。
