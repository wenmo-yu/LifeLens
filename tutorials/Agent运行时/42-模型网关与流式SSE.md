# 42 · 模型网关与流式 SSE：模型客户端不是 Agent SDK

林澈的配置里写着 `provider=deepseek-compatible`。他问：既然要接模型，为什么不直接装一个 Agent SDK，让框架帮我们处理循环、工具和会话？

这一课回答这个问题，并讲清 CareerLens 的模型网关具体做什么：把 OpenAI-compatible 的 SSE 流转成自己的 `delta`/`tool_call`/`done` 事件，装配工具、处理重试和 usage，同时把 API key 留在网关侧。阅读约 22 分钟，动手约 20 分钟。需要 Python 后端依赖跑一致性服务器；**不需要真实供应商密钥**。 [上一课：会话 Run 与三阶段结算](41-会话Run与三阶段结算.md) · [下一课：写工具审批与幂等账本](43-写工具审批与幂等账本.md)

**对应版本**：接口按 `backend/app/runtime/agent/model.py` 与 ADR 0012/0026 核对。

**对应源码**：`backend/app/runtime/agent/model.py`、`backend/tools/openai_conformance_server.py`、`backend/app/api/routes/agent_internal.py`。

---

## 先把"模型客户端"和"Agent SDK"分开

这是 V4 最重要的一条设计判断（ADR 0001/0004）：

- **模型客户端**只负责把提示词和工具定义发给一个 HTTP 接口，把返回的流解析成文本片段和工具调用。官方 `openai` 包或任何 OpenAI-compatible HTTP 客户端都属于这一类，可以用。
- **Agent SDK**还要管 Agent 循环、会话状态、工具调度、审批、事件、宿主管控。这些在 CareerLens 里由自研 Core 和业务库负责。**不引入、不 fork、不 vendor**。

为什么不用 SDK 省事？解包研究显示，WorkBuddy 用 SDK 省掉的是循环本体，省不掉权限、审批、压缩、ACP/自定义协议、会话隔离和宿主控制。CareerLens 还要承接业务库唯一权威、fencing 和桌面进程边界，外围工作量不会减少；SDK 的 `RunState` 是引擎内部状态，和 CareerLens 的 Run/事件/审批语义不同，强行映射会产生第二权威。

所以网关这一层只做"模型客户端"该做的事。

<details>
<summary>一张图（文字版在下面）</summary>

```mermaid
%%{init: {"theme":"base","themeVariables":{"fontFamily":"system-ui, sans-serif","fontSize":"14px","lineColor":"#55746c","edgeLabelBackground":"#f4f8f6"},"flowchart":{"nodeSpacing":20,"rankSpacing":26,"curve":"basis"}}}%%
flowchart TB
    accTitle: 模型网关把供应商 SSE 规整成三种事件
    accDescr: 无密钥的 CLI 请求内部网关，网关校验 capability 与工具白名单后由 stream_provider 调用供应商 SSE，把 choices.delta 与 usage 规整为 delta、tool_call、done 三类事件回传，失败则有限重试并写诊断。
    CLI["CLI 进程<br/>无 API key"] --> G["内部网关 /internal/agent/model/complete"]
    G --> V["校验 capability + 工具白名单"]
    V --> S["stream_provider()<br/>模型客户端"]
    S --> P["供应商 SSE<br/>choices[].delta / usage / [DONE]"]
    P --> E["规整为 delta / tool_call / done"]
    E --> CLI
    S -.429/5xx/超时.-> R["有限重试 + 诊断"]
```

CLI 看不到 key，也看不到供应商协议细节；它只收到冻结的 JSONL v1 事件。

</details>

## 一张地图：网关替 CLI 扛了什么

