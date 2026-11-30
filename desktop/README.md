# CareerLens Windows 桌面源码版

桌面版用 Tauri 2 和 WebView2 运行同一套 Next.js 界面。启动后可以使用职业工作台、持久 Agent 和桌面设置，本机数据库与 Web Docker 单独配置。

## 第一次启动

需要 Windows 10/11 x64、WebView2、Python 3.12、Node.js 22、pnpm 10、Rust stable（MSVC）和 Visual Studio 的 C++ Build Tools 与 Windows SDK。依赖装完后重新开一个 PowerShell，在仓库根目录执行以下命令。

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -e .\backend
pnpm --dir frontend install --frozen-lockfile
.\desktop\scripts\start.ps1
```

脚本生成静态前端、构建宿主并写入本机运行配置。宿主通过 daemon 自动迁移 SQLite，随后监督 API、Worker 和 scheduler。看到窗口后打开工作台，用预填的虚构材料导入和查看结果。打开 `/agent`，等调度器显示 `ok`，再建会话发一条消息。

```powershell
Invoke-RestMethod http://127.0.0.1:8123/health/ready
Invoke-RestMethod 'http://127.0.0.1:8123/api/v1/runtime/status?user_id=demo-user'
```

第一条应返回 `status: ok`。第二条返回 Worker 和 scheduler 的心跳。两者启动后都应报告 `healthy: true`。

## 再次启动和本机数据

- 改动 UI 或 Rust 后重新执行启动脚本。已有适配当前源码的二进制时可运行 `.\desktop\scripts\start.ps1 -SkipBuild`。脚本可用 `-Python` 指定已有环境。
- 默认数据目录是 `%LOCALAPPDATA%\CareerLens\Desktop`，保存 `careerlens.sqlite3` 和 `logs/`。用 `-DataDir` 可以为演示选一个独立目录。
- 桌面服务只监听 `127.0.0.1:8123`，从该地址提供静态页面和 API。宿主等自己的 daemon 报告服务就绪后打开页面。Windows 通知和开机自启只授权给桌面工作台和设置页。模型、鉴权和运行时设置见[配置参考](../docs/api-and-configuration.md)。
- 关闭窗口会缩进托盘，从托盘退出会停止宿主启动的 daemon。`/settings` 可以打开当前用户的开机自启。登录启动仍使用首次构建写入的路径，移动代码目录后请重新运行脚本并核对自启路径。
- 使用默认 Demo 试用时只导入虚构资料。需要处理私人材料或在共享机器使用时，先按[鉴权说明](../docs/api-and-configuration.md#鉴权与隐私控制)配置访问口令。

## 构建产物

GitHub 的 [Desktop Host 工作流](https://github.com/wenmo-yu/careerlens/actions/workflows/desktop-release.yml)构建 Windows 宿主并保存未签名 NSIS 产物及 SHA256。完整桌面体验按上面的源码流程运行。

宿主也支持已有的独立打包 daemon。设置 `CAREERLENS_DAEMON_EXE` 和 `CAREERLENS_API_EXE` 后优先使用这组路径。`CAREERLENS_DAEMON_PIPE` 可以改本机命名管道，`CAREERLENS_DESKTOP_NO_DAEMON=1` 可用于单独调试窗口。

控制协议记录了 `hello`、`status`、`restart` 和 `stop` 的参数和错误码。进程职责、外接 MCP 和任务恢复见[桌面与持久 Agent](../docs/desktop-and-agent.md)。
