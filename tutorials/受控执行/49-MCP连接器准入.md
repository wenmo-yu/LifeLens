# 49 · MCP 连接器准入：默认禁用、命名空间、配置指纹

林澈想让 Agent 调用一个外部工具查资料。他在配置里注册了一个 MCP connector，却发现工具还是不可用——注册不等于启用。他启用后，模型报了一个工具名却被拒，原因是拼错了命名空间。改对后再调，又被告知配置指纹不匹配，因为他改过启动命令。

这一课讲 MCP 受控接入的**准入层**：默认禁用、命名空间、工具白名单、scope 门槛、配置 SHA256 指纹、撤销永久禁用。核心是 `admit()` 只回答"这个工具能不能被调用"，**不执行任何工具、不发网络请求、不加载第三方代码**。阅读约 22 分钟，动手约 18 分钟。 [上一课：任务搜索与唤醒对账](../Agent运行时/48-任务搜索与唤醒对账.md) · [下一课：容器内的 MCP 工具调用](50-容器内的MCP工具调用.md)

**对应版本**：按 ADR 0022 与 `contracts/agent-mcp-connector-v1.json` 核对。

**对应源码**：`backend/app/models/mcp_connector.py`、`backend/app/runtime/agent/mcp_connectors.py`、`backend/app/api/routes/agent_mcp.py`。

---

## 先把两件 MCP 分清

CareerLens 里有两个方向的 MCP，别混：

- **CareerLens 对外提供的 MCP server**（第 38 课）：它暴露职业库工具给别人调用，按 read/write/manage scope 鉴权。
- **Agent 受控接入外部 MCP connector**（本章）：Agent 想调用外部 server 的工具，必须经过准入。

本章讲的是第二种。V4 明确要求：外部 MCP 默认禁用、命名空间、签名/配置固定、隔离运行，网络默认 deny，且不得把第三方代码加载进 daemon。准入层是这套要求里**不依赖 OS 沙箱、纯服务端可强制**的部分。

<details>
<summary>一张图（文字版在下面）</summary>

```mermaid
%%{init: {"theme":"base","themeVariables":{"fontFamily":"system-ui, sans-serif","fontSize":"14px","lineColor":"#55746c","edgeLabelBackground":"#f4f8f6"},"flowchart":{"nodeSpacing":20,"rankSpacing":26,"curve":"basis"}}}%%
flowchart TB
    accTitle: MCP 连接器准入的默认 deny 流程
    accDescr: 注册后为禁用，显式启用后按命名空间、白名单、scope 与配置指纹逐关判定，任一关不满足即拒绝；全部通过也只是允许执行。
    R["注册 connector<br/>state=registered（禁用）"] --> E["显式启用<br/>state=enabled"]
    E --> Q["工具全名<br/>namespace.tool"]
    Q --> A["admit() 判定"]
    A --> N{"命名空间匹配?"}
    N -->|否| D1["namespace_mismatch"]
    N -->|是| W{"在 allowed_tools?"}
    W -->|否| D2["tool_not_allowed"]
    W -->|是| S{"调用方有 required_scope?"}
    S -->|否| D3["scope_insufficient"]
    S -->|是| G{"配置指纹匹配?"}
    G -->|否| D4["config_digest_mismatch"]
    G -->|是| OK["admitted（但执行另说）"]
```

准入是默认 deny：任何一关不满足都拒绝。即使全部通过，`admit()` 也只是"允许"，不负责执行。

</details>

## 一张地图：connector 记录字段

| 字段 | 作用 |
| --- | --- |
| `namespace` | 工具全名前缀，如 `fixture.echo` 里的 `fixture` |
| `allowed_tools` | 允许的工具名白名单 |
| `required_scope` | 调用方至少要有这个 scope（默认 `read`） |
| `config_digest` | 配置 SHA256 指纹，含启动命令与工作目录 |
| `launch_command` / `launch_cwd` | 审核过的启动配置（可选） |
| `state` | `registered`（默认）/ `enabled` / `disabled` |
| `revoked` | 撤销后永久禁用，不能重新启用 |

