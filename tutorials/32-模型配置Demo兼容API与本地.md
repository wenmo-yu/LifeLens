# 32 · 模型配置：Demo、兼容 API 与本地，什么时候该接真实模型

前几课的助手用的模型从哪来？这一课拆 `llm/provider.py`：Demo、OpenAI 兼容 API、本地模型三条路线，以及一致性服务器怎样测传输语义而**不是**供应商质量。最后老实标注：真实供应商账号的端到端验收，本教程没做。 [上一课：31 Coordinator 与子 Agent](31-Coordinator与子Agent.md) · 下一课：33 里程碑 M4

**对应版本**：按当前 `backend/app/llm/provider.py` 与 `backend/tools/openai_conformance_server.py` 核对。
**对应源码**：`backend/app/llm/provider.py`、`backend/tools/openai_conformance_server.py`、`backend/tests/test_agent_model_conformance.py`。
**前置**：第 31 课的 `state/subagents.json`。
**本篇产出**：`state/model_config.json`——三种路线的对照与边界。

---

## 先把上一课的产出接上

```bash
python3 -c "
import sys; sys.path.insert(0, 'examples/tutorials')
from course.state import read
s = read('subagents')
print('接上第 31 课：受控分工 =', s['orchestration'])
"
```

## 第 1 块：三条模型路线

`provider.py` 定义了 `LLMProvider` 协议和几个实现：

| Provider | 类 | 特点 |
| --- | --- | --- |
| Demo | `DemoProvider`（第 54 行） | 确定性输出，无需密钥，可复现 |
| OpenAI 兼容 | `OpenAICompatibleProvider`（第 70 行） | 走 `AI_PROVIDER` / `AI_BASE_URL` / `AI_MODEL` 配置 |
| 本地 | 同上，配 Ollama 等兼容端点 | 无需云密钥 |

`_get_llm_provider_for(role, model)`（第 212 行）按角色选 provider。还有 `MODEL_ROLE_BINDINGS` 这样的配置，让不同角色（画像抽取、JD 解析、Agent）用不同模型。

`DemoProvider.diagnostics()` 返回 `{"provider": "demo", "model": "deterministic", "fallback": False, "status": "demo"}`——明明白白告诉你"这是 demo 模式"。这种诚实标注贯穿全项目。

**先预测，再核对**：

| 说法 | 对不对 | 依据 |
| --- | --- | --- |
| Demo 模式需要 API key | 错 | 确定性输出，无需密钥 |
| 兼容 API 能接 DeepSeek 等 | 对 | 走 OpenAI 兼容协议 |
| 三种路线的输出质量一样 | 错 | Demo 是示意，本地/真实模型各异 |
| 默认配置会用真实供应商 | 错，默认 Demo | 可复优先 |

## 第 2 块：model_fallback——失败时诚实降级

```python
def model_fallback(provider, error, stage) -> dict:
    return {
        "provider": "demo",
        "requested_provider": provider.diagnostics.get("provider", "unknown"),
        "requested_model": provider.diagnostics.get("model", "unknown"),
        ...
    }
```

模型调用失败时不静默，而是降级到 Demo 并**记录原本请求的是什么**。这样诊断信息里能看出"这次其实是 fallback"，不会把 Demo 结果当成真实模型结果汇报。

这是第 20 课那条"诚实标注基线"在模型层的体现。

## 第 3 块：一致性服务器测什么

`backend/tools/openai_conformance_server.py` 是个 fixture server，文档字符串写得很清楚：它消费 SSE `data:` 帧、`choices[].delta`、`usage`、`[DONE]`，**能注入必须处理的失败模式**：429、5xx、慢响应、缺 usage、工具调用分片。

模式通过路径段切换：`server_error`、`slow`、`no_usage` 等。

它测的是**传输语义**：

- 模型客户端能不能正确解析 SSE 流；
- 遇到 429 会不会重试；
- 遇到 5xx 会不会报错；
- 工具分片会不会拼错；
- 缺 usage 时会不会崩。

跑法（在后端目录）：

```bash
python -m pytest tests/test_agent_model_conformance.py -q
```

**关键区分**：一致性服务器**不能**证明：

- 真实 DeepSeek/OpenAI 的回答质量；
- 真实账号的限流与计费行为；
- 真实模型的语义理解能力。

它只是用可控的假服务器，验证客户端对协议的处理是对的。把"一致性服务器通过"说成"真实模型验收通过"是常见误读，教程必须堵住。

## 第 4 块：什么时候该接真实模型

| 场景 | 建议 |
| --- | --- |
| 学习流程、跑通链路 | Demo 足够，可复现 |
| 调试协议、失败处理 | 一致性服务器 |
| 评估真实回答质量 | 需要真实供应商账号 + 真人评估 |
| 本项目教程 | **只用 Demo + 一致性服务器** |

教程按最后一行执行。所有涉及真实模型质量的说法都标"未验证"。

<details>
<summary>一张图（三层验证各管什么）</summary>

```mermaid
%%{init: {"theme":"base","themeVariables":{"fontFamily":"system-ui, sans-serif","fontSize":"14px","lineColor":"#55746c","edgeLabelBackground":"#f4f8f6"},"flowchart":{"nodeSpacing":20,"rankSpacing":26,"curve":"basis"}}}%%
flowchart TB
    accTitle: Demo、一致性服务器与真实模型三层验证
    accDescr: Demo 验证流程可复现，一致性服务器验证协议处理正确，真实模型验证回答质量；前两层机器可验，第三层需真实账号与真人评估，教程只做前两层。
    D["Demo Provider"] --> V1["验证：流程可跑、输出确定"]
    C["一致性服务器"] --> V2["验证：SSE/重试/错误码/分片"]
    R["真实供应商"] --> V3["验证：回答质量与成本"]
    V1 --> M["教程范围"]
    V2 --> M
    V3 --> U["未验证（需真实账号+真人）"]
```

**文字版**：教程做前两层机器验证，第三层真实模型质量明确未验证——这是诚实的边界划分。

</details>

## 第 5 块：只改一个变量

**只改的变量**：把一致性服务器切到 `no_usage` 模式。

| 模式 | 客户端表现 | 验证点 |
| --- | --- | --- |
| 正常 | 有 usage 字段 | 基线 |
| `no_usage` | 缺 usage | 客户端不崩、有降级 |
| `server_error` | 返回 5xx | 正确报错/重试 |

## 能证明什么 / 不能证明什么

| 档位 | 本课能给出的东西 | 依据 |
| --- | --- | --- |
| 本机验证 | 一致性测试可跑、失败模式被处理 | `test_agent_model_conformance.py` |
| 源码事实 | 三 Provider、fallback 记录、注入模式 | `provider.py`、conformance server |
| 未验证 | 真实供应商质量、限流、计费 | **未验证**，需真实账号 |

## 本篇产物 → 被谁用

```bash
python3 -c "
import sys; sys.path.insert(0, 'examples/tutorials')
from course.state import write
write('model_config', {
  'providers': ['demo','openai_compatible','local'],
  'default': 'demo (reproducible)',
  'conformance_tests': 'transport semantics only',
  'real_provider_e2e': 'NOT verified'
})
print('已写入 state/model_config.json')
"
```

下一课 [33 里程碑 M4](33-里程碑M4能干活的Agent.md) 会验收第五编：你的助手能按证据回答、不乱引用、能多轮、懂分工。

## 下一步

第 33 课勾上 M4，然后第六编进入「可靠运行时」——Run、幂等、租约、SSE、审批，让这个能干活的助手扛住重试和中断。
