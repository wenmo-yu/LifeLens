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
2. 每个周窗口的资源占用合计普通周行动和多目标计划的实际日志与有效剩余预留。暂停、取消或替换计划后，其实际日志仍计入该周。
3. 同一行动通过稳定 ID 去重；一个行动可关联多个目标，实际分钟只计一次。
4. 激活前重读周版本、目标版本、账本版本和全部 active 占用；任一变化返回 409 与最新余量。
5. `available_for_new = 容量 - 实际 - 剩余预留`。实际超时不拒绝、不裁剪，标记 `needs_replan`。
6. 已完成、暂停、取消释放未执行预留，但真实日志与历史计划版本保留。
7. 计划内依赖检查环与缺失前置。截止日期早于计划周窗口返回 `infeasible`。
8. 职业学习步骤仅在用户显式提供目标、分钟和周窗口时进入账本；历史整小时不复制为实际分钟。

## 状态

- 目标：`draft/active/paused/completed/cancelled`。
- 计划使用 `draft/active/paused/superseded/cancelled`。激活限于当前草稿，普通与职业学习激活共用事务。替换限于同一计划版本链的活动行动。
- 幂等：`request_key` 绑定主体和规范内容；同键不同内容返回冲突。
- 取消或结束目标会解除活动排期关系。仍服务其他目标的行动与实际日志保留。隐私删除额外撤回有明确引用的产物及复盘，并从账号导出排除目标正文。
- 历史补记使用 `POST /personal/plans/{id}/progress` 的 `historical: true`。服务验证计划确实经过激活、行动所属周和当前账本版本。补记不改变计划状态。
- `GET /personal/plans/{id}/progress` 读取计划版本链的投入明细。单条更正使用原计划 ID 和投入 ID 走 `PATCH /personal/plans/{id}/progress/{log_id}`，按独立投入版本和账本版本保存。传入 `entry: null` 撤回投入。原值留在修订历史中，撤回后的日志退出账本、时间线和新复盘。

## 决策模型授权

具备管理权限的账号可以预览发给当前模型的决策问题、选项、标准和条件。目标、周计划、档案和原始聊天无需进入该请求。

- `GET /personal/decisions/{id}/model-preview` 返回数据字段、目标地址、模型和额度。
- `POST /personal/decisions/{id}/model-tasks` 需要确认预览指纹。授权绑定账号、发起会话、决策版本、模型地址、额度和策略版本，五分钟内可运行一次。
- `POST /personal/decision-model-tasks/{id}/run` 在发给模型前重新核验。在途响应通过同样的权限与版本检查后才返给页面，用户仍需选择是否采用。
- `POST /personal/decision-model-tasks/{id}/revoke` 撤销任务。模型服务可能保留已收到的内容。审计保留任务状态和服务报告的用量，候选正文只返回给当前请求。
- 隐私删除决策时清除授权、正文和通过决策引用生成的本地产物。桌面快照和恢复把仍可执行的任务标为撤回。

## 验收映射

D01–D10、G09–G12、H06–H10 的本切片可自动验证部分见 `backend/tests/test_personal_planning_s3.py`。
真实 PostgreSQL 事务并发、真实 Tauri 宿主与真实模型候选生成仍按 S5 门禁执行，不在本阶段宣称通过。