## 第 1 块：注册不等于启用

`register()` 建记录时 state 固定为 `registered`，注释写得很直白：

```python
# backend/app/runtime/agent/mcp_connectors.py
# Registered is NOT enabled: enabling is a separate explicit action.
state="registered"
```

要真正可用，得再调一次状态变更到 `enabled`。这道隔离是安全设计：注册只是"我知道有这个东西"，启用才是"我同意它参与执行"。两步之间可以审查配置。

`_validate()` 检查命名空间格式（正则）、工具白名单非空、scope 合法。不合法直接抛 `invalid_config`，不静默纠正。把源码里的常量摆出来，注册时到底卡在哪就不再是猜的：

| 校验对象 | 源码里的硬约束 | 越界时的拒绝 |
| --- | --- | --- |
| `namespace` | `NAMESPACE_RE = ^[a-z][a-z0-9_-]{2,31}$`，小写字母开头、总长 3–32 | `invalid_config: bad namespace` |
| `allowed_tools` | 1–50 项（`MAX_TOOLS = 50`），工具名 `^[a-z][a-z0-9_-]{0,63}$`，`dict.fromkeys` 去重保序 | `invalid_config: bad tool name` |
| `required_scope` | 只能是 `read` / `write` / `manage`（`VALID_SCOPES`） | `invalid_config: bad required_scope` |
| `launch_command` | 1–32 段（`MAX_COMMAND_PARTS`），每段 ≤512 字符且无控制字符 | `invalid_config: bad launch_command part` |
| `launch_cwd` | ≤512 字符、无控制字符，且不能脱离 `launch_command` 单独存在 | `launch_cwd requires launch_command` |

`register()` 的最后几行把"注册"和"启用"做成了两步，状态变更只在 `set_state()` 里发生；`revoke()` 同时写 `revoked=True` 和 `state="disabled"`：

```python
# backend/app/runtime/agent/mcp_connectors.py
record = AgentMcpConnector(..., state="registered")   # register()
...
if record.revoked and state == "enabled":             # set_state()
    raise ConnectorConflict("connector_revoked")
record.state = state
...
record.revoked = True                                  # revoke()
record.state = "disabled"
```

`revoke()` 不只改 state，还多写一个布尔字段；`disabled` 可逆，`revoked` 不可重开。

## 第 2 块：配置指纹把审核固定下来

`config_digest()` 把命名空间、工具白名单、scope、启动命令、工作目录一起做规范化 SHA256：

```python
# backend/app/runtime/agent/mcp_connectors.py
canonical = json.dumps(
    {"namespace": namespace, "allowed_tools": sorted(allowed_tools),
     "required_scope": required_scope, "launch_command": list(launch_command or []),
     "launch_cwd": launch_cwd},
    sort_keys=True, separators=(",", ":"), ensure_ascii=False,
)
return hashlib.sha256(canonical.encode()).hexdigest()
```

指纹覆盖的字段就是审核对象，逐项列出来便于核对：

| 进指纹的字段 | 规范化方式 | 改了会怎样 |
| --- | --- | --- |
| `namespace` | 原样 | 旧摘要失效 |
| `allowed_tools` | `sorted()` 后入 JSON | 换顺序不影响，增删工具会失效 |
| `required_scope` | 原样 | 提权/降权都要重新审核 |
| `launch_command` | `list(...)`，缺省为空数组 | 换解释器、换脚本、加参数都会失效 |
| `launch_cwd` | 原样，缺省为 `null` | 换工作目录会失效 |

注意"工具名顺序不影响摘要"是**源码规则推算**：`sorted(allowed_tools)` 让 `["search","read"]` 与 `["read","search"]` 得到同一份 canonical JSON；测试 `test_register_is_disabled_by_default_and_digest_is_stable` 就断言了这一点。反过来，"命令没变但磁盘上的可执行文件被替换"不会进摘要——`config_digest` 覆盖的是配置文本，不是 binary 内容哈希，这是 ADR 0022 明说的边界。

