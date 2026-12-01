# 33 · 里程碑 M4：能干活的 Agent

第五编结束。你从空目录写出最小助手，加了状态图与路由、工具调用、三道门、两轮会话、受控分工、模型配置。这一课串成一次演示，勾上 M4。 [上一课：32 模型配置](32-模型配置Demo兼容API与本地.md) · 下一课：34 为什么需要 Run（第六编开始）

**对应版本**：按本编已产出的 state 文件核对。
**对应源码**：本编涉及的 `graph/`、`runtime/agent/`、`llm/`。
**前置**：26–32 的全部 state 产出。
**本篇产出**：把 `state/checks.json` 的 M4 标为 done。

---

## 第 1 块：盘点本编产出

```bash
python3 -c "
import sys; sys.path.insert(0, 'examples/tutorials')
from course.state import exists
keys = ['graph','tools','answer_gates','session','subagents','model_config']
for k in keys:
    print(('OK  ' if exists(k) else 'MISS'), k)
assert all(exists(k) for k in keys), '有产出缺失，回到对应课补齐'
print('M4 全部产出就位')
"
```

六份产出对应本编六个知识点：

| 产出 | 来自哪课 | 证明什么 |
| --- | --- | --- |
| `graph.json` | 27 | 6 节点 2 条件边、无 checkpoint |
| `tools.json` | 28 | 5 工具、身份不来自模型 |
| `answer_gates.json` | 29 | 硬门 + 软门，仍需人读 |
| `session.json` | 30 | 历史在关系库、画像只提示 |
| `subagents.json` | 31 | 受控分工非自主多 Agent |
| `model_config.json` | 32 | 三层验证，真实模型未验 |

## 第 2 块：做一次"能干活"演示

找一个人演示这条链：

1. 打开 `my-careerlens/agent/minimal.py`：展示最小回路；
2. 打开 `state/graph.json`：说明三类问题走三条路；
3. 打开 `state/tools.json`：指出身份来自服务端不是模型；
4. 打开 `state/answer_gates.json`：说明三道门与"仍需人读"；
5. 打开 `state/session.json`：展示两轮会话与画像只提示。

**先预测，再核对**：

| 要演示什么 | 预期 | 依据 |
| --- | --- | --- |
| 助手能按证据回答吗 | 能（骨架 + 门） | minimal + answer_gates |
| 会乱引用吗 | 硬门拦非法 ID | tools + answer_gates |
| 能记住上一轮吗 | 能，历史在关系库 | session |
| 是自主多 Agent 吗 | 不是，受控分工 | subagents |

## 第 3 块：勾选 M4

```bash
python3 -c "
import sys; sys.path.insert(0, 'examples/tutorials')
from course.state import read, write
c = read('checks')
c['M4']['done'] = True
write('checks', c)
print('M4 已勾选')
"
```

M0–M4 完成。你的系统现在能按证据回答、能多轮、懂分工。但它还缺一样东西：**可靠性**——长任务被中断怎么办？重试会不会重复写？写工具批准一次会不会落库两次？第六编补上这些。

## 能证明什么 / 不能证明什么

| 档位 | 本课能给出的东西 | 依据 |
| --- | --- | --- |
| 本机验证 | 六份产出齐全、演示完成 | 你刚跑的盘点 |
| 你的能力 | 能写出有门的 Agent、理解受控分工 | 本编练习 |
| 未验证 | 真实模型回答质量、真人对话体验 | Demo，**未验证** |

## 本篇产物 → 被谁用

M4 勾选完成。第六编「可靠运行时」会从一次分析请求出发：Run/Step/Event 数据模型、幂等、Worker 租约与 fencing、SSE 持久序号、写工具审批账本、三阶段结算、capability 五元组。

## 下一步

第 34 课「为什么需要 Run」（B5 交付，届时链接补上）会从"同步请求为什么不够"讲起——长任务卡住、网络一断就前功尽弃，Run 就是为这个存在的。
