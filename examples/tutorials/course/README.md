# my-careerlens：贯穿练习项目

这是"从空目录到完整 CareerLens"项目课的工作目录。你跟着教程一课一课往里加东西，最后手里有一个能演示、能讲清的完整系统——不是一堆跑完就忘的示例。

## 核心约定

- **一课的产出 = 下一课的输入**。每课把产出写进 `state/`，下一课从 `state/` 读。链不会断。
- **只用 Python 标准库**（除个别需后端依赖的课），不导入 `backend/app`，不依赖真实账号或供应商密钥。
- **可独立重跑**：每课从固定夹具读输入、覆盖式写产出，重跑结果确定。
- **`state/` 不进 git**：那是你本地的工作数据，教程从不提交它。

## 开始之前

```bash
python3 examples/tutorials/course/smoke.py       # 环境自检
```

01/02 是概念课，不需要启动服务；从 04 起按第 09 课启动本机 Demo（默认 Compose）。

## 状态契约表（每课的产出与消费者）

| key | 产出它的课 | 内容 | 消费它的课 |
| --- | --- | --- | --- |
| `overview.json` | 01 | 你自己填的系统四层 + 两存储分工 | 02 |
| `request_map.json` | 02 | 一条请求的分步时序表 | 03 |
| `checks.json` | 03 | 九个里程碑检查卡 | 全书自检 |
| `evidence.json` | 06 | 带 ID 的第一条证据 | 07 |
| `evidence_dedup.json` | 07 | 去重后的证据库 | 08/10 |
| `blocks.json` | 08 | 带位置的解析块 | 10 |
| `ranking.json` | 10 | 手算融合排名结果 | 12 |
| `search.json` | 13 | 三种检索模式对照 | 14/15 |
| `wiki.json` | 15 | 编译出的 Wiki 页 | 16 |
| `profile.json` | 18 | 带 evidence_ids 的画像 | 19/22 |
| `jd.json` | 22 | 结构化岗位要求 | 23 |
| `match.json` | 23 | 匹配分与缺口 | 24 |
| `plan.json` | 24 | 学习周计划 | 25 |
| `session.json` | 30 | 两轮会话记录 | 31 |
| `run.json` | 36 | 一次可重放的 Run | 38/39 |
| `approval.json` | 39 | 审批与 digest | 40 |
| `workbench.json` | 48 | 完整工作台演示结果 | 49 |
| `connector.json` | 51 | 准入演示结果 | 52 |
| `sandbox.json` | 53 | 攻击矩阵对照 | 54 |

> 这张表是链的检查点。写每课时，正文的"产出"字段必须和这里一致；验收时抽查前课产出确实被后课读取。

## 目录

```
course/
├── README.md        本文件
├── state.py         读写 state/ 的标准库helper
├── smoke.py         环境自检
└── state/           你的本地工作数据（gitignore）
```
