# 41 · capability 五元组与里程碑 M5：把一次执行锁死

第六编最后一课先看 capability——一个 HMAC 令牌怎样把一次执行限定在"指定用户、会话、Run、尝试、代次"里，然后验收 M5。 [上一课：40 三阶段结算](40-三阶段结算ACK不算成功.md) · 下一课：42 模型网关与流式 SSE（第七编开始）

**对应版本**：按当前 `backend/app/runtime/agent/capability.py` 与 `backend/app/api/routes/agent_internal.py` 核对。
**对应源码**：`backend/app/runtime/agent/capability.py`、`backend/app/api/routes/agent_internal.py::_capability`。
**前置**：第 40 课的 `state/settlement.json`。
**本篇产出**：`state/capability.json` + 勾选 M5。

---

## 先把上一课的产出接上

```bash
python3 -c "
import sys; sys.path.insert(0, 'examples/tutorials')
from course.state import read
s = read('settlement')
print('接上第 40 课：业务事实 =', s['truth'])
"
```

## 第 1 块：五元组是什么

`capability.py` 的 dataclass：

```python
class Capability:
    user_id: str
    session_id: str
    run_id: str
    attempt: int
    runtime_generation: int
    expires_at: int
```

scheduler 绑定会话与代次后签发令牌。五个字段把一次执行锁死在：

| 字段 | 锁住什么 |
| --- | --- |
| `user_id` | 只能操作这个用户的数据 |
| `session_id` | 只能在这个会话里 |
| `run_id` | 只能对应这一次 Run |
| `attempt` | 只能是第几次尝试（重试后旧的失效） |
| `runtime_generation` | 只能是当前代次（换代后旧的失效） |

`expires_at` 加时间上限。

## 第 2 块：HMAC 签发与校验

密钥来自配置：

```python
material = f"{settings.auth_token_pepper}|agent-capability|v{VERSION}"
return hashlib.sha256(material.encode()).digest()
```

令牌用 HMAC 签发，客户端改不了内容——改一个字节，签名就不匹配。网关的 `_capability` 校验时：

1. 验签；
2. 查 Run，核对 `user_id` / `session_id` / `attempt` / 状态 / `executor_kind`；
3. 用 `undefer(AgentRun.payload)` 显式加载角色快照，做工具收窄（第 43 课）。

**一个真实 bug 的教训**：早期网关代码用 `session.get(AgentRun, ...)`，`payload` 列是 deferred 的，读角色快照时触发 `MissingGreenlet`。修复是用 `undefer()` 显式加载。这个坑记在工作日志里——deferred 列在异步 context 里访问要小心。

## 第 3 块：为什么需要 attempt 和 generation

只用 `run_id` 不够吗？不够。考虑两个场景：

1. **重试**：Run 尝试了 2 次，`attempt=1` 的旧执行如果没死透，可能还在调工具。`attempt` 让网关只接受当前 attempt。
2. **换代**：会话重置（`runtime_generation` 递增），旧代次的令牌全失效，即使 run_id 相同。

这两个字段配合第 37 课的 `fencing_token` 和第 40 课的结算语义，构成完整的"旧执行隔离"体系。

**先预测，再核对**：

| 篡改/情形 | 结果 | 依据 |
| --- | --- | --- |
| 改 user_id | 签名失败 | HMAC |
| 用旧 attempt 的令牌 | 409 不匹配 | attempt 校验 |
| 换代后用旧令牌 | 拒绝 | generation 校验 |
| 过期令牌 | 拒绝 | expires_at |

## 第 4 块：角色快照也在 payload 里

第 44 课会讲角色：`run.payload["role"]` 冻结了角色配置与工具白名单。网关从 capability 定位到 Run，读 payload 里的角色快照做工具收窄——模型不能靠改提示词提权，因为白名单是服务端在触发时冻结的。

## 第 5 块：跑一次校验实验

`tests/test_agent_gateway.py` 或 `test_agent_api.py` 有 capability 相关测试。核对：

| 断言 | 证明 |
| --- | --- |
| 正常令牌能调工具 | 基线 |
| 改过的令牌被拒 | HMAC 有效 |
| attempt/generation 不符被拒 | 五元组生效 |

## 第 6 块：勾选 M5

```bash
python3 -c "
import sys; sys.path.insert(0, 'examples/tutorials')
from course.state import write, read
write('capability', {
  'five_tuple': ['user_id','session_id','run_id','attempt','runtime_generation'],
  'hmac': True,
  'expires_at': True,
  'deferred_payload_fix': 'undefer'
})
c = read('checks'); c['M5']['done'] = True; write('checks', c)
print('M5 已勾选')
"
```

M0–M5 完成。你的系统现在既能干活又可靠：可追溯、可重放、抗中断、写只落一次、旧执行隔离。

## 能证明什么 / 不能证明什么

| 档位 | 本课能给出的东西 | 依据 |
| --- | --- | --- |
| 源码事实 | 五元组、HMAC、校验流程、undefer 修复 | `capability.py`、`agent_internal.py` |
| 本机验证 | 令牌篡改/过期被拒 | pytest 测试 |
| 未验证 | 真实攻击场景、真实换代时序 | 未实测 |

## 本篇产物 → 被谁用

`state/capability.json` + M5 勾选完成。第七编「完整产品」会把前面所有能力接进工作台，跑通一次完整分析。

## 下一步

第 42 课「模型网关与流式 SSE」（B6 交付，届时链接补上）开始第七编：模型客户端怎样接、工具分片怎样装配、网关的职责边界在哪。