**为什么启动命令和工作目录也进指纹**：它们是"审核时看到的那份配置"的一部分。改了命令就等于换了一个程序，之前批准的摘要不能再覆盖它。契约里写明：任何配置变更都需要重新审核、生成新摘要，审核过的配置不能静默改变。

这也解释了林澈的第三个问题：他改了启动命令，指纹就变了，旧批准对应不上。

## 第 3 块：admit() 的默认 deny

准入判定回答一个问题：给定可信调用方 scope 和**精确匹配的摘要**，某个全名工具是否被允许？

契约定的顺序：

1. 全名必须以 connector 的 namespace 开头（`namespace_mismatch` 否则）；
2. 工具名必须在 `allowed_tools`（`tool_not_allowed`）；
3. 调用方必须有 `required_scope`（`scope_insufficient`）；
4. 传入的 `config_digest` 必须等于记录的指纹（`config_digest_mismatch`）；
5. 已撤销的 connector 恒拒绝；显式 deny 优先。

上面是**契约要求的判定条件**；源码里的检查次序更值得记住，因为它决定"同时错两项时报哪个码"。把 `admit()` 的完整函数贴出来，比记文字更可靠：

```python
# backend/app/runtime/agent/mcp_connectors.py
def admit(record, *, qualified_name, caller_scopes, config_digest_supplied=None):
    if record.state != "enabled" or record.revoked:
        return False, "connector_disabled"
    if config_digest_supplied is not None and config_digest_supplied != record.config_digest:
        return False, "config_digest_mismatch"
    prefix = f"{record.namespace}."
    if not qualified_name.startswith(prefix):
        return False, "namespace_mismatch"
    short_name = qualified_name[len(prefix):]
    if short_name not in record.allowed_tools:
        return False, "tool_not_allowed"
    scopes = set(caller_scopes)
    if "manage" not in scopes and record.required_scope not in scopes:
        return False, "scope_insufficient"
    return True, "admitted"
```

真实次序是：**状态/撤销 → 指纹 → 命名空间 → 白名单 → scope**。一个容易踩混的细节：契约按"命名空间、白名单、scope"列出放行条件，但源码在检查命名空间之前先看指纹。所以"工具名拼错 + 指纹也是旧的"同时发生时，拿到的是 `config_digest_mismatch`，不是 `namespace_mismatch`。这不是 bug：先确认"审核的那份配置还在"，再谈具体工具，符合 fail closed 的直觉。测试 `test_admission_default_deny_matrix` 逐项断言了这些码，包括 `manage` 能越过 `required_scope="write"` 的门槛。

**身份来源**：模型传的 `user_id`/`workspace_id`/`scope` 永远不作为权限依据。scope 从可信的运行上下文推导——带令牌的 run 受令牌 scope 限制，无令牌的本地 CLI 视为工作区所有者。模型无法自己提权。`admit()` 的 `caller_scopes` 只是参数，可信性由上层 `execute()` 从 run 上下文保证（见第 50 课）。

## 第 4 块：撤销是终态

`revoked=true` 的 connector 不能再启用（`connector_revoked`）。这是刻意设计：撤销通常意味着"这个来源出问题了"，不该因为一时手滑又打开。要恢复就得新建一个 connector，重新走审核。

`state` 与 `revoked` 分离：`disabled` 是可逆的暂停，`revoked` 是不可逆的撤销。两者别混。把状态空间摊开看：

| 起点 | 动作 | 结果字段 | 能否再启用 |
| --- | --- | --- | --- |
| `registered` | `set_state("enabled")` | `state=enabled` | 本来就是启用 |
| `enabled` | `set_state("disabled")` | `state=disabled` | 可以，再调一次 `enabled` |
| `enabled` | `revoke()` | `revoked=true, state=disabled` | 不可以，抛 `connector_revoked` |
| `revoked=true` | `set_state("enabled")` | 不变 | 拒绝，必须新建 connector |

端到端测试 `test_revoke_is_explicit_deny_and_permanent` 同时断言了三件事：撤销后 `state == "disabled"`、`revoked is True`、`admit()` 返回 `connector_disabled`；再调 `set_state("enabled")` 会抛 `ConnectorConflict`。

