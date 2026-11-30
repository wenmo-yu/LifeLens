# 50 · 容器内的 MCP 工具调用：stdio JSON-RPC 与可判定错误

上一课讲准入：`admit()` 说"这个工具可以调用"。但"可以"不等于"能跑"——真正执行外部 MCP server 的工具，必须在 AppContainer 里进行，而且失败要有明确错误码，不能把一堆 base64 图片塞进模型上下文。

这一课讲受控执行层：一个最小的 MCP stdio 客户端怎样完成 `initialize` + `tools/call`，单帧和文本的上限是多少，错误怎样分类，以及为什么每次调用都起一个容器进程并终止。阅读约 22 分钟，动手约 20 分钟。需要 Windows + 暂存运行时（ADR 0031）。 [上一课：MCP 连接器准入](49-MCP连接器准入.md) · [下一课：AppContainer 沙箱与攻击矩阵](51-AppContainer沙箱与攻击矩阵.md)

**对应版本**：按 ADR 0033 与 `backend/tools/mcp_sandbox_e2e.py` 核对。

**对应源码**：`backend/app/runtime/agent/mcp_client.py`、`backend/app/runtime/agent/mcp_execution.py`、`backend/tools/mcp_sandbox_e2e.py`。

---

## 先把执行层放在整条链里看

第 49 课的准入层保证"只有审核过的配置能被允许"。执行层接手后做三件事：

1. 用审核过的 `launch_command`/`launch_cwd` 在 AppContainer 里启动一个进程；
2. 用 stdio JSON-RPC 和它握手、调用一次工具；
3. 规整结果、分类错误、终止进程。

模型永远看不到 server 的原始协议，只看到规整后的文本和错误码。

<details>
<summary>一张图（文字版在下面）</summary>

```mermaid
%%{init: {"theme":"base","themeVariables":{"fontFamily":"system-ui, sans-serif","fontSize":"14px","lineColor":"#55746c","edgeLabelBackground":"#f4f8f6"},"flowchart":{"nodeSpacing":20,"rankSpacing":26,"curve":"basis"}}}%%
flowchart TB
    accTitle: 容器内 MCP 工具调用链
    accDescr: 网关经准入后由沙箱起 server，initialize 握手后调用 tools/call，规整文本与错误码后返回，并在 finally 终止进程。
    G["网关 tools/invoke<br/>全名工具"] --> A["admit() 准入"]
    A -->|通过| P["sandbox.popen()<br/>容器内起 server"]
    P --> I["initialize 握手<br/>notifications/initialized"]
    I --> C["tools/call 单次调用"]
    C --> N["规整 content<br/>只留 text + 上限"]
    C --> E["错误分类<br/>timeout/protocol/failed/error"]
    N --> R["返回 CLI"]
    E --> R
    R --> X["finally: terminate + wait + close"]
```

每次调用都是"起进程 → 握手 → 调一次 → 终止"，没有常驻 server。这是隔离模型的直接结果：进程生命周期短，攻击面小。

</details>

## 一张地图：客户端的三条边界

| 边界 | 常量/机制 | 防什么 |
| --- | --- | --- |
| 帧大小 | `MAX_FRAME_BYTES = 65536` | 单行 JSON 超大，撑爆内存 |
| 文本总量 | `MAX_TEXT_CHARS = 20000` | 把几 MB base64 塞进模型上下文 |
| 内容项数 | `MAX_CONTENT_ITEMS = 50` | 大量碎块刷屏 |
| 协议版本 | `jsonrpc == "2.0"` 校验 | 非标准响应 |
| 支持的方法 | 只有 `initialize` + `tools/call` | 无 sampling、无 roots、无 server 主动请求 |

## 第 1 块：最小 stdio 客户端

MCP 的 stdio 传输是换行分隔的 JSON-RPC。客户端发一行请求，读一行响应：

```python
# backend/app/runtime/agent/mcp_client.py（精简）
await self._send({
    "jsonrpc": "2.0", "id": request_id,
    "method": "tools/call",
    "params": {"name": name, "arguments": arguments or {}},
}, timeout)
```