| 职责 | 在哪做 | CLI 看到什么 |
| --- | --- | --- |
| 身份与工具白名单 | 内部网关校验 capability，按角色取交集 | 只能调用被允许的工具 |
| SSE 流解析 | `stream_provider()` 消费 `data:` 帧 | `delta` 文本片段 |
| 工具分片装配 | 只在完整 JSON 参数收齐后发 `tool_call` | 一条完整工具意图 |
| usage 与成本 | 请求 `stream_options.include_usage` | `usage_known=true/false` 诊断 |
| 重试 | 429/5xx/超时/连接错误有限重试 | 成功流或 `done(model_unavailable)` |
| 密钥 | 留在网关配置里 | 永远看不到 |

## 第 1 块：demo、scripted 与远程 provider

`model.py` 里有三条路径：

- `demo`：确定性答复，按问题关键字选择工具或结论，不发网络请求。教程默认走这条。
- `scripted`：按脚本返回预设轮次，用来测多轮和工具调用。
- 远程：OpenAI-compatible 的 `httpx.AsyncClient.stream`，接 DeepSeek 等兼容接口。

三条路径对 CLI 暴露**相同的事件形状**：先若干 `delta`，再可能的 `tool_call`，最后 `done`。这样 CLI 不需要知道 provider 是本地还是远程，也不需要处理不同供应商的字段差异。

```python
# backend/app/runtime/agent/model.py（精简）
def stream_turn(messages, tools, *, provider, script=None):
    turn = demo_turn(...) if provider == "demo" else scripted_turn(...)
    for chunk in split(turn.text):
        yield {"type": "delta", "text": chunk}
    for call in turn.tool_calls:
        yield {"type": "tool_call", **call}
    yield {"type": "done", "stop_reason": turn.stop_reason, "usage": ...}
```

上面那段是把两步合并的示意（标"精简"）。真实源码把它们拆成**选路 + 发射**两步：`build_turn()` 按 provider 选出或造出一个 `ModelTurn`，`stream_turn()` 只管把这个 `ModelTurn` 发射成三种事件。远程路径则走 `stream_provider()`，但它 yield 出的事件种类完全一致。

```python
# backend/app/runtime/agent/model.py（原文节选）
def build_turn(messages, tools, *, provider, script=None):
    if len(messages) > MAX_MESSAGES:
        raise ValueError("Too many messages for one turn")
    if sum(len(str(message.get("content", ""))) for message in messages) > MAX_CHARS:
        raise ValueError("Conversation exceeds the model prompt budget")
    if provider == "demo":
        return demo_turn(messages, tools)
    if provider == "scripted" and script is not None:
        return scripted_turn(messages, script)
    raise ModelUnavailable("unsupported_provider")

async def stream_turn(turn: ModelTurn) -> AsyncIterator[dict]:
    """Emit deltas, then tool intents, then a done marker."""
    for chunk in _chunks(turn.text):          # _chunks 默认按 24 字符切片
        yield {"type": "delta", "text": chunk}
        await asyncio.sleep(0)
    for call in turn.tool_calls:
        yield {"type": "tool_call", **call}
    yield {"type": "done", "stop_reason": turn.stop_reason, "usage": turn.usage}
```

两个上限要先记住：`MAX_MESSAGES = 40`、`MAX_CHARS = 60_000`。消息条数或正文字符数超限会在选路阶段就抛 `ValueError`，不会发出网络请求——这是提示词预算在网关侧的第一道闸。`demo` 路径的 `demo_turn()` 先看有没有工具结果：没有就在可用工具里提议调用 `search_evidence`，有就基于证据拼出带证据编号的答复，全程不发网络请求。

## 第 2 块：工具分片为什么等完整 JSON

SSE 流里，工具调用的参数可能分多帧到达：先来 `{"name":"search_`，再来 `evidence","arguments":{"q":...}}`。如果把半截 JSON 发给 CLI，工具层无法解析，会误判为无效调用。

网关的做法是攒片段，直到参数完整再发一条 `tool_call`。一致性服务器的 `tool` 模式专门制造这种分片；本地测试能覆盖这条路径，不需要真实供应商。（模式名以源码为准：`backend/tools/openai_conformance_server.py` 的注释列出 `ok`、`tool`、`bad_tool`、`rate_limit`、`server_error`、`slow`、`no_usage`。）