## 可复跑实验：准入矩阵

这一层不需要 Docker、沙箱或 MCP server——`admit()` 是纯函数判定，只需 Python 3.11+ 与后端依赖。

**前置条件与命令**（在 `backend/` 执行）：

```bash
cd D:/work/career/careerlens/backend
python -m pytest tests/test_agent_mcp_connector.py -q
# 只看判定矩阵那一项：
python -m pytest tests/test_agent_mcp_connector.py::test_admission_default_deny_matrix -q
```

本机用 `D:/work/career/.venv-careerlens/Scripts/python.exe` 复跑，整文件 `10 passed in 1.09s`；单节点 `1 passed`。`backend/.venv` 当前缺 `greenlet._greenlet`，会在 `conftest.py` 导入时 `ImportError`；换装齐依赖的解释器即可，无需改代码。

**固定输入**（概念矩阵）：注册一个 `fixture` connector，白名单 `["echo"]`，scope `read`。自动化测试的实际输入是 `namespace="docs"`、`allowed_tools=["search"]`、`required_scope="write"`，两者判定规则相同。

**先预测，再核对**：

| 调用 | 预期错误码 | 源码/测试依据 |
| --- | --- | --- |
| 未启用时调用 | `connector_disabled`（不可用，registered 非 enabled） | `admit()` 首行；`test_register_is_disabled_by_default_and_digest_is_stable` |
| `other.echo` | `namespace_mismatch` | 前缀判断；矩阵用例 `other.search` |
| `fixture.boom`（不在白名单） | `tool_not_allowed` | `short_name not in allowed_tools`；矩阵用例 `docs.read` |
| scope 不足 | `scope_insufficient` | `manage` 是万能钥匙，否则要比 `required_scope`；矩阵用例 `{"read"}` |
| 改了启动命令后调用 | `config_digest_mismatch` | `config_digest()` 覆盖命令；`test_launch_spec_is_validated_and_part_of_the_digest` |
| 传旧指纹 `stale-digest` | `config_digest_mismatch` | 矩阵用例第 6 行 |
| 撤销后调用 | 恒拒绝（`connector_disabled`） | `test_revoke_is_explicit_deny_and_permanent` |
| 模型传 `user_id` 提权 | 不采纳，按上下文身份判定 | 契约规则第 5 条；`test_model_supplied_identity_is_not_an_authority` |

**预期输出**：`(allowed, reason)` 二元组，测试断言 `assert (allowed, got) == (expected, reason)`；`reason` 对照契约 `error_codes`。

**失败恢复**：

| 现象 | 判断 | 恢复 |
| --- | --- | --- |
| `ImportError: greenlet` | 依赖不全，不是判定失败 | 换装齐依赖的解释器 |
| 报 `connector_disabled` 而你认为已启用 | 检查测试是否漏了 `set_state("enabled")` | 在 `admit()` 前显式启用 |
| 报 `config_digest_mismatch` | 传入的 `config_digest_supplied` 是旧值 | 从 `record.config_digest` 重取 |
| `module or fixture not found` | 工作目录不在 `backend/` | 回到 `backend/` 再跑 |
| 想验真实网络行为 | 这一层不联网 | 转第 50 课 |

## 常见坑，提前绕开

| 现象 | 原因 | 怎么判断 |
| --- | --- | --- |
| 注册了但工具不可见 | 还要显式 enable | 查 `state` |
| 命名空间报错 | 工具名没带 `namespace.` 前缀 | 看全名格式 |
| 指纹不匹配 | 改过启动命令/cwd 但没重新审核 | 重算 digest 对比 |
| 撤销后启不来 | `revoked` 是终态 | 新建 connector |
| 模型提权成功 | 误把模型传参当权限 | scope 必须从上下文取 |
| 同时拼错工具名又传旧指纹，却报指纹错 | 源码先查指纹再查命名空间 | 按 `admit()` 次序读，别按契约文字顺序猜 |
| 换了工具名顺序，指纹居然没变 | `sorted(allowed_tools)` 做了规范化 | 这是设计；增删工具才会变 |
| 注册时报 `invalid_config` | 命名不符正则或 scope 不在三档内 | 对照 `_validate()` 常量表 |
| pytest 报 `greenlet` 导入错 | 解释器依赖不全 | 换装齐依赖的解释器 |

