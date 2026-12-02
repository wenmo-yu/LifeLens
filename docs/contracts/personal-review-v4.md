# S4 复盘、产物、上下文包与迁移契约

- 阶段：S4 / L06、L07、L01 对接；基线：S3 实现。
- 业务权威：蓝图 §10、§12.2、§13.4；规范 §4.4、§6.3、§7.1、§18。

## 周期复盘

- `PersonalReview` 按 `(user_id, period_type, period_start, revision)` 保存版本；周起始必须是周一，月起始为 1 日，年起始为 1 月 1 日。
- `input_snapshot` 由确定性服务从目标、决策、计划、周计划与已确认个人陈述构造；数字不由模型生成。
- 资料不足时 `summary` 如实返回 0 与记录数，不编造完成率。用户更新资料后通过 `revision` 接口生成新版本，旧版本保留。
- 修订仅从当前版本开始。同键同内容重试返回既有修订，历史版本上的新修订请求返回冲突。已保存的统计属于其版本快照，更新统计需要生成新版本。
- 自动调度不在本切片开放；蓝图 E02–E04 的调度幂等与补跑仍列为待验证。

## 产物与上下文包

- `PersonalArtifact` 逻辑 `id` 跨版本稳定，`version_id` 是每行主键；编辑保存新版本，不覆盖原事实。
- 支持类型：`review_report`、`personal_manual`、`life_plan`、`decision_memo`、`context_pack`。
- 生成与导出共用同一快照；Markdown 与 JSON 均从 `content` 渲染。
- 上下文包由用户选择当前已确认的一般陈述、目标、决策或已确认复盘。预览接口 `POST /personal/artifacts/context-preview` 返回正文和确认指纹，生成时按同一选择重验来源与版本。输入清单保留参与生成的 ID 与版本。自由文本是否适合分享以用户核对的实际预览为准。
- 产物编辑不会反写档案事实；需要从编辑内容更新事实必须走独立的提案/确认链路（后续阶段开放）。

## 选择性迁移（合成样例限定子集）

- 仅接受用户主动提供的 CareerLens JSON 导出文件，不连接源库、不复制凭证、活动租约、CLI 状态或启用中的调度。
- 本切片支持 `schema_version=1.0` 的受限子集：`profile`（有 name）、`evidence`（有 content）、`learning_progress`（有 skill）。缺失字段与不支持类型进入预览报告，不静默填充。
- 源 ID 到目标记录通过 `uuid5` 稳定映射；`PersonalMigrationBatch` 记录 `source_hash`、映射和状态。重复预览可刷新未提交批次；已提交批次不接受不同内容。
- 提交使用 `PersonalRecord.request_key` 幂等；重复提交不新增副本。失败时不写目标数据，使用者修正后用新 request_key 重新预览。
- **校准边界**：本切片用 `backend/tests/fixtures/careerlens_export_synthetic.json` 合成样例验证。真实导出的版本、字段、附件与文件覆盖尚未校准，正式迁移能力仍需在获得授权脱敏样例后复测。

## 验收映射

E01、E05–E07、G23、A03–A05/H13 的本切片可自动验证部分见 `backend/tests/test_personal_reflection_s4.py`。
周期调度、真实模型产物、完整职业产物回归和真实导出迁移仍按 S5 门禁执行，不在本阶段宣称通过。