真实源码用两个函数完成"攒片段"和"定稿"：

```python
# backend/app/runtime/agent/model.py（原文节选）
def _consume_frame(body, calls):
    """Fold one SSE payload into streamed text and partial tool calls."""
    text = ""
    finish = ""
    choices = body.get("choices") or []
    if choices and isinstance(choices[0], dict):
        choice = choices[0]
        delta = choice.get("delta") or {}
        text = str(delta.get("content") or "")
        for fragment in delta.get("tool_calls") or []:
            index = int(fragment.get("index", 0) or 0)
            call = calls.setdefault(index, {"id": "", "name": "", "arguments": ""})
            if fragment.get("id"):
                call["id"] = str(fragment["id"])
            function = fragment.get("function") or {}
            if function.get("name"):
                call["name"] = str(function["name"])
            if function.get("arguments"):
                call["arguments"] += str(function["arguments"])   # 分片累加
        if choice.get("finish_reason"):
            finish = str(choice["finish_reason"])
    usage, known = _parse_usage(body.get("usage"))
    return text, finish, usage if known else None

def _finalize_tool_calls(calls, allowed):
    """Only emit complete, whitelisted calls; a single failure drops them all."""
    ready = []
    for index in sorted(calls):
        call = calls[index]
        name = call["name"]
        if not name or name not in allowed:
            return [], "tool_not_allowed"
        raw = call["arguments"].strip()
        try:
            args = json.loads(raw) if raw else {}
        except json.JSONDecodeError:
            return [], "invalid_tool_args"
        if not isinstance(args, dict):
            return [], "invalid_tool_args"
        ready.append({"id": call["id"] or f"call-{index}", "name": name, "args": args})
    return ready, None
```

`calls` 是按 `index` 索引的字典，每来一帧就把 `arguments` 字符串**追加**上去；只有在流结束后 `_finalize_tool_calls()` 才对完整字符串做 `json.loads`。任何一帧名字不在白名单、参数不是合法 JSON，都会让**全部**工具调用被丢弃并返回错误码（`tool_not_allowed` / `invalid_tool_args`），不会把半截调用发出去。配合的工具白名单里，`_validate_tools()` 要求工具定义是列表、名字非空且不重复、参数 schema 是字典；网关再按 capability 所属 Run 的角色快照取交集——角色收窄在这里生效，模型报价里没有的工具不会出现。

## 第 3 块：usage 缺失与有限重试

远程请求会带 `stream_options.include_usage=true`，但供应商可以忽略。网关据此设 `usage_known`：有 usage 就记 token 与成本，没有就明确标未知，不猜一个数字。

重试只针对可恢复错误：`rate_limit`（429）、`upstream_error`（5xx）、`timeout`、`connection_error`。其他错误直接失败，避免把业务错误重试成雪崩。超时用配置 `agent_model_stream_timeout_seconds`，未设置时回退 `ai_timeout_seconds`。

CLI 侧收到 `done(model_unavailable)` 会把 Run 结算为 `failed`，并在事件里留下失败原因——不会假装成功，也不会无限等待。

`backend/app/runtime/agent/model.py` 里这几处是重试与 usage 的权威定义：

| 常量 / 函数 | 真实取值或行为 | 影响 |
| --- | --- | --- |
| `_RETRYABLE` | `{"rate_limit", "upstream_error", "timeout", "connection_error"}` | 只有这四类进入重试 |
| `_failure_reason()` | 429→`rate_limit`，5xx→`upstream_error`，401/403→`authentication`，超时→`timeout`，请求错误→`connection_error` | 决定失败码与是否重试 |
| `_parse_usage()` | 有 `usage` 帧就返回 `(token 字典, True)`，否则 `({0,0}, False)` | `usage_known` 的来源 |
| `_RemoteConfig.from_settings()` | 超时取 `agent_model_stream_timeout_seconds` 或回退 `ai_timeout_seconds=60`；重试数默认 `agent_model_retries=2` | 重试次数与等待上限 |