## 边界：准入不是执行

再强调：这一层**不连接任何 MCP server、不发网络、不加载第三方代码**。它只做判定。`admit()` 返回"允许"后，真正怎样在 AppContainer 里跑起来，是下一课的内容。当前若没有审核过的启动配置，网关会返回 `execution_unavailable`（fail closed），而不是偷偷用普通子进程执行。

## 这些代码在真实项目里落在哪

- 模型与迁移：`backend/app/models/mcp_connector.py`，迁移 `a9b0c1d2e3f4`、`d2e3f4a5b6c7`（启动配置纳入指纹）。
- 服务：`backend/app/runtime/agent/mcp_connectors.py` 的 `_validate()`/`config_digest()`/`admit()`。
- API：`backend/app/api/routes/agent_mcp.py`；契约 `contracts/agent-mcp-connector-v1.json`。
- 设计：ADR 0022（准入）、ADR 0033（执行）。

## 只改一个变量，再跑一次

固定输入：`namespace="docs"`、`allowed_tools=["read","search"]`、`required_scope="write"`，connector 已 `set_state("enabled")`，未撤销。下面两组命令都从 `backend/` 目录执行。

**第一组：跑判定矩阵**（一次只动一个条件，pytest 内部逐项断言）：

```bash
cd D:/work/career/careerlens/backend
python -m pytest tests/test_agent_mcp_connector.py::test_admission_default_deny_matrix -q
```

**第二组：只改一个变量看指纹**（`config_digest` 是纯函数，不需要数据库）：

```bash
# 基线：工具名顺序 A
python -c "from app.runtime.agent.mcp_connectors import config_digest as d; print(d(namespace='docs', allowed_tools=['read','search'], required_scope='write'))"
# 只改顺序：B
python -c "from app.runtime.agent.mcp_connectors import config_digest as d; print(d(namespace='docs', allowed_tools=['search','read'], required_scope='write'))"
# 只加启动配置：C
python -c "from app.runtime.agent.mcp_connectors import config_digest as d; print(d(namespace='docs', allowed_tools=['read','search'], required_scope='write', launch_command=['python','server.py'], launch_cwd='C:/runtime'))"
```

**先预测，再核对**：

| 组别 | 只改的变量 | 先写下你的预测 | 本次实测 / 预期 | 源码依据 |
| --- | --- | --- | --- | --- |
| A | 基线，双工具按 `read,search` | | `6e53a30b784a67ecdd4d124b0b7b04cda12707e6313188858e4483d54bb5ec21` | `sorted(allowed_tools)` 后入 canonical JSON |
| B | 工具顺序改成 `search,read` | | 与 A **完全相等** | 同上；`test_register_is_disabled_by_default_and_digest_is_stable` 断言换序不改摘要 |
| C | 增加 `launch_command` 与 `launch_cwd` | | `1051c3e0a63643b004252e47e77f5fbaa03a7ce83ec8a3d95bf695bc80bff804` | 两个字段都在 canonical 字典里；`test_launch_spec_is_validated_and_part_of_the_digest` 断言换命令/cwd 会变 |
| 矩阵 1 | `caller_scopes` 从 `{"write"}` 改成 `{"read"}` | | `scope_insufficient` | `admit()` 末尾的 scope 分支 |
| 矩阵 2 | 传 `config_digest_supplied="stale-digest"` | | `config_digest_mismatch` | `admit()` 的指纹分支在命名空间之前 |
| 矩阵 3 | 工具名换成 `other.search` | | `namespace_mismatch` | 前缀判断 `f"{namespace}."` |
| 矩阵 4 | `state` 回到 `registered` | | `connector_disabled` | `admit()` 首行 |