握手分两步：先 `initialize` 拿到协议信息，再发一条 `notifications/initialized` 通知（无 id，不需要响应）。然后才能 `tools/call`。

只读这两条方法是有意的：契约明确不做 sampling、roots 和 server 发起的请求。外部 server 不能借协议反向要求 CLI 做事。把 `initialize()` 的真实实现贴出来，握手顺序就一目了然：

```python
# backend/app/runtime/agent/mcp_client.py
async def initialize(self, timeout: float) -> dict:
    result = await self.request(
        "initialize",
        {"protocolVersion": PROTOCOL_VERSION, "capabilities": {},
         "clientInfo": {"name": self._name, "version": "0.4.0"}},
        timeout,
    )
    await self._send({"jsonrpc": "2.0", "method": "notifications/initialized"})
    if not isinstance(result, dict):
        raise McpProtocolError("invalid_result", "initialize returned no object")
    return result
```

`request()` 里还有一个容易被忽略的细节：收到消息后先比 `id`，不相等就 `continue`——服务器主动发来的通知和请求不会被应答。这让"不支持 sampling/roots"不只是文档声明，而是代码里的实际行为。模块常量也是硬边界：`PROTOCOL_VERSION = "2025-06-18"`、`MAX_FRAME_BYTES = 65536`、`MAX_TEXT_CHARS = 20_000`、`MAX_CONTENT_ITEMS = 50`。

## 第 2 块：非文本块直接丢弃

server 返回的 `content` 里可能有 text、image、audio、resource_link。网关只渲染文本，所以客户端**只保留 text 类型**，其他的计入数量但不返回：

```python
# backend/app/runtime/agent/mcp_client.py（精简）
for item in content or []:
    if len(items) >= MAX_CONTENT_ITEMS:
        break
    if not isinstance(item, dict) or item.get("type") != "text":
        continue          # 非文本块丢弃，但计数
    text = str(item.get("text", ""))
    remaining = MAX_TEXT_CHARS - total
    items.append({"type": "text", "text": text[:remaining]})
```

注释写得很直白：`silently forwarding megabytes of base64 into the model context is exactly the failure this boundary should prevent`。截断时返回 `truncated=true`，让调用方知道内容不完整。

上面是精简示意，真正的 `normalise_result()` 还多记了两个字段——"丢了多少"和"文本是否触顶"：

```python
# backend/app/runtime/agent/mcp_client.py
def normalise_result(result: dict) -> dict:
    content = result.get("content") if isinstance(result, dict) else None
    items: list[dict] = []
    dropped = 0
    total = 0
    for item in content or []:
        if len(items) >= MAX_CONTENT_ITEMS:
            dropped += 1
            continue
        if not isinstance(item, dict) or item.get("type") != "text":
            dropped += 1
            continue
        text = str(item.get("text", ""))
        remaining = MAX_TEXT_CHARS - total
        if remaining <= 0:
            dropped += 1
            continue
        items.append({"type": "text", "text": text[:remaining]})
        total += min(len(text), remaining)
    return {
        "content": items,
        "is_error": bool(result.get("isError")) if isinstance(result, dict) else False,
        "dropped": dropped,
        "truncated": total >= MAX_TEXT_CHARS,
    }
```

返回的四个字段各有用途：

| 字段 | 含义 | 调用方怎么读 |
| --- | --- | --- |
| `content` | 规整后的文本块，最多 50 项 | 只渲染这里的内容 |
| `is_error` | 来自 server 的 `isError` 布尔值 | 为 true 时返回 `tool_error`，不算成功 |
| `dropped` | 因非文本、超项数或超文本预算被跳过的块数 | 可提示用户"结果不完整" |
| `truncated` | 文本累计量是否达到 20000 字符 | 为 true 说明最后一块可能被截断 |

