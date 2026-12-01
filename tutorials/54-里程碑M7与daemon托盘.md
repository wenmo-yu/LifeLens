# 54 · 里程碑 M7 + daemon 与托盘：谁管窗口，谁管进程

第八编最后一课先看进程边界：Tauri Host 管窗口、daemon 管进程监督、Agent CLI 每会话独立——关掉窗口为什么不中断 Run。然后验收 M7。 [上一课：53 AppContainer 沙箱](53-AppContainer沙箱与攻击矩阵.md) · 下一课：55 做一个别人能复跑的练习（第九编开始）

**对应版本**：按当前 `backend/app/runtime/daemon/` 与 `contracts/daemon-control-v1.json` 核对。
**对应源码**：`backend/app/runtime/daemon/`、`contracts/daemon-control-v1.json`、`desktop/src-tauri/`。
**前置**：第 53 课的 `state/sandbox.json`。
**本篇产出**：`state/daemon.json` + 勾选 M7。

---

## 先把上一课的产出接上

```bash
python3 -c "
import sys; sys.path.insert(0, 'examples/tutorials')
from course.state import read
s = read('sandbox')
print('接上第 53 课：OS 隔离 =', s['mechanism'])
"
```

## 第 1 块：三个进程边界

V4 的进程边界按状态权威划分：

| 进程 | 管什么 | 不管什么 |
| --- | --- | --- |
| Tauri Host | 窗口、托盘、原生文件对话框 | 不生成回答、不监督长期进程 |
| 用户级 daemon | 进程监督、调度、心跳 | 不生成回答、不直连业务库 |
| Agent CLI | 每会话独立的执行循环 | 不直连业务库（走网关） |
| FastAPI + 业务库 | Run/会话/事件/审批/证据唯一事实 | — |

**关键**：daemon **不生成回答**，CLI **不直连业务库**。回答由 CLI 经网关调模型产生，事实由 FastAPI 事务写入。这样职责清晰，不会出现"谁都能改事实"的混乱。

## 第 2 块：daemon 控制协议

`contracts/daemon-control-v1.json` 定义五条命令：

| 命令 | 作用 |
| --- | --- |
| `hello` | 握手、版本协商 |
| `ping` | 存活检查 |
| `status` | 查询监督状态 |
| `restart` | 重启被监督进程 |
| `stop` | 停止 |

`daemon/` 下的模块分工：`__main__.py`（入口）、`control_ipc.py`（控制通道）、`lifecycle.py`（进程生命周期）、`supervisor.py`（监督）、`contract.py`（协议）。

**为什么有独立 daemon**：Tauri Host（前端壳）会随窗口关闭而退出，但 Run 不能因此中断。daemon 是用户级常驻进程，窗口关了它还在，继续监督 CLI 与 worker。重开窗口，`status` 能查到进行中的 Run。

## 第 3 块：关窗不中断 Run 的完整链路

1. 工作台提交 turn → FastAPI 写 Run（事实在库）；
2. daemon 调度 CLI 进程执行，监督其生命周期；
3. 用户关窗 → Tauri Host 退出，daemon 继续；
4. CLI 经网关调模型/工具，事件写业务库；
5. 重开窗口 → 从业务库读回状态，SSE 续看。

**先预测，再核对**：

| 情形 | 预期 |
| --- | --- |
| 关窗时 Run 在跑 | 继续，daemon 监督 |
| 重启 daemon | Run 状态从业务库恢复 |
| daemon 停了 | 新 turn 被拒（心跳不健康） |

## 第 4 块：开机自启与托盘

桌面应用提供开机自启与托盘图标（ Windows 注册表 Run 项等，实现见 daemon/windows_tasks.py 与 tauri 配置）。托盘让 daemon 在"无窗口"状态下仍可被用户看到与控制。

**诚实边界**：项目按用户决定**不做真实 OS 睡眠/唤醒验收**，Windows 安装/签名/升级的完整产品也未发布（只做源码版与未签名预览）。教程要如实标注，不把"有代码"说成"已真机验收"。

<details>
<summary>一张图（进程边界与事实归属）</summary>

```mermaid
%%{init: {"theme":"base","themeVariables":{"fontFamily":"system-ui, sans-serif","fontSize":"14px","lineColor":"#55746c","edgeLabelBackground":"#f4f8f6"},"flowchart":{"nodeSpacing":20,"rankSpacing":26,"curve":"basis"}}}%%
flowchart TB
    accTitle: 桌面宿主、daemon、CLI 与业务库的边界
    accDescr: Tauri Host 管窗口随开关，用户级 daemon 常驻监督进程，CLI 每会话独立经网关调模型不直连库，FastAPI 与业务库是 Run 与事件的唯一事实源。
    T["Tauri Host<br/>窗口 + 托盘"] -->|"控制命令"| D["daemon<br/>监督 + 调度"]
    D --> C["CLI 进程<br/>每会话独立"]
    C -->|"capability"| G["FastAPI 网关"]
    G --> DB[("业务库<br/>唯一事实")]
    D -->|"status"| DB
    T -. "关窗退出" .-> X["daemon 继续"]
    DB -. "重开读回" .-> T
```

**文字版**：窗口可关、daemon 常驻、CLI 独立、事实在库——四者的边界让"关窗不丢 Run"成为结构保证，而非偶然。

</details>

## 第 5 块：勾选 M7

```bash
python3 -c "
import sys; sys.path.insert(0, 'examples/tutorials')
from course.state import write, read
write('daemon', {
  'commands': ['hello','ping','status','restart','stop'],
  'daemon_not_answer': True,
  'cli_not_direct_db': True,
  'close_window_keeps_run': True,
  'os_wake_not_verified': True
})
c = read('checks'); c['M7']['done'] = True; write('checks', c)
print('M7 已勾选')
"
```

M0–M7 完成。你的系统功能完整、可靠、受控。第九编是最后一块：让别人能复跑你的项目，并能讲清楚。

## 能证明什么 / 不能证明什么

| 档位 | 本课能给出的东西 | 依据 |
| --- | --- | --- |
| 契约事实 | 五条 daemon 命令 | `daemon-control-v1.json` |
| 源码事实 | 进程边界、关窗不中断 | `daemon/`、`tauri.conf.json` |
| 未验证 | 真机自启/托盘、OS 唤醒、安装升级 | 未验证 |

## 本篇产物 → 被谁用

`state/daemon.json` + M7 勾选完成。第九编「作品与结课」会把整个 my-careerlens 变成别人能复跑的练习，并写出你能讲 5 分钟的讲解稿。

## 下一步

第 55 课「做一个别人能复跑的练习」（B8 交付，届时链接补上）会讲怎样把你的项目整理成别人照着说明就能跑通的练习包——包括固定输入、预期输出、失败对照。
