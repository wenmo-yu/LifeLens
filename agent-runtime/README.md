# LifeLens Agent Core

自研 Agent Core 与 Runtime JSONL v1 双向协议实现：覆盖模型→工具→回灌主循环、审批屏障、取消、安全断点恢复与执行预算。

CLI 只向 stdout 写 JSONL 协议帧，由调度器负责模型接入、业务库与权限控制。

## 运行

需要 Node 22。TypeScript 使用 Node 内置类型剥离，无需安装依赖：

```bash
cd agent-runtime
node --test tests/*.test.ts   # 23 项：引擎 8 + 协议(帧/取消) 4 + 方法/事件契约 9 + CLI 1
node src/cli.ts               # stdio JSONL 入口，等待 scheduler 帧
```

CLI 只向 stdout 写 JSONL 协议帧；诊断写 stderr。Scheduler → CLI 请求使用 `s-<n>` ID，CLI → Scheduler 请求使用 `c-<n>` ID。

## 测试覆盖

| 行为 | 测试 |
| --- | --- |
| 零工具正常结束；工具参数分片、重复 delta 幂等、结果回灌后再进入模型 | `tests/engine.test.ts` |
| 截断/非法 JSON 不产生工具意图；慢速流取消后不执行工具 | `tests/engine.test.ts`（T28/T32） |
| 三个工具中间需审批：后续工具不越过屏障；批准后只执行剩余项；拒绝生成结构化结果 | `tests/engine.test.ts`（T29） |
| 预算跨轮累计后停止；断点 JSON 往返与旧版本拒绝 | `tests/engine.test.ts`（T36） |
| 半行缓冲、CRLF/巨帧/非法 UTF-8 拒绝；取消请求不与长任务互相阻塞 | `tests/protocol.test.ts`（T32） |
| `gateway.invoke` 双向配对；CLI 子进程 stdout 全是合法帧 | `tests/cli.test.ts` |
| 未知方法、缺必填参、重复请求 id、活动 Run 冲突、旧代 `runtime_generation` 都有确定错误码；`runtime.ping` 返回绑定状态 | `tests/methods.test.ts`（T09/T27） |

方法注册表与错误码冻结在 [`contracts/runtime-jsonl-v1.methods.json`](../contracts/runtime-jsonl-v1.methods.json)。