`isError` 由 server 报的 `isError` 字段决定——server 说失败就是失败，不会被当成成功结果。这一点在 `test_tool_error_is_reported_not_raised` 里有断言。

## 第 3 块：错误码是可判定的

`execute()` 把不同异常映射到固定错误码：

| 错误码 | 触发条件 |
| --- | --- |
| `connector_not_found` | namespace 未注册 |
| 准入失败码 | 来自第 49 课的 admit() |
| `tool_not_allowed` | 工具不在白名单 |
| `execution_unavailable` | 没有审核过的启动配置（fail closed） |
| `sandbox_unavailable` | 沙箱不可用或启动失败 |
| `tool_timeout` | 超过 `agent_mcp_timeout_seconds` |
| `tool_protocol_error` | JSON-RPC 格式或状态错误 |
| `tool_failed` | 未分类的执行异常 |
| `tool_error` | server 报 `isError=true`，带规整后的 result |

调用方按 code 分支处理，不用解析自然语言错误消息。这是"可判定"的含义。真实映射就是一段 `try/except`：

```python
# backend/app/runtime/agent/mcp_execution.py
try:
    result = await _call(command=list(record.launch_command),
                         cwd=record.launch_cwd, tool=tool,
                         arguments=arguments or {}, timeout=timeout)
except sandbox.SandboxUnavailable as exc:
    return McpDecision(True, False, "sandbox_unavailable", str(exc)[:200])
except mcp_client.McpTimeout:
    return McpDecision(True, False, "tool_timeout", f"tool exceeded {timeout}s")
except mcp_client.McpProtocolError as exc:
    return McpDecision(True, False, "tool_protocol_error", f"{exc.code}: {exc.message}"[:200])
except OSError as exc:
    return McpDecision(True, False, "tool_failed", type(exc).__name__)
if result.get("is_error"):
    return McpDecision(True, False, "tool_error", "Tool reported an error", result)
return McpDecision(True, True, "ok", "", result)
```

`McpDecision` 的四个字段构成调用方能拿到的全部结构化信息：

| 字段 | 含义 |
| --- | --- |
| `handled` | 是否是本层处理的调用（带命名空间前缀即 true） |
| `ok` | 成功与否；`tool_error` 也算失败 |
| `code` | 上表中的固定错误码 |
| `message` / `result` | 短说明；成功或 `tool_error` 时带规整后的结果 |

**双层 fail closed**：没有启动配置 → `execution_unavailable`；有配置但沙箱不可用 → `sandbox_unavailable`。**绝不回退到普通子进程**——宁可拒绝，也不在无隔离环境里跑第三方代码。ADR 0033 明确写了执行只有容器内 stdio 一条路径；别把 ADR 0031 里 scheduler CLI 的 `AGENT_SANDBOX=off` 回退路径套到 MCP 上。

## 第 4 块：进程清理在 finally

```python
process = None
try:
    async with asyncio.timeout(timeout):
        process = await sandbox.popen(...)
        client = StdioMcpClient(process.stdout, process.stdin)
        await client.initialize(min(timeout, 15.0))
        return await client.call_tool(tool, arguments, timeout)
except TimeoutError as exc:
    raise McpTimeout(f"tool exceeded {timeout}s") from exc
finally:
    if process is not None:
        try:
            process.terminate()
            await asyncio.wait_for(process.wait(), timeout=10)
        except (TimeoutError, OSError):
            pass
        finally:
            process.close()
```

`asyncio.timeout` 包住整个流程（握手+调用），超时抛 `McpTimeout`；`finally` 无论成功失败都终止并回收进程。几个真实参数值得单独记住：

| 环节 | 源码里的值 | 为什么 |
| --- | --- | --- |
| 整个调用预算 | `asyncio.timeout(timeout)`，`timeout = agent_mcp_timeout_seconds`（默认 30s） | 握手与调用共用一个截止线 |
| 握手子预算 | `min(timeout, 15.0)` | 握手不能吃掉全部时间 |
| 退出等待 | `asyncio.wait_for(process.wait(), timeout=10)` | 先温和终止，超时就放弃等待 |
| 子进程环境 | `env={"PYTHONUNBUFFERED": "1"}` | 让 stdout 按行及时送出，避免读侧卡住 |

