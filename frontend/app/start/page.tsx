import type { Metadata } from "next";
import Link from "next/link";
import { ArrowRight, ArrowUpRight, Check, ExternalLink, Terminal } from "lucide-react";

import { SiteFooter, SiteHeader } from "@/components/site-chrome";

export const metadata: Metadata = {
  title: "快速开始 · LifeLens",
  description: "在本地启动 LifeLens，从个人记录与资料整理出发，获得有依据的自我分析并转为实际行动。",
};

const endpoints = [
  { name: "Web 工作台", url: "http://localhost:3100/workspace", detail: "完整交互流程" },
  { name: "API 文档", url: "http://localhost:8100/docs", detail: "FastAPI 接口" },
  { name: "MCP 服务", url: "http://localhost:8101/mcp", detail: "Streamable HTTP" },
  { name: "Qdrant", url: "http://localhost:26333/dashboard", detail: "检索索引面板" },
];

const walkthrough = [
  { href: "/home", no: "01", title: "打开个人主页", body: "从待确认资料、本周时间和当前目标继续" },
  { href: "/profile", no: "02", title: "核对个人陈述", body: "确认事实、用途和敏感范围" },
  { href: "/planning", no: "03", title: "比较阶段路线", body: "把选中的路线变成有校验的周草稿" },
  { href: "/review", no: "04", title: "复盘并回查依据", body: "保留报告版本，追溯每条洞察的来源" },
];

const modes = [
  { no: "01 / REPRODUCIBLE", title: "Demo 默认模式", body: "确定性文本与 Hash Embedding，适合无密钥体验完整功能与回归测试。", env: "AI_PROVIDER=demo" },
  { no: "02 / HOSTED", title: "托管模型 API", body: "通过 OpenAI-compatible 接口配置 DeepSeek 或其他兼容服务；需自行提供有效密钥与模型 ID。", env: "AI_PROVIDER=deepseek" },
  { no: "03 / LOCAL", title: "本地 Qwen 路线", body: "保留本地兼容推理接口与可选 Embedding/Reranker；效果与资源需求取决于目标机器。", env: "AI_PROVIDER=local" },
];

function Kicker({ children }: { children: React.ReactNode }) {
  return (
    <span className="inline-flex items-center gap-2 font-mono text-[10.5px] font-semibold tracking-[0.18em] text-primary uppercase">
      <span className="h-px w-5 bg-primary/40" />
      {children}
    </span>
  );
}

function SectionHead({ kicker, title, note }: { kicker: string; title: React.ReactNode; note: string }) {
  return (
    <div className="mb-8 flex flex-wrap items-end justify-between gap-5">
      <div>
        <Kicker>{kicker}</Kicker>
        <h2 className="mt-3 text-[28px] leading-[1.18] font-extrabold tracking-[-0.035em] text-ink sm:text-[34px]">{title}</h2>
      </div>
      <p className="max-w-[360px] text-[13px] leading-[1.75] text-muted-foreground">{note}</p>
    </div>
  );
}