还有一个关键条件藏在重试循环里：`if failure in _RETRYABLE and not emitted and attempt < cfg.retries`。`not emitted` 表示**一旦已经向 CLI 发出过任何 `delta`，就不再重试**——否则重连会把半段答复再发一遍，造成重复文本。这是"有限重试"比"无脑重试"更安全的原因。

## 可复跑实验：一致性服务器

本地兼容服务器能注入失败模式，覆盖"MockTransport 测不到"的传输层行为。

```bash
cd D:/work/career/careerlens/backend
# 命令行 --port 默认是 8123；脚本内部 serve() 的默认 0 才是随机端口
python tools/openai_conformance_server.py --port 8123
```

模式作为 URL 路径段提供，源码里真实支持的模式是：`ok`（默认）、`tool`（工具分片）、`bad_tool`（非白名单工具）、`rate_limit`（429）、`server_error`（5xx）、`slow`（读超时）、`no_usage`（缺 usage）、`bad_request`。路径格式是 `/v1/{mode}/{fail}/{delay}/chat/completions`：`fail=N` 让 `rate_limit` 前 N 次失败，`delay=S` 让 `slow` 睡眠 S 秒。

**前置条件**：`backend/.venv` 已装 dev 依赖（缺依赖时 `pip install -e '.[dev]'`）；测试用真实 HTTP 套接字连本地一致性服务器，通过 fixture 自动起停，**不需要真实供应商密钥**，也不访问外网。本机首次跑若报原生模块加载错误，重建 `.venv` 再装依赖，不要用系统 Python 直接跑。

**命令**：在 `backend/` 下执行下面这条（pytest 会自己拉起一致性服务器并选随机端口）：

```bash
cd D:/work/career/careerlens/backend
./.venv/Scripts/python.exe -m pytest tests/test_agent_model_conformance.py -q
```

macOS/Linux 把 `./.venv/Scripts/python.exe` 换成 `./.venv/bin/python`。想手工观察时，先按上面的 `--port 8123` 起服务，再按源码注释设好环境变量：`AI_BASE_URL=http://127.0.0.1:8123/v1 AGENT_MODEL_PROVIDER=local AI_API_KEY=conformance AGENT_MODEL_NAME=conformance-model`。

**先预测，再核对**：

| 场景 | 先写下你的预测 | 预期结果 | 源码依据 |
| --- | --- | --- | --- |
| `ok` 正常模式 | 有文本、usage 已知 | `delta` → `done`，`usage_known=true`，`usage={"input_tokens":128,"output_tokens":24}` | `test_streams_text_and_usage_over_real_socket` |
| `no_usage` | 正常答复，usage 未知 | `usage_known=false`，`usage` 全 0，文本仍以「你好，」开头 | `test_missing_usage_is_marked_unknown_not_zero` |
| `tool` | 一条完整 `tool_call`，不是半截 JSON | `name=search_evidence`、`args={"query":"Docker","limit":3}`、`stop_reason=tool_calls` | `test_tool_call_fragments_are_assembled` |
| `bad_tool` | 非白名单工具被丢 | 没有 `tool_call`，`stop_reason=tool_not_allowed` | `test_non_whitelisted_tool_is_dropped_with_reason` |
| `rate_limit` fail=2 / fail=99 | 前者重试成功、后者失败关闭 | fail=2 得到正常文本；fail=99 得到 `done(model_unavailable)` 且 `error=rate_limit` | `test_rate_limit_is_retried_and_then_succeeds`、`test_persistent_rate_limit_fails_closed` |
| `server_error` | 上报不用异常抛出 | `stop_reason=model_unavailable`、`error=upstream_error` | `test_upstream_error_is_reported_not_raised` |
| `slow` | 超时后失败，不挂住 CLI | `error=timeout` | `test_timeout_is_reported_as_timeout` |