早期版本有个 bug：管道句柄写反会清掉子端 stdout，导致子进程 `0xC0000142`——这类细节在 ADR 0031 里有记录。测试 `test_mcp_handshake_and_call_share_deadline` 专门断言握手与调用共用同一截止线。

## 可复跑实验：容器内的 fixture server

**前置条件**：Windows + 已按 ADR 0031 暂存运行时；后端依赖齐全。暂存脚本的 `--verify-only` 不是独立开关——源码里 `if not args.confirm: refuse`，所以必须写成 `--confirm --verify-only`，否则退出码 2。

```bash
cd D:/work/career/careerlens/backend
# 0. 首次：暂存解释器 + site-packages + app，并在容器内验证 import
python tools/sandbox_stage.py --confirm --verify-only
# 1. 只读跑一遍：打印报告，不写证据文件
python tools/mcp_sandbox_e2e.py
# 2. 确认无误后才落盘证据
python tools/mcp_sandbox_e2e.py --confirm
```

第 0 步的预期输出里有 `"verify": {"ok": true, ...}`，stdout 含 `staged-ok`；第 1 步打印一整份 JSON 报告，末尾 `"passed": true` 且退出码 0；第 2 步额外把同一份报告写到 `docs/evidence/mcp-sandbox-e2e.json`。脚本每次只刷新 `app` 快照和 fixture server，不重建解释器与 site-packages（`_sync_app()`）。

脚本在 AppContainer 内起一个 fixture MCP server（`backend/tests/fixtures/mcp_stdio_server.py`），跑三次调用：

**先预测，再核对**：

| 调用 | 预期 | 依据 |
| --- | --- | --- |
| `fixture.echo`（参数 `hello from the container`） | 成功，回显文本 | 正常路径；`test_call_tool_returns_text_content` |
| `fixture.boom` | `tool_error` | server 报 isError；`test_tool_error_is_reported_not_raised` |
| `fixture.echo` + 旧指纹 `0*64` | `config_digest_mismatch` | `admit()` 指纹分支；第 49 课 |
| 非文本结果 | 计入 `dropped` 但不返回 | text-only 边界；`normalise_result()` |

本机在不写文件的模式下实跑过第 1 步：`success.code="ok"`、文本为 `hello from the container`、`dropped=0`、`truncated=false`；`tool_error.code="tool_error"`；`stale_digest.code="config_digest_mismatch"`；`passed=true`。落盘证据是 2026-11-29 的同一次结论（SID 与路径为当次机器值）。

**失败恢复**：

| 现象 | 判断 | 恢复 |
| --- | --- | --- |
| `skip: staged runtime missing` | 暂存目录不存在 | 先跑 `sandbox_stage.py --confirm` |
| `skip: MCP sandbox execution is Windows-only` | 非 Windows，脚本故意退出 0 | 换 Windows；CI 可据此跳过 |
| `--verify-only` 报 `refusing to copy/stage without --confirm` | 参数组合不对 | 改成 `--confirm --verify-only` |
| `execution_unavailable` | connector 没登记 `launch_command`/`launch_cwd` | 重新审核并登记启动配置 |
| `sandbox_unavailable` | `AGENT_SANDBOX` 不是 `appcontainer` 或运行时不完整 | 查配置与暂存目录，别改代码回退子进程 |
| 子进程 `0xC0000142` | 管道句柄写反 | 查 `sandbox.popen()` 的三个子端句柄 |
| 想覆盖已有证据 | 默认不写文件 | 确认结果后再加 `--confirm` |

## 常见坑，提前绕开