三组指纹值本机实跑得到；换机器只要源码与输入一致也应逐字符相同。矩阵预期来自 `test_admission_default_deny_matrix` 的 `cases` 列表。`config_digest` 是纯函数故用 `python -c`；`admit()` 需要已构造的记录，交给 pytest fixture 提供。

## 换个输入检验一下

**新案例**：一个已启用的 connector，`namespace="docs"`、`allowed_tools=["search"]`、`required_scope="write"`、`revoked=false`。调用方只带 `{"read"}` scope，同时传入了一个旧的 `config_digest_supplied="0"*64`，工具全名写成了 `docs.search`。请先作答：返回码是 `scope_insufficient`、`config_digest_mismatch`、`namespace_mismatch` 中的哪一个？再答一问：如果 digest 改正但 scope 仍是 `{"read"}`，返回码变不变？

<details>
<summary>展开参考答案与推理</summary>

1. 第一问是 `config_digest_mismatch`。三个条件同时"有问题"时不要按名词重要性排序，按 `admit()` 的执行顺序读：状态/撤销 → 指纹 → 命名空间 → 白名单 → scope。指纹这一关排在 scope 前面，先被拦下。矩阵用例 `("docs.search", {"write"}, "stale-digest", False, "config_digest_mismatch")` 证明了同样的优先级——那一行 scope 其实是够的，仍然报指纹错。
2. 第二问变成 `scope_insufficient`。指纹改正后继续往下走，命名空间 `docs.` 正确、`search` 在白名单里，最后卡在 `required_scope="write"` 而调用方只有 `read`。注意源码里 `"manage" not in scopes and record.required_scope not in scopes`：`manage` 是万能钥匙，不需要逐档比较。
3. 容易混淆："契约把 namespace 写在前面，所以应该先报 `namespace_mismatch`"。契约列的是放行条件，不是检查顺序；本题命名空间本来就没错。
4. 容易混淆："`revoked=true` 时报 `connector_revoked`"。不会——那是 `set_state("enabled")` 抛出的异常名；`admit()` 对撤销记录统一返回 `connector_disabled`。模型自称 `manage` 同理无效：`caller_scopes` 来自调用方上下文，`test_model_supplied_identity_is_not_an_authority` 专测此点。

</details>

## 能证明什么 / 不能证明什么

**机器验证（本课已实跑）**：

- `tests/test_agent_mcp_connector.py` 整文件 `10 passed`；判定矩阵、注册默认禁用、模型身份不采纳、撤销终态、用户隔离、启动配置校验都用断言覆盖。
- 三组 `config_digest` 值在清偿依赖的解释器上逐字符复现：换工具顺序不变，加启动命令/cwd 改变。
- 契约文件 `contracts/agent-mcp-connector-v1.json` 的 `error_codes` 与源码返回的 reason 字符串能对上号。

**源码规则推算**：字段正则与上限来自 `_validate()`/`_validate_launch()` 常量，测试覆盖四类非法启动配置但未穷举边界；`manage` 越过门槛只在矩阵里测过一次；"指纹不含 binary 内容哈希"是 ADR 0022 的明示边界——审核者要自己固定版本或路径。

**明确未验证**：这一层不连接 MCP server、不发网络、不加载第三方代码，证明不了外部 server 行为；真实 `initialize`/`tools/call` 只到第 50 课的仓库内 fixture，真实第三方 server 的版本协商与鉴权未验。"scope 来自可信上下文"只在 pytest 测试客户端验证（`test_agent_mcp_execution.py::test_gateway_scopes_come_from_the_run_token`），不是真实 HTTP 服务或真人会话。真实供应商、真人任务、真实安装与用户试学未做；签名与自动更新按用户决定不做。

## 下一步

下一课 [50 容器内的 MCP 工具调用](50-容器内的MCP工具调用.md) 讲审核过的 connector 怎样在 AppContainer 里以 stdio JSON-RPC 真实执行：initialize + tools/call、单帧上限、错误码判定，以及为什么每次调用都起一个容器进程。