**预期输出与失败恢复**：上面的表格列的是源码里的真实断言，不是本机实测记录；具体 `passed` 数随依赖版本变化，属于机器验证项，换环境要重跑。若某条断言不符，先确认测试在 `backend/` 目录、用 `.venv` 解释器；手工模式再核对 `AI_BASE_URL` 的 `/v1` 前缀与 `AGENT_MODEL_PROVIDER=local`。fixture 会自动关闭服务器，重跑即可恢复，不留下端口占用。

**真实供应商未验证**：本地一致性服务器是"真实 HTTP 上的测试替身"，它只能证明网关的解析、分片、重试代码路径正确，**不能证明** DeepSeek/OpenAI 的真实语义、计费或限流行为。真实密钥端到端验收**未做**，不要拿本节结果代替。

## 常见坑，提前绕开

| 现象 | 原因 | 怎么判断 |
| --- | --- | --- |
| 工具调用参数半截 | 供应商分片提前转发 | 看网关是否等完整 JSON 再发，参考 `_finalize_tool_calls` |
| usage 是 0 或瞎猜 | 供应商忽略 include_usage | 应标 `usage_known=false`，不要填 0 冒充已知 |
| 429 一直重试不停 | 重试集合外错误也在重试 | 只重试 `_RETRYABLE` 四类，且要 `not emitted` |
| 换了 provider 就要改 CLI | 混淆模型客户端与 Agent SDK | 事件形状应保持一致，改的是网关不是 CLI |
| 把一致性服务器当真供应商 | 测试替身无法覆盖计费与限流语义 | 真实供应商验收未做，明确标"未验证" |

## 这些代码在真实项目里落在哪

- 模型层：`backend/app/runtime/agent/model.py` 的 `stream_provider()`、`_validate_tools()`、`_RETRYABLE`。
- 网关：`backend/app/api/routes/agent_internal.py` 的 `/model/complete`，负责 capability 与白名单。
- 一致性服务器：`backend/tools/openai_conformance_server.py`，ADR 0026。
- 设计判断：ADR 0001/0004（自研 Core）、ADR 0012（模型网关）、T27 依赖门禁（禁止 Pi/OpenAI Agents SDK 进入依赖）。

## 只改一个变量，再跑一次

前面覆盖的是"各模式各自的预期"。这一节只改一致性服务器路径里的 `fail=N` 一个变量，看重试边界在哪。固定输入是同一段文本、同一个 `rate_limit` 模式、同一份分页配置，只把 `fail` 从 2 改成 99。

测试用 URL 构造器是 `query(base, "rate_limit", fail=2)` 与 `query(base, "rate_limit", fail=99)`，对应两条真实测试：

```bash
cd D:/work/career/careerlens/backend
./.venv/Scripts/python.exe -m pytest tests/test_agent_model_conformance.py::test_rate_limit_is_retried_and_then_succeeds tests/test_agent_model_conformance.py::test_persistent_rate_limit_fails_closed -q
```

macOS/Linux 换成 `./.venv/bin/python`。fixture 会自动起停本地一致性服务器，不需要真实密钥。

**先预测，再核对**：

| 只改的变量 | 先写下你的预测 | 预期结果 | 源码依据 |
| --- | --- | --- | --- |
| `rate_limit` fail=2（默认 retries=2） | 前两次 429、第三次成功 | 得到正常文本，`done` 不带 `error` | `test_rate_limit_is_retried_and_then_succeeds` |
| 改成 `rate_limit` fail=99 | 重试耗尽 | `done(model_unavailable)`、`error=rate_limit`、文本为空 | `test_persistent_rate_limit_fails_closed` |
| `rate_limit` 但已经发出过 `delta` | 不再重试 | 以已有输出结束，不重复文本 | 重试条件里的 `not emitted` |
| 换 `server_error` 模式 | 5xx 也重试，但会耗尽 | `error=upstream_error` | `_RETRYABLE` 含 `upstream_error` |

核对重点是两条测试的分工：fail=2 证明"可恢复错误会重试并成功"，fail=99 证明"重试耗尽会明确失败而不是挂住或假装成功"。两者只差 `fail` 一个数，其余输入完全相同。

