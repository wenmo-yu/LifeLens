# 42 · 模型网关与流式 SSE：模型客户端不是 Agent SDK

第七编开始把前面所有能力接进工作台。第一站是模型网关：CLI 需要模型能力时，不直接连供应商，而是走内部网关的 `/internal/agent/model/complete`。这一课看网关的职责——模型客户端不是 Agent SDK，工具分片怎样装配，为什么这样分层。 [上一课：41 capability 五元组](41-capability五元组与里程碑M5.md) · 下一课：43 持久角色

**对应版本**：按当前 `backend/app/runtime/agent/model.py` 与 `api/routes/agent_internal.py` 核对。
**对应源码**：`backend/app/runtime/agent/model.py`、`backend/app/api/routes/agent_internal.py`、`backend/app/llm/provider.py`。
**前置**：M5 + 第 32 课的模型配置。
**本篇产出**：`state/gateway.json`——网关职责与调用链。

---

## 先把上一课的产出接上

```bash
python3 -c "
import sys; sys.path.insert(0, 'examples/tutorials')
from course.state import read
c = read('capability')
print('接上第 41 课：五元组 =', c['five_tuple'])
"
```

## 第 1 块：为什么不直接连供应商

第 32 课讲了三条模型路线。CLI 若直接连供应商，会有几个问题：

1. **密钥散落**：每个 CLI 进程都要配密钥；
2. **无法统一审计**：模型调用不进业务库；
3. **身份无法校验**：工具调用的权限没法绑定可信上下文。

网关的做法：CLI 拿 capability 调 `POST /internal/agent/model/complete`，网关校验令牌、用配置的 provider 调模型、记录观测、返回结果。**供应商细节只在服务端配置一处**。

<details>
<summary>一张图（网关在链路中的位置）</summary>

```mermaid
%%{init: {"theme":"base","themeVariables":{"fontFamily":"system-ui, sans-serif","fontSize":"14px","lineColor":"#55746c","edgeLabelBackground":"#f4f8f6"},"flowchart":{"nodeSpacing":20,"rankSpacing":26,"curve":"basis"}}}%%
flowchart TB
    accTitle: CLI 经网关调用模型的链路
    accDescr: CLI 持 capability 调内部网关的 model/complete，网关校验令牌后经 provider 调模型，记录观测，把结果返回 CLI；密钥只在服务端配置。
    C["CLI 进程"] -->|"capability"| G["内部网关<br/>model/complete"]
    G --> V["校验 capability"]
    V --> P["provider<br/>Demo/兼容/本地"]
    P --> M["模型服务"]
    G --> O["观测记录"]
    G --> R["结果回 CLI"]
```

**文字版**：CLI 不直连模型，拿 capability 经网关调用；网关校验身份、选 provider、记录观测——密钥与审计集中在服务端。

</details>

## 第 2 块：模型客户端不是 Agent SDK

`model.py` 和 `llm/provider.py` 实现的是"模型协议客户端"——发消息、收 JSON、处理 SSE 流。**它不是 Agent SDK**（不替你管理 Agent 循环、不决定调哪个工具）。

项目红线明确：自研 Agent Core/Harness，不 fork 也不 vendor 别人的 Agent SDK，保留 LangGraph 领域工作流。网关只负责"把模型能力安全地接进来"，Agent 的决策循环由自研代码控制。

这个分层很重要：如果直接用 Agent SDK，SDK 会接管工具选择、循环、状态——那就失去对权限、审计、进程边界的控制了。

## 第 3 块：工具分片怎样装配

`agent_internal.py::model/complete` 接收 CLI 传来的 messages 与 tools 定义，其中：

- tools 来自 `tools.definitions()`（第 28 课的 5 个工具）；
- 网关按角色白名单裁剪（第 43 课）；
- 模型返回的 tool_call 分片要正确拼接（一致性服务器测过这个，第 32 课）。

网关还会过滤工具：只保留在注册表里的（`allowed = {tool["name"] for tool in tools.definitions()}`），CLI 塞进来的未知工具名被丢弃。

**先预测，再核对**：

| 情形 | 预期 |
| --- | --- |
| CLI 传未知工具名 | 被网关过滤 |
| CLI 传带 capability 的请求 | 校验通过才处理 |
| 模型返回分片 tool_call | 客户端正确拼接（一致性测试覆盖） |

## 第 4 块：只改一个变量

**只改的变量**：`retrieval_backend` / provider 配置。

| 配置 | 网关行为 |
| --- | --- |
| Demo | 确定性输出，可复现 |
| 兼容 API | 走外部服务，需网络 |

## 第 5 块：诚实边界

- 网关代码是源码事实；
- 真实供应商调用、真实密钥、真实计费，本课没验证（第 32 课已明确）；
- "模型客户端不是 Agent SDK"是架构决策（ADR + T27 依赖门禁保证没有引入 Pi/OpenAI Agents SDK）。

## 能证明什么 / 不能证明什么

| 档位 | 本课能给出的东西 | 依据 |
| --- | --- | --- |
| 源码事实 | 网关职责、工具过滤、provider 抽象 | `model.py`、`agent_internal.py` |
| 架构事实 | 不用 Agent SDK | ADR、T27 门禁 |
| 未验证 | 真实模型调用质量与成本 | 未验证 |

## 本篇产物 → 被谁用

```bash
python3 -c "
import sys; sys.path.insert(0, 'examples/tutorials')
from course.state import write
write('gateway', {
  'endpoint': '/internal/agent/model/complete',
  'identity': 'capability',
  'not_agent_sdk': True,
  'tool_filter': 'registry names only'
})
print('已写入 state/gateway.json')
"
```

下一课 [43 持久角色](43-持久角色与会话.md) 会看角色怎样冻结配置成快照、工具白名单怎样"只收窄不提权"。

## 下一步

第 43 课拆 `roles.py`：5 个模板、版本字段、allowlist 取交集、撤销自动暂停。