| 现象 | 原因 | 怎么判断 |
| --- | --- | --- |
| `execution_unavailable` | 没配 launch_command/cwd | 先审核启动配置 |
| `sandbox_unavailable` | 没启用 AppContainer 或缺运行时 | 查 `AGENT_SANDBOX` 配置 |
| 子进程 0xC0000142 | 管道句柄写反 | 看 `sandbox.popen` 的 STARTF 句柄 |
| 结果里没有图片 | 设计如此 | text-only 边界；`dropped` 会计数 |
| 超时后残留进程 | finally 没执行 | 查 terminate/wait/close |
| 想让 e2e 脚本写证据却没写 | 少了 `--confirm` | 脚本默认只打印报告 |
| `--verify-only` 单独跑被拒 | 源码要求同时带 `--confirm` | 写 `--confirm --verify-only` |
| 把 server 的 isError 当成功 | 没读 `is_error` 字段 | 看 `normalise_result()` 返回值 |
| 以为 `manage` 能绕过沙箱 | scope 是准入层概念 | 沙箱不看 scope，只看 OS 能力 |
| 把 e2e 脚本在非 Windows 的 `skip` 当失败 | 脚本故意退出 0 | 看输出首行 `skip:` |

## 边界：fixture 不是真实第三方 server

这里接的是仓库内的 fixture server，证明了协议和隔离链路可用。**真实第三方 MCP server 的版本协商与鉴权未测**，也没有逐 server 的出站白名单（网络默认 deny 由沙箱保证，但不是按 server 配置审核的细粒度策略）。不要声称"任意 MCP 工具都能安全接入"。

## 这些代码在真实项目里落在哪

- 客户端：`backend/app/runtime/agent/mcp_client.py`，常量与规整逻辑。
- 执行：`backend/app/runtime/agent/mcp_execution.py` 的 `execute()`；网关 `agent_internal.py` 的 `/tools/invoke`。
- 验收：`backend/tools/mcp_sandbox_e2e.py`、证据 `docs/evidence/mcp-sandbox-e2e.json`。
- 设计：ADR 0033（容器内 MCP 执行）、ADR 0029（AppContainer）、ADR 0031（沙箱 CLI）。

## 只改一个变量，再跑一次

固定输入：仓库内 fixture server、已暂存的 Windows 运行时、`fixture` connector（白名单 `echo`/`boom`，scope `read`，已启用），超时取 `agent_mcp_timeout_seconds=30`。命令从 `backend/` 执行：

```bash
python -m pytest tests/test_mcp_client.py -q
python -m pytest tests/test_mcp_client.py::test_oversized_result_is_truncated_and_non_text_dropped -q
python -m pytest tests/test_agent_mcp_execution.py -q
python tools/mcp_sandbox_e2e.py
```

**先预测，再核对**：

| 组别 | 只改的变量 | 先写下你的预测 | 本次实测 / 预期 | 源码依据 |
| --- | --- | --- | --- | --- |
| 客户端全量 | 无 | | `9 passed in 1.50s` | `tests/test_mcp_client.py` 九个用例 |
| 结果规整 | 单个文本块 30000 字符 | | 保留 20000 字符，`truncated=true` | `MAX_TEXT_CHARS` 与 `text[:remaining]` |
| 结果规整 | 51 个文本块 + 1 个图片块 | | 返回 50 项，`dropped=2` | `MAX_CONTENT_ITEMS` 与"非文本丢弃并计数" |
| 错误分类 | 工具返回 `isError=true` | | `is_error=true`，不抛异常 | `test_tool_error_is_reported_not_raised` |
| 执行层全量 | 无 | | `17 passed in 2.10s` | `tests/test_agent_mcp_execution.py` |
| e2e 调用 | `fixture.echo` → `fixture.boom` | | `ok` → `tool_error` | server 报 isError |
| e2e 调用 | 指纹传 `0*64` | | `config_digest_mismatch` | 第 49 课的 `admit()` |
| e2e 调用 | 不传旧指纹（用 `record.config_digest`） | | `ok`，文本 `hello from the container` | `docs/evidence/mcp-sandbox-e2e.json` |

