# S3 目标、决策与共享资源账本契约

- 阶段：S3 / L05；基线：S2 提交 `6ed7e6d`。
- 业务权威：蓝图 §9.1–9.5、§6.2a；规范 §4.3、§6.2、§13。

## 字段所有者与调用入口

| 语义 | 权威写入方 | 生产入口 |
| --- | --- | --- |
| 周容量与本周手工行动 | `PersonalWeek` 服务（S1） | `PUT /api/v1/personal/weeks/{week}/capacity`、`PUT .../{week}/plan` |
| 目标 | `PersonalGoal` | `POST/PATCH/DELETE /api/v1/personal/goals` |
| 用户决策 | `PersonalDecision`，只有用户选择能写 `selected_option` | `POST /api/v1/personal/decisions`、`POST .../{id}/choice` |
| 计划版本与行动 | `PersonalPlan`，同一 `logical_key` 可有多个版本，至多一个 active | `POST /api/v1/personal/plans`、`PATCH /api/v1/personal/plans/draft` |
| 资源版本 | `PersonalPlanLedger`，按 `(user_id, week_start)` 每行一个版本 | 所有激活、暂停、恢复、进度写入同一事务递增 |
| 实际投入 | `PersonalPlanLog`，只归属稳定 `action_id` | `POST /api/v1/personal/plans/{id}/progress` |

## 不变量

1. 周容量来自 S1 周计划；计划服务只读，不复制为第二个可编辑容量。
2. 每个周窗口的资源占用为：周行动实际 + 周行动剩余预留 + 所有 active 计划实际 + 剩余预留。
3. 同一行动通过稳定 ID 去重；一个行动可关联多个目标，实际分钟只计一次。
4. 激活前重读周版本、目标版本、账本版本和全部 active 占用；任一变化返回 409 与最新余量。
5. `available_for_new = 容量 - 实际 - 剩余预留`。实际超时不拒绝、不裁剪，标记 `needs_replan`。
6. 已完成、暂停、取消释放未执行预留，但真实日志与历史计划版本保留。
7. 跨计划依赖检查环与缺失前置；截止日期早于计划周窗口返回 `infeasible`。
8. 职业学习步骤仅在用户显式提供目标、分钟和周窗口时进入账本；历史整小时不复制为实际分钟。

## 状态

- 目标：`draft/active/paused/completed/cancelled`。
- 计划：`draft/active/paused/superseded/cancelled`；可行性 `feasible/infeasible/needs_input` 与生命周期分离。
- 幂等：`request_key` 绑定主体和规范内容；同键不同内容返回冲突。
- 隐私：新表已进入 `export_user_data` 与账户注销清理；删除目标需要先从计划解引用。

## 验收映射

D01–D10、G09–G12、H06–H10 的本切片可自动验证部分见 `backend/tests/test_personal_planning_s3.py`。
真实 PostgreSQL 事务并发、真实 Tauri 宿主与真实模型候选生成仍按 S5 门禁执行，不在本阶段宣称通过。