**为什么这个变量值得改**：`fail=N` 直接卡在"几次算暂时故障、几次算永久故障"的边界上。改它就能验证有限重试的真实语义，而不是停在"文档说会重试"的印象。注意这仍是本地一致性服务器上的验证，真实供应商的限流恢复行为**未验证**。

**失败恢复**：若 fail=2 没成功，检查 `agent_model_retries` 是否被环境改成小于 2；若 fail=99 挂住，检查 `agent_model_stream_timeout_seconds`。fixture 自动清理，重跑即可恢复。

## 换个输入检验一下

一个新情形，先作答再展开答案。

**新情形**：某兼容供应商返回的 SSE 帧里带了两个工具调用，第一个的 `index=0`、`name=search_evidence`、参数分片拼完后是合法 JSON；第二个的 `index=1`、`name=dangerous_shell`，但 `dangerous_shell` 不在白名单里。CLI 会收到哪个工具调用？会不会先执行合法的那个、再拒绝危险的那个？

请先写下判断，再核对。

<details>
<summary>展开参考答案与推理</summary>

1. **CLI 一个工具调用都收不到。** `_consume_frame` 会把两帧都攒进 `calls` 字典；`_finalize_tool_calls` 按 `index` 升序遍历，遇到 `index=1` 的名字不在 `allowed` 集合里，立刻 `return [], "tool_not_allowed"`——**整体丢弃**，不是只丢非法的那个。
2. **不会"先执行合法再拒绝危险"。** 定稿发生在所有帧收完之后，是"要么全发、要么全不发"。返回的 `done` 事件里 `stop_reason=tool_not_allowed`、`error=tool_not_allowed`，CLI 据此把这一轮结算为失败，而不是部分执行。
3. **对应测试是 `test_non_whitelisted_tool_is_dropped_with_reason`**：它用 `bad_tool` 模式让分片拼出一个 `dangerous_shell`，断言没有 `tool_call` 事件、`stop_reason=tool_not_allowed`。

**容易混淆的说法**："白名单逐个工具生效"——错，一处失败就整体丢弃。"分片到达时就校验名字"——错，分片只累加字符串，校验在流结束的 `_finalize_tool_calls`。"拒绝就是抛异常"——错，网关把失败装进 `done` 的 `error` 字段返回，CLI 能正常结算为 failed。

</details>

## 能证明什么 / 不能证明什么

| 档位 | 本课能给出的东西 | 依据 |
| --- | --- | --- |
| 机器验证 | 分片拼成一条完整 `tool_call`；非白名单工具被整体丢弃；`no_usage` 标 `usage_known=false`；fail=2 重试成功、fail=99 失败关闭；5xx/超时给出明确错误码 | `tests/test_agent_model_conformance.py`、`tests/test_agent_gateway.py` 的真实断言；本机通过数随环境变化，换环境需重跑 |
| 源码规则推算 | 请求带 `stream_options.include_usage=true`；重试集合是 `_RETRYABLE` 四类且要求 `not emitted`；工具定稿在流结束后统一做 `json.loads` | `backend/app/runtime/agent/model.py` 的现读代码；这是阅读源码推出的行为，不是对真实供应商的实测 |
| 真实用户 / 真实供应商未验证 | DeepSeek/OpenAI 的真实语义、计费、限流恢复、超时表现；真实密钥端到端 | 本地一致性服务器是"真实 HTTP 上的测试替身"，无法证明供应商行为；**未验证**，不要写成已验收 |

一句话记法：测试能证明"网关的解析/分片/重试代码路径正确"，源码能推算"事件形状怎样保持一致"，而真实供应商语义与计费本课**未验证**。

## 下一步

下一课 [43 写工具审批与幂等账本](43-写工具审批与幂等账本.md) 讲模型提出写操作后，服务端怎样用 approval + digest + 单次 invocation 保证"批准一次只写一次"，以及重启恢复为什么不会把已写内容重复落库。
