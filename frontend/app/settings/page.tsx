"use client";

import { PersonalCalendarSettings } from "./personal-calendar-settings";

import { SiteHeader } from "@/components/site-chrome";
import { useTheme, type ThemePreference } from "@/components/theme/theme-provider";
import {
  connectDesktopServer,
  getDesktopModel,
  saveDesktopModel,
  selectLocalDesktopServer,
  type DesktopModelSettings,
} from "@/lib/api";
import {
  desktopAvailable,
  desktopServer,
  getAutostartStatus,
  setAutostart,
  type AutostartStatus,
} from "@/lib/desktop";
import { useEffect, useState, useSyncExternalStore, type FormEvent } from "react";

// The desktop bridge only exists after hydration. useSyncExternalStore gives a
// server snapshot (false) and a client snapshot without a setState-in-effect.
const noopSubscribe = () => () => {};

function ServerConnection({ server }: { server: string | null }) {
  const [pending, setPending] = useState(false);
  const [error, setError] = useState("");

  async function connect(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const values = new FormData(event.currentTarget);
    setPending(true);
    setError("");
    try {
      await connectDesktopServer(
        String(values.get("address")).trim(), String(values.get("token")).trim(),
      );
      window.location.reload();
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : "服务器连接失败。");
      setPending(false);
    }
  }

  return <div className="input-panel">
    <div className="panel-title"><h3>工作区连接</h3><span>{server ? "服务器" : "本机"}</span></div>
    <p>{server || "资料、会话和任务保存在这台电脑上的工作区。"}</p>
    {server && <button type="button" className="secondary" disabled={pending} onClick={() => {
      selectLocalDesktopServer();
      window.location.reload();
    }}>切回本机工作区</button>}
    <details>
      <summary>连接 LifeLens 服务器</summary>
      <p>输入服务器的 HTTPS 地址和对应账号的访问令牌。连接后使用服务器上的资料和历史，本机资料继续保存在本机。</p>
      <form className="agent-form" onSubmit={connect}>
        <label>服务器地址<input name="address" type="url" defaultValue={server ?? ""} placeholder="https://career.example.com" required /></label>
        <label>访问令牌<input name="token" type="password" autoComplete="off" required /></label>
        <button type="submit" disabled={pending}>{pending ? "正在验证…" : "验证并切换"}</button>
      </form>
    </details>
    {error && <p role="alert">{error}</p>}
  </div>;
}

function LocalModel() {
  const [saved, setSaved] = useState<DesktopModelSettings | null>(null);
  const [active, setActive] = useState("");
  const [error, setError] = useState("");
  const [restart, setRestart] = useState(false);
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    const controller = new AbortController();
    void getDesktopModel(controller.signal).then((next) => {
      if (controller.signal.aborted) return;
      setSaved(next);
      setActive(next.active_model || next.active_provider);
    }, () => {
      if (!controller.signal.aborted) {
        setError("请在已安装的 Windows 客户端中配置，源码版可使用环境变量。");
      }
    });
    return () => controller.abort();
  }, []);

  async function save(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!saved) return;
    const values = new FormData(event.currentTarget);
    setError("");
    setBusy(true);
    try {
      await saveDesktopModel(saved, String(values.get("key") ?? ""));
      setRestart(true);
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : "保存失败。");
    } finally {
      setBusy(false);
      const input = event.target instanceof HTMLFormElement ? event.target.elements.namedItem("key") : null;
      if (input instanceof HTMLInputElement) input.value = "";
    }
  }

  return <div className="input-panel">
    <div className="panel-title"><h3>本机模型</h3>{active && <span>当前 {active}</span>}</div>
    {saved ? <form className="agent-form" onSubmit={save}>
      <label>模型来源
        <select value={saved.provider} onChange={(event) => {
          const provider = event.target.value as DesktopModelSettings["provider"];
          setSaved({
            provider,
            base_url: provider === "local" ? "http://127.0.0.1:11434/v1" : "",
            model: "",
          });
        }}>
          <option value="demo">Demo（离线演示）</option>
          <option value="local">Ollama 或其他本机兼容服务</option>
          <option value="openai_compatible">OpenAI 兼容 API</option>
        </select>
      </label>
      {saved.provider !== "demo" && <>
        <p>{saved.provider === "local"
          ? "先启动本机模型服务。Ollama 的模型名称可在 ollama list 中查看。"
          : "模型 API 会收到本轮输入和检索到的片段。请确认服务商后再使用个人资料。"}</p>
        <label>模型 API 地址<input name="base_url" type="url" required value={saved.base_url}
          onChange={(event) => setSaved({ ...saved, base_url: event.target.value })} /></label>
        <label>模型名称<input name="model" required value={saved.model}
          onChange={(event) => setSaved({ ...saved, model: event.target.value })} /></label>
        {saved.provider === "openai_compatible" &&
          <label>API 密钥<input name="key" type="password" required autoComplete="off" /></label>}
      </>}
      <button type="submit" disabled={busy}>保存本机模型</button>
    </form> : !error && <p role="status">正在读取模型设置…</p>}
    {restart && <p role="status">设置已保存。等后台任务结束后，从托盘退出并重新打开客户端。</p>}
    {error && <p role="alert">{error}</p>}
  </div>;
}

