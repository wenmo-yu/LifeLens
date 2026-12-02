# LifeLens Windows 桌面

LifeLens 使用 Tauri 2 和 WebView2。源码预览的本地后台负责 SQLite 迁移并监督 API、Worker 和 Scheduler。

## 源码启动

需要 Windows x64、WebView2、Python 3.12、uv、Node.js、pnpm、Rust MSVC 和 Windows SDK。在源码根目录执行。

~~~powershell
Set-Location backend
uv sync --locked --extra dev
Set-Location ..
pnpm --dir frontend install --frozen-lockfile
.\desktop\scripts\start.ps1 -Python .\backend\.venv\Scripts\python.exe
~~~

源码版默认使用独立本机身份。验证时用 -DataDir 指向隔离目录。已完成同一源码的桌面构建后，可用 -SkipBuild。用 -Demo 启动独立的合成资料演示，数据位于本机的 LifeLens\Demo。

~~~powershell
Invoke-RestMethod http://127.0.0.1:8223/health/ready
~~~

桌面 API 只监听 127.0.0.1:8223。默认资料目录为 %LOCALAPPDATA%\LifeLens\Desktop，数据库为 lifelens.sqlite3。应用关闭窗口后缩进托盘，从托盘退出会停止自身启动的后台服务。正式本地运行使用独立、受保护的桌面身份和模型设置。

个人工作区入口为「个人记录」和「每周计划」。记录和计划在本机保存，离线可用。删除记录后应用会撤回历史正文和周计划的来源引用。用户另存的导出及应用外备份由用户管理。

## 构建与隔离

应用 ID 为 com.lifelens.desktop，默认命名管道为 \\.\pipe\lifelens-daemon，当前用户的开机启动项名为 LifeLens。可用 LIFELENS_DAEMON_PIPE 指定受控测试管道。应用自身的任意路径覆盖仅用于明确的本地测试环境。模型、凭证和个人资料按实际用途授权。

安装工作流负责暂存运行时、构建 NSIS、校验资产及实际安装。当前的源码基线及本地验证与安装包发行分别记录。[继承与隔离决策](../docs/adr/0034-lifelens-foundation.md)

暂存运行时使用 uv.lock 中的桌面依赖和哈希。安装包使用 pypdf，源码可以继续使用 PyMuPDF。
