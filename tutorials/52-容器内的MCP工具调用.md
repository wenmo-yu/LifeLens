# 52 · 容器内的 MCP 工具调用：stdio JSON-RPC 与可判定错误

第 51 课的准入通过后，这一课看真正的执行：工具怎样在 AppContainer 内用 stdio JSON-RPC 调用、结果怎样限制为 text-only、失败怎样变成可判定的错误码。 [上一课：51 MCP 连接器准入](51-MCP连接器准入.md) · 下一课：53 AppContainer 沙箱

**对应版本**：按当前 `backend/app/runtime/agent/mcp_client.py` 与 `mcp_execution.py` 核对。
**对应源码**：`backend/app/runtime/agent/mcp_client.py`、`mcp_execution.py`、`backend/tools/mcp_sandbox_e2e.py`、`docs/evidence/mcp-sandbox-e2e.json`。
**前置**：第 51 课的 `state/connector.json`。
**本篇产出**：`state/mcp_exec.json`——调用与错误码对照。

---

## 先把上一课的产出接上

```bash
python3 -c "
import sys; sys.path.insert(0, 'examples/tutorials')
from course.state import read
c = read('connector')
print('接上第 51 课：admit 纯判定 =', c['admit_is_pure'])
"
```

## 第 1 块：stdio JSON-RPC 握手

`mcp_client.py` 实现标准 MCP 客户端：启动外部 server 子进程，通过 stdin/stdout 交换 JSON-RPC 消息。

流程：
1. `initialize` 握手，协商协议版本与能力；
2. `tools/list` 拿工具清单；
3. `tools/call` 调用具体工具；
4. 解析响应，处理 `isError`。

**为什么 stdio**：本地子进程的简单通信方式，不需要网络端口。配合 AppContainer 隔离（第 53 课），子进程在一个受限环境里跑。

限制：消息大小有上限（`MAX_` 常量），响应里的 `content` 只取 text 部分——这就是 text-only 边界。外部 server 返回图片、二进制资源，不会直接进模型上下文。

## 第 2 块：admit 之后的 execute

`mcp_execution.py` 把准入与执行接起来：

1. 解析 `namespace.tool` 全限定名；
2. 查 connector（按调用方 user_id 隔离）；
3. 调 `admit()` 判定——未准入返回具体拒绝码；
4. 准入后，检查沙箱可用性；
5. 有沙箱则经 `mcp_client` 执行；无沙箱则明确返回 `execution_unavailable`——**不伪造结果**。

这套设计的关键：准入判定是真实的（第 51 课），执行边界是明确的（有沙箱才执行）。

## 第 3 块：可判定的错误码

执行层把失败分成明确的码：

| 错误 | 含义 | 触发 |
| --- | --- | --- |
| `tool_timeout` | 调用超时 | server 不响应 |
| `tool_protocol_error` | 协议错误 | JSON-RPC 格式不对 |
| `tool_failed` | 工具执行失败 | `isError=true` 或异常 |
| `execution_unavailable` | 无沙箱 | 环境不支持 |

**为什么要细分**：模型客户端遇到不同错误要有不同处理——超时可能重试，协议错误说明版本不兼容，工具失败要读错误消息。笼统的"调用失败"让诊断无从下手。

一致性服务器（第 32 课）测过客户端对 429/5xx/慢响应的处理，这套错误码是那套处理在 MCP 场景的延伸。

**先预测，再核对**：

| 情形 | 错误码 |
| --- | --- |
| 外部 server 卡住不回 | tool_timeout |
| 返回格式错误的 JSON-RPC | tool_protocol_error |
| 工具主动返回错误 | tool_failed |
| 不在 Windows/无 AppContainer | execution_unavailable |

<details>
<summary>一张图（MCP 工具调用链）</summary>

```mermaid
%%{init: {"theme":"base","themeVariables":{"fontFamily":"system-ui, sans-serif","fontSize":"14px","lineColor":"#55746c","edgeLabelBackground":"#f4f8f6"},"flowchart":{"nodeSpacing":20,"rankSpacing":26,"curve":"basis"}}}%%
flowchart TB
    accTitle: MCP 工具从准入到执行的链路
    accDescr: 全限定工具名经 admit 判定，未准入返回拒绝；准入后检查沙箱可用，可用则在 AppContainer 内用 stdio JSON-RPC 调外部 server，结果限 text-only，失败按错误码分类。
    T["namespace.tool"] --> AD["admit 判定"]
    AD -->|deny| DENY["拒绝码"]
    AD -->|allow| SB{"沙箱可用？"}
    SB -->|否| EU["execution_unavailable"]
    SB -->|是| EX["AppContainer 内 stdio JSON-RPC"]
    EX --> TX["text-only 结果"]
    EX --> ERR["分类错误码"]
```

**文字版**：准入→沙箱检查→（有沙箱）stdio 调用→text-only 结果或分类错误；无沙箱明确不可用，不伪造。

</details>

## 第 4 块：跑 e2e 实验

`backend/tools/mcp_sandbox_e2e.py` 用项目自带的 fixture server 跑：

- `fixture.echo` — 正常调用；
- `fixture.boom` — 工具失败；
- 旧指纹调用 — 被拒。

证据在 `docs/evidence/mcp-sandbox-e2e.json`。

**注意（诚实边界）**：这是本机 fixture + AppContainer 的机器验证，证明"执行路径与错误码按设计工作"。它不证明真实第三方 MCP server 的兼容性，也不代表真人验收。

## 第 5 块：只改一个变量

**只改的变量**：调用 `fixture.boom` 代替 `fixture.echo`。

| 工具 | 结果 |
| --- | --- |
| fixture.echo | 返回 text 结果 |
| fixture.boom | tool_failed，带错误消息 |

## 第 6 块：诚实边界

- 调用链与错误码是源码事实，有 e2e 证据；
- 真实第三方 server、真实网络、真实沙箱攻击测试，本课没做；
- text-only 边界是代码保证，不等于所有内容都安全（提示注入仍需注意）。

## 能证明什么 / 不能证明什么

| 档位 | 本课能给出的东西 | 依据 |
| --- | --- | --- |
| 本机验证 | fixture 调用成功/失败、错误码分类 | `mcp-sandbox-e2e.json` |
| 源码事实 | stdio JSON-RPC、text-only、错误码 | `mcp_client.py`、`mcp_execution.py` |
| 未验证 | 真实第三方 server、真实网络 | 未验证 |

## 本篇产物 → 被谁用

```bash
python3 -c "
import sys; sys.path.insert(0, 'examples/tutorials')
from course.state import write
write('mcp_exec', {
  'protocol': 'stdio JSON-RPC',
  'boundary': 'text-only',
  'error_codes': ['tool_timeout','tool_protocol_error','tool_failed','execution_unavailable'],
  'e2e_evidence': 'docs/evidence/mcp-sandbox-e2e.json'
})
print('已写入 state/mcp_exec.json')
"
```

下一课 [53 AppContainer 沙箱与攻击矩阵](53-AppContainer沙箱与攻击矩阵.md) 会看隔离由 OS 强制的实证，以及攻击矩阵测出什么。

## 下一步

第 53 课拆 `runtime/sandbox.py` 与 `docs/evidence/appcontainer-attack-matrix.json`：-supported 检测、受限 token、攻击矩阵结果。
