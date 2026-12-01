# 50 · MCP 服务与 ACP：两个协议各接哪一段

第八编讲受控执行。先分清两个容易混淆的方向：**CareerLens 作为 MCP Server 对外暴露职业库工具**，和 **Agent 作为客户端接入外部 MCP connector**——它们是两件事。这一课看前者：MCP server 暴露什么工具、怎样鉴权，以及它和 ACP 的对照。 [上一课：49 里程碑 M6](49-里程碑M6完整产品演示.md) · 下一课：51 MCP 连接器准入

**对应版本**：按当前 `backend/app/mcp/server.py` 与相关契约核对。
**对应源码**：`backend/app/mcp/server.py`、`docs/integrations-and-security.md`、`contracts/` MCP 相关。
**前置**：M6 + 第 42 课网关。
**本篇产出**：`state/protocols.json`——MCP/ACP 对照与两个方向。

---

## 先把上一课的产出接上

```bash
python3 -c "
import sys; sys.path.insert(0, 'examples/tutorials')
from course.state import read
c = read('checks')
assert c['M6']['done'], '请先完成 M6'
print('接上 M6：功能完整，开始讲受控执行')
"
```

## 第 1 块：两个方向不要混

| 方向 | 谁调用谁 | 代码位置 | 权限边界 |
| --- | --- | --- | --- |
| **CareerLens 作 MCP Server** | 外部 MCP 客户端调职业库工具 | `backend/app/mcp/server.py` | read/write/manage scope 鉴权 |
| **Agent 接入外部 connector** | CareerLens Agent 调外部 MCP server | `runtime/agent/mcp_connectors.py` + `mcp_execution.py` | 默认禁用、命名空间、配置指纹 |

第 51-53 课讲的是第二个方向。这一课看第一个。

**关键事实**：connector 不会自动获得职业库管理权限。外部 MCP server 接入进来，不等于它能调 `manage` 级别的职业库工具。两条路权限隔离。

## 第 2 块：MCP Server 暴露什么

`mcp/server.py` 用 `@mcp.tool()` 注册工具，例如：

- `get_evidence(user_id, evidence_id, ctx)` — 读单条证据；
- `search_evidence(user_id, query, ctx, limit)` — 检索证据；
- `get_user_profile(user_id, ctx)` — 读画像；
- `analyze_job_description(...)` — 岗位分析。

每个工具接收 `user_id` 和 `ctx`（Context），通过 `ctx` 里的鉴权信息校验：`_authorized_principal(user_id, scope)`。

**注意**：工具参数里的 `user_id` 不是权限来源——它要和已鉴权的 principal 一致才能读。这和第 28 课"身份不来自模型"是同一原则。

## 第 3 块：MCP 与 ACP 对照

ACP（Agent Communication Protocol）是另一个协议方向，关注 Agent 之间的通信。MCP 关注工具/资源接入。

|  | MCP | ACP |
| --- | --- | --- |
| 解决什么 | Agent 怎么调用外部工具/资源 | Agent 之间怎么通信 |
| 本项目定位 | 职业库工具对外暴露 + connector 受控接入 | 对照参考，非主路径 |
| 借鉴边界 | 只借鉴协议思想，不照搬实现 | 同上 |

教程要讲清"两个协议各接哪一段"，避免读者以为它们能互换。

**先预测，再核对**：

| 说法 | 对不对 |
| --- | --- |
| MCP server 是 Agent 用的 | 看方向，CareerLens 自己也有对外 server |
| 接了 connector 就能管职业库 | 错，权限不自动获得 |
| ACP 是 MCP 的替代品 | 错，解决不同问题 |

## 第 4 块：跑一次 MCP 工具

用项目自带的 MCP 客户端脚本或 Swagger，调 `get_user_profile`：

| 断言 | 为什么 |
| --- | --- |
| 无鉴权被拒 | scope 校验 |
| 传别人的 user_id 被拒 | 身份绑定 |
| 有 scope 能读到自己的 | 基线 |

## 第 5 块：诚实边界

- MCP server 的工具与鉴权是源码事实；
- 真实外部 MCP 客户端的兼容性、真实网络行为，本课没测；
- 这是"职业库工具对外暴露"方向，不是"Agent 受控接入外部工具"（下一课）。

## 能证明什么 / 不能证明什么

| 档位 | 本课能给出的东西 | 依据 |
| --- | --- | --- |
| 源码事实 | MCP 工具清单、鉴权、权限隔离 | `mcp/server.py` |
| 契约事实 | MCP/ACP 定位 | `docs/integrations-and-security.md` |
| 未验证 | 真实外部客户端、真实网络 | 未验证 |

## 本篇产物 → 被谁用

```bash
python3 -c "
import sys; sys.path.insert(0, 'examples/tutorials')
from course.state import write
write('protocols', {
  'two_directions': ['careerlens_as_mcp_server','agent_as_connector_client'],
  'no_auto_manage': True,
  'mcp_vs_acp': 'tools vs agent-communication'
})
print('已写入 state/protocols.json')
"
```

下一课 [51 MCP 连接器准入](51-MCP连接器准入.md) 会看 Agent 接入外部工具的第一道门：默认禁用、命名空间、配置指纹、默认 deny。

## 下一步

第 51 课拆 `mcp_connectors.py::admit`：注册默认禁用、config_digest 固定配置、scope 门槛、撤销永久禁用。