const appearanceOptions: { value: ThemePreference; label: string }[] = [
  { value: "dark", label: "深色 · 暖墨黑" },
  { value: "light", label: "浅色 · 暖纸白" },
  { value: "system", label: "跟随系统" },
];

export default function SettingsPage() {
  const inDesktop = useSyncExternalStore(noopSubscribe, desktopAvailable, () => false);
  const server = useSyncExternalStore(noopSubscribe, desktopServer, () => null);
  const { preference: themePreference, setTheme } = useTheme();
  const [status, setStatus] = useState<AutostartStatus | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");

  useEffect(() => {
    if (!inDesktop) return;
    let live = true;
    void getAutostartStatus().then((next) => {
      if (live) setStatus(next);
    });
    return () => {
      live = false;
    };
  }, [inDesktop]);

  async function toggle(next: boolean) {
    setBusy(true);
    setError("");
    setNotice("");
    try {
      const updated = await setAutostart(next);
      if (!updated) {
        setError("写入启动项失败；请确认应用有当前用户注册表写权限。");
        return;
      }
      setStatus(updated);
      setNotice(next ? "已开启：下次登录会自动在托盘启动。" : "已关闭：登录时不再自动启动。");
    } finally {
      setBusy(false);
    }
  }

  const enabled = status?.enabled ?? false;

  return (
    <main className="site-page workspace-page">
      <SiteHeader active="settings" />
      <section className="workspace" id="settings" aria-label="桌面设置">
        <div className="section-heading light">
          <div>
            <h2>桌面设置</h2>
          </div>
          <p>{inDesktop ? "管理外观、桌面行为、模型与时间设置。" : "管理外观；连接、模型和后台设置请在桌面客户端内修改。"}</p>
        </div>

        <div className="input-panel" id="appearance">
          <div className="panel-title">
            <h3>外观主题</h3>
            <span>网页与桌面客户端均支持</span>
          </div>
          <p>
            深色沿用暖墨黑配色，浅色采用暖纸白配色；偏好保存在当前设备的浏览器或客户端中，重新打开时自动应用。
            网页端与 Windows 客户端都可点顶栏的太阳 / 月亮图标快速切换，客户端也可从托盘菜单切换。
          </p>
          <div className="mt-3 flex flex-wrap gap-2" role="group" aria-label="外观主题">
            {appearanceOptions.map((option) => (
              <button
                key={option.value}
                type="button"
                aria-pressed={themePreference === option.value}
                className={themePreference === option.value ? "" : "secondary"}
                onClick={() => setTheme(option.value)}
              >
                {option.label}
              </button>
            ))}
          </div>
        </div>

        {inDesktop && <div className="two-column">
          <ServerConnection server={server} />
          {server
            ? <div className="input-panel"><h3>服务器模型</h3><p>模型和工具由服务器管理员配置。</p></div>
            : <LocalModel />}
        </div>}

        <div className="two-column">
          <div className="input-panel">
            <div className="panel-title">
              <h3>开机自启</h3>
              <span>{enabled ? "已开启" : "已关闭"}</span>
            </div>
            <p>
              开启后，登录 Windows 时会自动在托盘启动 LifeLens，到期的计划才能按时运行。
              关闭后，需要你手动打开应用，错过的计划才会补跑。随时可以在系统「启动」设置里关闭。
            </p>
            {inDesktop ? (
              <button
                type="button"
                role="switch"
                aria-checked={enabled}
                aria-label="开机自启"
                className={enabled ? "" : "secondary"}
                disabled={busy}
                onClick={() => void toggle(!enabled)}
              >
                {enabled ? "关闭开机自启" : "开启开机自启"}
              </button>
            ) : (
              <p className="settings-hint">仅在桌面应用中可修改；当前是浏览器访问。</p>
            )}
            {status && !status.matchesCurrentExe && enabled ? (
              <p className="settings-hint">
                记录的启动路径与当前程序位置不一致（可能是升级或移动了安装目录）。关闭再开启即可刷新。
              </p>
            ) : null}
            {status?.command ? <pre className="settings-command">{status.command}</pre> : null}
            {error ? <p className="settings-error" role="alert">{error}</p> : null}
            {notice ? <p className="settings-notice" role="status">{notice}</p> : null}
          </div>

          <div className="input-panel">
            <div className="panel-title">
              <h3>计划与补跑</h3>
              <span>下次启动补跑</span>
            </div>
            <p>
              已启用的计划可以在本机后台按时运行，不需要保持页面打开。
              如果到点时电脑处于睡眠或关机，错过的计划会在下次启动应用后按设定策略补跑。
            </p>
            <p className="settings-hint">
              自动唤醒电脑执行计划暂未启用；需要严格准点执行的计划，请保持设备唤醒或开机。
            </p>
          </div>
        </div>

        <div className="two-column">
          <div className="input-panel">
            <div className="panel-title">
              <h3>关闭窗口的行为</h3>
              <span>隐藏到托盘</span>
            </div>
            <p>
              点击窗口关闭按钮只会隐藏到托盘，后台任务不会中断。需要完全退出时，请从托盘菜单选择「退出」。
            </p>
          </div>

          <PersonalCalendarSettings />
        </div>
      </section>
    </main>
  );
}