export default function StartPage() {
  return (
    <main className="site-page">
      <SiteHeader active="start" />

      <section className="relative overflow-hidden bg-[#100d09] text-[#f6efe2]">
        <div
          aria-hidden="true"
          className="pointer-events-none absolute inset-0"
          style={{
            background:
              "radial-gradient(720px 420px at 86% -10%, rgba(255,106,61,0.2), transparent 62%), radial-gradient(520px 320px at 0% 100%, rgba(201,242,122,0.08), transparent 60%)",
          }}
        />
        <div className="relative mx-auto grid max-w-[1160px] gap-10 px-6 py-16 md:grid-cols-[1.15fr_0.85fr] md:items-center md:px-10 md:py-20">
          <div>
            <Kicker>GET STARTED / LOCAL FIRST</Kicker>
            <h1 className="mt-5 text-[42px] leading-[1.06] font-extrabold tracking-[-0.045em] sm:text-[52px]">
              选一种方式，
              <br />
              <span className="bg-gradient-to-r from-[#ff835f] via-[#f2ecdf] to-[#c9f27a] bg-clip-text text-transparent">
                开始认识自己。
              </span>
            </h1>
            <p className="mt-5 max-w-[560px] text-[14px] leading-[1.8] text-[#f6efe2]/70">
              Windows 可以直接下载安装包，也可以从源码或 Docker 自托管。所有记录、档案与计划都保存在你自己的设备里，可随时导出或删除。
            </p>
            <div className="mt-7 flex flex-wrap items-center gap-4">
              <a
                className="inline-flex h-11 items-center gap-2 rounded-xl bg-[#ff6a3d] px-5 text-[13.5px] font-bold text-[#1a0d08] transition-transform hover:-translate-y-0.5"
                href="https://github.com/wenmo-yu/LifeLens/releases/tag/desktop-v0.1.0-rc.2"
              >
                下载 Windows 安装包 <ExternalLink className="size-3.5" />
              </a>
              <a
                className="inline-flex h-11 items-center gap-2 rounded-xl border border-white/15 bg-white/[0.06] px-5 text-[13.5px] font-semibold text-[#f6efe2] transition-colors hover:bg-white/[0.11]"
                href="#run"
              >
                源码 / Docker 启动 <Terminal className="size-4" />
              </a>
              <Link className="text-[13px] font-semibold text-[#ffc39e] underline-offset-4 hover:underline" href="/demo">
                先看案例 →
              </Link>
            </div>
          </div>
          <aside className="rounded-3xl border border-white/10 bg-white/[0.045] p-7 backdrop-blur-sm">
            <span className="font-mono text-[10.5px] font-semibold tracking-[0.18em] text-[#ffb28a] uppercase">
              TWO WAYS IN
            </span>
            <strong className="mt-4 block text-[30px] leading-tight font-extrabold tracking-[-0.04em]">
              Windows 安装包
              <span className="mt-2 block text-[22px] text-[#f6efe2]/75">或源码自托管</span>
            </strong>
            <ul className="mt-5 grid gap-2.5 text-[12.5px] leading-relaxed text-[#f6efe2]/65">
              <li>· 桌面版随包提供运行环境，安装后即可记录与复盘</li>
              <li>· 未配置模型时，记录、核对、计划与复盘依然可用</li>
              <li>· 数据默认保存在本机，可随时导出或删除</li>
            </ul>
            <small className="mt-5 block border-t border-white/10 pt-4 text-[11.5px] text-[#f6efe2]/45">
              预览版安装包未签名 · MIT 开源
            </small>
          </aside>
        </div>
      </section>

      <div className="mx-auto max-w-[1160px] px-6 py-14 md:px-10 md:py-16">
        <section id="run">
          <SectionHead
            kicker="STEP 01 / BOOT"
            title={<>两条命令，<br />启动与验收。</>}
            note="需要 Docker Desktop 或可用的 Docker Engine + Compose。"
          />
          <div className="overflow-hidden rounded-2xl border border-border bg-card shadow-[var(--shadow-sm)]">
            <div className="flex items-center justify-between border-b border-border bg-secondary px-5 py-3">
              <span className="font-mono text-[10.5px] font-semibold tracking-[0.14em] text-faint uppercase">
                POWERSHELL · REPOSITORY ROOT
              </span>
              <span className="font-mono text-[10.5px] text-faint">01 / 02</span>
            </div>
            <pre className="overflow-x-auto bg-[#14110c] px-6 py-6 font-mono text-[13px] leading-[1.9] text-[#f0e6d6]">
              <code>{`docker compose up -d --build\n.\\scripts\\docker-smoke.ps1`}</code>
            </pre>
            <p className="px-5 py-4 text-[12.5px] leading-[1.75] text-muted-foreground">
              Smoke Test 会用一次性体验账号验证 Evidence → 画像 → JD → 报告 → 对话、Qdrant 检索与 MCP 鉴权；默认在结束时清理该测试账号。
            </p>
          </div>
        </section>

        <section className="mt-16">
          <SectionHead
            kicker="STEP 02 / EXPLORE"
            title={<>服务已启动，<br />从这里进入。</>}
            note="地址均为本机默认端口；无需公网 IP。"
          />
          <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-4">
            {endpoints.map((endpoint) => (
              <a
                key={endpoint.name}
                href={endpoint.url}
                target="_blank"
                rel="noreferrer"
                className="group flex min-h-[150px] flex-col rounded-2xl border border-border bg-card p-5 transition-all hover:-translate-y-0.5 hover:border-primary/35 hover:shadow-[var(--shadow-md)]"
              >
                <span className="font-mono text-[10.5px] font-semibold tracking-[0.12em] text-primary uppercase">
                  {endpoint.detail}
                </span>
                <h3 className="mt-2 text-[18px] font-bold tracking-[-0.02em]">{endpoint.name}</h3>
                <p className="mt-1 font-mono text-[11px] break-all text-muted-foreground">{endpoint.url}</p>
                <ExternalLink className="mt-auto size-4 self-end text-faint transition-colors group-hover:text-primary" />
              </a>
            ))}
          </div>
        </section>

        <section className="mt-16">
          <SectionHead
            kicker="STEP 03 / WORKFLOW"
            title={<>跑通一条<br />个人成长链。</>}
            note="每一步都从本人资料出发，分析范围与外发内容由你确认。"
          />
          <div className="grid gap-3 md:grid-cols-2 xl:grid-cols-4">
            {walkthrough.map((item) => (
              <Link
                key={item.no}
                href={item.href}
                className="group flex items-start gap-4 rounded-2xl border border-border bg-card p-5 transition-all hover:-translate-y-0.5 hover:border-primary/35 hover:shadow-[var(--shadow-sm)]"
              >
                <b className="grid size-9 flex-none place-items-center rounded-xl bg-brand-soft font-mono text-[11px] font-bold text-brand-hover">
                  {item.no}
                </b>
                <span className="min-w-0 flex-1">
                  <strong className="block text-[14px] font-bold">{item.title}</strong>
                  <span className="mt-1 block text-[12px] leading-[1.65] text-muted-foreground">{item.body}</span>
                </span>
                <ArrowRight className="mt-1 size-4 text-faint transition-transform group-hover:translate-x-0.5 group-hover:text-primary" />
              </Link>
            ))}
          </div>
        </section>

        <section className="mt-16">
          <SectionHead
            kicker="CONFIGURATION / OPTIONAL"
            title={<>默认可运行，<br />模型可替换。</>}
            note="检索模型与生成模型分别配置，不必绑定同一提供方。"
          />
          <div className="grid gap-4 md:grid-cols-3">
            {modes.map((mode) => (
              <article key={mode.no} className="flex flex-col rounded-2xl border border-border bg-card p-6">
                <span className="font-mono text-[10.5px] font-semibold tracking-[0.14em] text-primary uppercase">{mode.no}</span>
                <h3 className="mt-3 text-[17px] font-bold tracking-[-0.02em]">{mode.title}</h3>
                <p className="mt-2 text-[12.5px] leading-[1.75] text-muted-foreground">{mode.body}</p>
                <code className="mt-5 inline-flex w-max items-center gap-1.5 rounded-lg border border-border bg-secondary px-2.5 py-1 font-mono text-[11px] font-semibold text-ink-2">
                  <Check className="size-3 text-primary" /> {mode.env}
                </code>
              </article>
            ))}
          </div>
          <p className="mt-5 text-[12px] leading-[1.75] text-muted-foreground">
            更完整的环境变量、模型接入与生产鉴权说明见{" "}
            <a
              className="font-semibold text-primary underline-offset-4 hover:underline"
              href="https://wenmo-yu.github.io/LifeLens/#/docs/release/INSTALL.md"
              target="_blank"
              rel="noreferrer"
            >
              安装与启动参考 ↗
            </a>
            。
          </p>
        </section>

        <section className="mt-16 overflow-hidden rounded-3xl bg-[#120f0a] p-8 text-[#f6efe2] md:p-12">
          <div className="flex flex-wrap items-center justify-between gap-8">
            <div>
              <Kicker>READY WHEN YOU ARE</Kicker>
              <h2 className="mt-3 text-[28px] leading-[1.18] font-extrabold tracking-[-0.035em] sm:text-[34px]">
                系统已经就位。
                <br />
                从第一条记录开始。
              </h2>
              <p className="mt-3 max-w-[540px] text-[13px] leading-[1.75] text-[#f6efe2]/65">
                请只导入自己有权使用的资料。职业发展入口仍然保留，但不是个人主页的默认路径。
              </p>
            </div>
            <Link
              href="/home"
              className="inline-flex h-12 items-center gap-2 rounded-xl bg-[#efe6d3] px-6 text-[14px] font-bold text-[#1a1611] transition-transform hover:-translate-y-0.5"
            >
              进入个人主页 <ArrowUpRight className="size-4" />
            </Link>
          </div>
        </section>
      </div>
      <SiteFooter />
    </main>
  );
}
