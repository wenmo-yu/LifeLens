# CareerLens Windows 桌面

桌面版用 Tauri 2 和 WebView2 运行与 Web 同一套工作台。可在本机 SQLite 中使用，也可在桌面设置中连接已有的 CareerLens 服务。

## 安装预览

使用 Windows 10/11 x64 和 WebView2。从 GitHub Releases 选择 `desktop-v*` 预览，下载 `*-setup.exe` 与 `SHA256SUMS.txt`。安装包随附 Python、后台服务、迁移和界面。发行记录附有依赖清单。 [GitHub Releases](https://github.com/wenmo-yu/careerlens/releases)

在下载目录打开 PowerShell，核对下列命令输出与 `SHA256SUMS.txt`。预览使用未签名的 NSIS 安装程序。

```powershell
Get-ChildItem -Filter '*-setup.exe' | Get-FileHash -Algorithm SHA256
```

1. 安装后从开始菜单打开 CareerLens，进入工作台，使用预填的合成经历试跑导入、岗位分析和报告导出。
2. 打开「职业 Agent」，新建会话并发送第一条消息。通过任务进度查看工具和专家任务。需要写入时，核对审批卡中的目标、版本和内容。
3. 从「设置」选择本机模型。Demo 可离线试用。若已运行 Ollama，用 `http://127.0.0.1:11434/v1` 和 `ollama list` 显示的模型名。兼容 API 使用 HTTPS 地址、模型名和 API 密钥。保存后从托盘退出并重新打开客户端。
4. 有自建服务器时，用「验证并切换」提交 HTTPS 地址和账号令牌。服务器必须启用 API 鉴权，并在 `CORS_ORIGINS` 加入 `http://tauri.localhost`。切回本机可继续查看本机数据。

## 从源码启动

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
- 桌面服务只监听 `127.0.0.1:8123`。安装版从 Tauri 内嵌资源打开工作台，由宿主在 daemon 就绪后提供本机凭证。源码版仍从回环地址加载静态页面。模型、鉴权和运行时设置见[配置参考](../docs/api-and-configuration.md)。
- 关闭窗口会缩进托盘，从托盘退出会停止宿主启动的 daemon。`/settings` 可以打开当前用户的开机自启。登录启动仍使用首次构建写入的路径，移动代码目录后请重新运行脚本并核对自启路径。
- 源码 Demo 适合合成资料。当前源码的安装版默认启用本机身份和访问令牌，关闭公开注册。模型密钥和桌面身份均用当前 Windows 用户的 DPAPI 保护。老版本的明文身份在首次启动时迁移，保留原账号与令牌。
- 当前源码的安装版用 AppContainer 运行 Agent CLI，通过宿主管道获取模型和工具结果。若容器无法配置，Agent 提交返回 503。导入、岗位分析和报告使用独立的 API 与 Worker。
- 桌面检测到旧 SQLite 迁移版本时，先生成 `backups/` 快照并校验。迁移抛出错误时恢复快照并终止本次启动。卸载保留本机数据目录。 [备份命令](../docs/api-and-configuration.md#启动持久-agent)

## 构建产物

Desktop Host 工作流在 Windows 暂存运行时、编译并安装 NSIS，验收通过后保存安装程序和 SHA256。与包版本匹配的 `desktop-v*` 预览标签触发独立发行。桌面预览随附 TXT、DOCX 与文本 PDF 所需解析依赖。扫描件 OCR 和音视频转写依赖另行配置。 [Desktop Host 工作流](https://github.com/wenmo-yu/careerlens/actions/workflows/desktop-release.yml)

宿主也支持已有的独立打包 daemon。设置 `CAREERLENS_DAEMON_EXE` 和 `CAREERLENS_API_EXE` 后优先使用这组路径。`CAREERLENS_DAEMON_PIPE` 可以改本机命名管道，`CAREERLENS_DESKTOP_NO_DAEMON=1` 可用于单独调试窗口。

控制协议记录了 `hello`、`status`、`restart` 和 `stop` 的参数和错误码。进程职责、外接 MCP 和任务恢复见[桌面与持久 Agent](../docs/desktop-and-agent.md)。