上面 4 条命令的输出都是本机实跑：前两组是 pytest 计数，最后一组是不写文件的 e2e 报告。注意"非文本结果被丢弃"并非完全不留下痕迹——`dropped` 会加一，但不会把 base64 送进模型上下文。

**为什么先用 pytest 再用 e2e**：pytest 用假进程和假流精确控制帧形状，能稳定制造"超长文本"这类边界；e2e 只跑固定的三次调用，胜在证明真实 AppContainer 链路。两者互相补位，不能互相替代。

## 换个输入检验一下

**新案例**：server 返回 `content` 为 51 个 text 块，每块 100 个英文字符，外加 1 个 image 块；`isError` 未设置。请先作答：客户端返回多少项 `content`、`dropped` 是多少、`truncated` 是 true 还是 false？再问：如果换成 1 个 30000 字符的 text 块，`truncated` 和 `dropped` 又各是多少？

<details>
<summary>展开参考答案与推理</summary>

1. 第一种输入返回 **50 项** text，`dropped=2`，`truncated=false`。前 50 块填满 `MAX_CONTENT_ITEMS=50`，第 51 块因超额被跳过（`dropped` 加一）；image 块非文本也被跳过（`dropped` 再加一）。文本累计 5000 字符，远低于 20000，所以没有触发截断。
2. 第二种输入返回 **1 项**、`dropped=0`、`truncated=true`。`remaining = 20000 - 0`，`text[:20000]` 截到预算上限，累计量正好等于阈值，于是 `truncated = total >= MAX_TEXT_CHARS` 为真。
3. 容易混淆："`truncated=true` 表示有块被丢弃"。不是。两个字段分工不同：`dropped` 记被跳过的块数（非文本、超项数、超文本预算），`truncated` 只看文本累计量是否触顶。第一种输入丢了 2 块却没截断；第二种一块没丢却截断了。
4. 容易混淆："`isError` 缺省时客户端自己猜一个失败"。不是。`is_error = bool(result.get("isError"))`，没这个字段就是 `false`；是否失败由 server 明确报告，不由客户端推断。
5. 容易混淆："客户端会转发 resource_link 给模型做引用"。不会。只保留 `type == "text"`，其余类型统一丢弃，这是 ADR 0033 的 text-only 边界。

</details>

## 能证明什么 / 不能证明什么

**机器验证**：`tests/test_mcp_client.py` 整文件 `9 passed`，覆盖握手、工具列表、文本回传、工具错误、慢工具超时、超大结果截断、非法帧与提前关闭；`tests/test_agent_mcp_execution.py` `17 passed`，覆盖 fail closed、无沙箱拒绝、四类失败映射、旧指纹拒绝与网关透传。`tools/mcp_sandbox_e2e.py` 本机只读运行得到 `passed=true`，三次调用的错误码与证据 JSON 一致；证据文件由带 `--confirm` 的落盘运行产生。

**源码规则推算**：50 项/20000 字符/64 KiB 三个上限来自模块常量；`initialize` 与 `tools/call` 共用同一超时预算；`finally` 里 `terminate → wait(10) → close` 的无条件回收。这些结论来自读源码与单元测试，不依赖真实 server 的配合。

**明确未验证**：接的是仓库内 fixture server，**不是真实第三方 MCP server**；真实 server 的协议差异、版本协商与鉴权未测。没有实现 sampling/roots 和服务器主动请求（按设计忽略）。网络是 AppContainer 粗粒度隔离，**没有逐 server 的出站白名单**。没有在真实供应商、真实用户任务里验证工具语义与计费；真人真机、真实安装与用户试学未做；签名与自动更新按用户决定不做。不要把"fixture 跑通"写成"任意 MCP 工具都能安全接入"。

## 下一步

下一课 [51 AppContainer 沙箱与攻击矩阵](51-AppContainer沙箱与攻击矩阵.md) 讲隔离是谁强制的：AppContainer 的能力边界、T14/T16 攻击矩阵、暂存运行时为什么不用 venv，以及"网络默认 deny"到底意味着什么。
