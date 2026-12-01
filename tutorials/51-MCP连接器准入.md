# 51 · MCP 连接器准入：默认禁用、命名空间、配置指纹

第 50 课分清了两个方向。这一课看 Agent 接入外部工具的第一道门：一个 `AgentMcpConnector` 怎样注册、为什么默认禁用、命名空间怎样隔离、配置指纹怎样固定审核过的启动配置。 [上一课：50 MCP 服务与 ACP](50-MCP服务与ACP对照.md) · 下一课：52 容器内 MCP 调用

**对应版本**：按当前 `backend/app/runtime/agent/mcp_connectors.py` 与 `models/mcp_connector.py` 核对。
**对应源码**：`backend/app/runtime/agent/mcp_connectors.py::admit::config_digest::register`、`backend/app/models/mcp_connector.py`、`contracts/agent-mcp-connector-v1.json`。
**前置**：第 50 课的 `state/protocols.json`。
**本篇产出**：`state/connector.json`——准入判定对照。

---

## 先把上一课的产出接上

```bash
python3 -c "
import sys; sys.path.insert(0, 'examples/tutorials')
from course.state import read
p = read('protocols')
print('接上第 50 课：两个方向 =', p['two_directions'])
"
```

## 第 1 块：默认禁用

`register` 创建的 connector 状态是 `disabled`。要真正启用，必须显式调用状态变更接口。这是"默认 deny"原则：**新接入的外部工具默认不工作，直到有人审核并启用**。

为什么这样设计：外部 MCP server 可能来自第三方，代码不受控。默认禁用保证"装上不等于跑起来"——不会因为配置了一个 connector 就自动获得执行权限。

## 第 2 块：命名空间隔离

`_validate` 校验命名空间格式（`NAMESPACE_RE`），每个 namespace 只能注册一个 connector（`connector already registered for this namespace`）。工具用全限定名 `namespace.tool_name` 调用。

命名空间的价值：

- 不同外部 server 的工具不会撞名；
- 网关能按 namespace 快速定位 knob；
- 权限白名单按 namespace 组织。

## 第 3 块：配置指纹固定启动配置

`config_digest` 把 namespace、启动命令、工作目录、required_scope 等规范化后算 SHA256。源码注释（第 41-42 行）很关键：

> what determines the relative paths it can resolve. Both are part of the digest: swapping either invalidates every approval bound to the old digest.

意思是：**启动命令和工作目录都在指纹里**。改了其中任何一个，指纹就变，之前基于旧指纹的审批全部失效——必须重新审核。

这是防"审批后偷换配置"的关键：你批准的是这个命令+目录的组合，不是笼统的"这个 connector"。

**先预测，再核对**：

| 情形 | 结果 |
| --- | --- |
| 新注册 connector | 默认 disabled，admit 拒绝 |
| 启用 + 工具在白名单 + scope 够 | admit 通过 |
| 改启动命令 | 指纹变，旧审批失效 |
| 撤销 | 状态 disabled，且永久禁（不能重新启用） |

## 第 4 块：admit 是纯判定

`mcp_connectors.py` 的文档字符串说得很清楚：

> answers one question deterministically: given a trusted caller scope and the exact reviewed digest, is a fully-qualified tool name admitted? Execution lives elsewhere.

`admit()` 只判定，不执行、不联网、不加载第三方代码。这符合 V4 的红线："不得把任意第三方代码加载进 daemon"。真正执行在 `mcp_execution.py`（第 52 课），且受沙箱约束。

<details>
<summary>一张图（准入的四道检查）</summary>

```mermaid
%%{init: {"theme":"base","themeVariables":{"fontFamily":"system-ui, sans-serif","fontSize":"14px","lineColor":"#55746c","edgeLabelBackground":"#f4f8f6"},"flowchart":{"nodeSpacing":20,"rankSpacing":26,"curve":"basis"}}}%%
flowchart TB
    accTitle: MCP 连接器 admit 的四道检查
    accDescr: 全限定工具名先查 connector 是否存在，再查是否启用且未撤销，再核对调用方 scope 与 required_scope，最后核对配置指纹与审核时一致，四道全过才准入。
    T["namespace.tool 全限定名"] --> E{"connector 存在？"}
    E -->|否| D["deny"]
    E -->|是| S{"enabled 且未撤销？"}
    S -->|否| D
    S -->|是| SC{"scope 够？"}
    SC -->|否| D
    SC -->|是| DG{"配置指纹匹配？"}
    DG -->|否| D
    DG -->|是| OK["admit"]
```

**文字版**：存在、启用、scope、指纹四道检查，缺一 deny——默认拒绝，不因为"名字对"就放行。

</details>

## 第 5 块：只改一个变量

**只改的变量**：connector 状态从 disabled 改成 enabled。

| 状态 | admit |
| --- | --- |
| disabled | deny |
| enabled | 继续检查 scope/指纹/白名单 |

## 第 6 块：诚实边界

- 准入逻辑是源码事实，可测；
- 真实第三方 MCP server 的代码审计、真实网络访问策略，本课没做；
- "隔离运行"依赖 OS 沙箱（第 53 课），本机真机未验证。

## 能证明什么 / 不能证明什么

| 档位 | 本课能给出的东西 | 依据 |
| --- | --- | --- |
| 源码事实 | 默认禁用、命名空间、指纹、admit 纯判定 | `mcp_connectors.py` |
| 本机验证 | 默认 deny、撤销拒绝 | 测试 |
| 未验证 | 真实第三方 server、真实沙箱隔离 | 未验证 |

## 本篇产物 → 被谁用

```bash
python3 -c "
import sys; sys.path.insert(0, 'examples/tutorials')
from course.state import write
write('connector', {
  'default': 'disabled',
  'namespace': 'unique + qualified name',
  'digest_includes': ['launch_command','launch_cwd','scope'],
  'admit_is_pure': True,
  'revoked_permanent': True
})
print('已写入 state/connector.json')
"
```

下一课 [52 容器内的 MCP 工具调用](52-容器内的MCP工具调用.md) 会看准入通过后，工具怎样在 AppContainer 内用 stdio JSON-RPC 调用，错误怎样可判定。

## 下一步

第 52 课拆 `mcp_client.py` 与 `mcp_execution.py`：stdio JSON-RPC 握手、text-only 边界、超时/协议错/执行失败的错误码。
