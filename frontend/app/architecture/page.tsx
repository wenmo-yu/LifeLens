import type { Metadata } from "next";
import Link from "next/link";
import { ArrowDownRight, ArrowUpRight, Database, GitBranch, Layers, ShieldCheck } from "lucide-react";

import { SiteFooter, SiteHeader } from "@/components/site-chrome";

export const metadata: Metadata = {
  title: "系统设计 · LifeLens",
  description: "了解继承的证据生命周期、LangGraph 条件路由、混合检索与权限边界。",
};

const layers = [
  { index: "01", title: "交互层", label: "NEXT.JS", detail: "导入、画像、岗位分析、报告、对话与评测工作台。", icon: Layers, tone: "light" },
  { index: "02", title: "服务层", label: "FASTAPI + MCP", detail: "HTTP 与 MCP 共用业务服务、校验逻辑与数据权限。", icon: GitBranch, tone: "primary" },
  { index: "03", title: "决策层", label: "DOMAIN + LANGGRAPH", detail: "画像构建、JD 对照、版本化报告与意图分流对话。", icon: GitBranch, tone: "light" },
  { index: "04", title: "数据层", label: "POSTGRESQL + QDRANT", detail: "PostgreSQL 是真相源；Qdrant 是可重建的用户隔离检索索引。", icon: Database, tone: "dark" },
];

const boundaries = [
  { no: "01 / OWNERSHIP", title: "按用户隔离", body: "检索按 `user_id` 过滤，HTTP/MCP 令牌限制资源归属与 Scope。" },
  { no: "02 / CORRECTION", title: "人工确认变更", body: "长期画像修正先生成草案，再由用户批准写入。" },
  { no: "03 / PORTABILITY", title: "导出与删除", body: "提供账号数据导出、单条 Evidence 删除、账号清理和审计记录。" },
  { no: "04 / TRACEABILITY", title: "来源可回查", body: "默认检索与本地模型便于离线复现；每条结论都能回到原始资料。" },
];

const nodes = [
  { no: "01", tag: "UNDERSTAND_INTENT", title: "理解问题意图", body: "识别证据解释、技能缺口、职业方向与画像修正。" },
  { no: "02", tag: "RETRIEVE_EVIDENCE", title: "限定用户检索", body: "普通问答检索 Evidence；岗位缺口读取已保存的分析。" },
  { no: "03", tag: "ROUTED ANSWER", title: "按依据组织回答", body: "证据问答、岗位缺口和人工确认提示分别处理。" },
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

export default function ArchitecturePage() {
  return (
    <main className="site-page">
      <SiteHeader active="architecture" />

      <section data-theme-scope="dark" className="relative overflow-hidden bg-[#100d09] text-[#f6efe2]">
        <div
          aria-hidden="true"
          className="pointer-events-none absolute inset-0"
          style={{
            background:
              "radial-gradient(720px 400px at 88% -10%, rgba(31,92,78,0.4), transparent 62%), radial-gradient(560px 340px at 0% 100%, rgba(201,242,122,0.08), transparent 62%)",
          }}
        />
        <div className="relative mx-auto grid max-w-[1160px] gap-10 px-6 py-16 md:grid-cols-[1.15fr_0.85fr] md:items-center md:px-10 md:py-20">
          <div>
            <Kicker>SYSTEM DESIGN / BUILT TO BE INSPECTED</Kicker>
            <h1 className="mt-5 text-[42px] leading-[1.06] font-extrabold tracking-[-0.045em] sm:text-[52px]">
              一个清晰的系统，
              <br />
              <span className="bg-gradient-to-r from-[#c9f27a] via-[#f2ecdf] to-[#ff835f] bg-clip-text text-transparent">
                胜过一个黑箱。
              </span>
            </h1>
            <p className="mt-5 max-w-[560px] text-[14px] leading-[1.8] text-[#f6efe2]/70">
              当前工作台以可核对的证据链为核心。页面、服务、检索与模型可以各司其职，结论始终能回到原始资料。
            </p>
            <div className="mt-7 flex flex-wrap items-center gap-4">
              <a
                className="inline-flex h-11 items-center gap-2 rounded-xl bg-[#efe6d3] px-5 text-[13.5px] font-bold text-[#1a1611] transition-transform hover:-translate-y-0.5"
                href="https://wenmo-yu.github.io/LifeLens/#/docs/README.md"
                target="_blank"
                rel="noreferrer"
              >
                阅读技术文档 <ArrowUpRight className="size-4" />
              </a>
              <Link className="text-[13px] font-semibold text-[#ffc39e] underline-offset-4 hover:underline" href="/demo">
                从案例理解系统 →
              </Link>
            </div>
          </div>
          <aside className="rounded-3xl border border-white/10 bg-white/[0.045] p-7 backdrop-blur-sm">
            <span className="font-mono text-[10.5px] font-semibold tracking-[0.18em] text-[#a7e9d4] uppercase">
              DESIGN PRINCIPLE
            </span>
            <strong className="mt-4 block text-[30px] leading-[1.12] font-extrabold tracking-[-0.04em]">
              Evidence
              <br />
              before
              <br />
              Inference.
            </strong>
            <small className="mt-5 block border-t border-white/10 pt-4 font-mono text-[11px] text-[#f6efe2]/45">
              个人数据 → 证据 → 决策
            </small>
          </aside>
        </div>
      </section>

      <div className="mx-auto max-w-[1160px] px-6 py-14 md:px-10 md:py-16">
        <section>
          <SectionHead
            kicker="THE STACK / 01"
            title={<>四层结构，<br />职责分明。</>}
            note="从浏览器到数据库，每一层都有明确边界。"
          />
          <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-4">
            {layers.map((layer) => (
              <article
                key={layer.index}
                data-theme-scope={layer.tone === "dark" || layer.tone === "primary" ? "dark" : undefined}
                className={
                  layer.tone === "dark"
                    ? "relative flex min-h-[210px] flex-col rounded-2xl border border-[#2a2219] bg-[#17130e] p-5 text-[#f6efe2] shadow-[var(--shadow-md)]"
                    : layer.tone === "primary"
                      ? "relative flex min-h-[210px] flex-col rounded-2xl border border-brand-line bg-gradient-to-br from-[#452214] to-[#161310] p-5 text-[#f6efe2]"
                      : "relative flex min-h-[210px] flex-col rounded-2xl border border-border bg-card p-5"
                }
              >
                <span className="flex items-center justify-between font-mono text-[10.5px] font-semibold tracking-[0.14em] text-faint uppercase">
                  {layer.index} / {layer.label}
                  <layer.icon className="size-4 opacity-60" />
                </span>
                <h3 className="mt-5 text-[20px] font-bold tracking-[-0.025em]">{layer.title}</h3>
                <p className="mt-2 text-[12.5px] leading-[1.75] opacity-75">{layer.detail}</p>
                <ArrowDownRight className="mt-auto size-4 self-end opacity-40" />
              </article>
            ))}
          </div>
        </section>

        <section className="mt-16">
          <SectionHead
            kicker="EVIDENCE LIFECYCLE / 02"
            title={<>同一条证据链，<br />支撑不同输出。</>}
            note="岗位分析和对话共享 Evidence，但走的是不同处理路径。"
          />
          <div className="grid gap-4 lg:grid-cols-[0.8fr_1.2fr]">
            <div className="flex flex-col justify-between rounded-2xl border border-border bg-card p-6">
              <div>
                <span className="font-mono text-[10.5px] font-semibold tracking-[0.16em] text-primary uppercase">
                  USER-AUTHORIZED INPUT
                </span>
                <strong className="mt-3 block text-[18px] font-bold tracking-[-0.02em]">简历 · 自述 · 授权导出</strong>
                <p className="mt-2 text-[12.5px] leading-[1.75] text-muted-foreground">
                  解析与分块后写入 Evidence，保留用户、来源和时间等信息。
                </p>
              </div>
              <div className="mt-6 rounded-xl border border-brand-line bg-brand-soft/70 px-4 py-3">
                <span className="font-mono text-[10.5px] font-semibold tracking-[0.14em] text-brand-hover uppercase">
                  TRACEABLE OUTPUT
                </span>
                <strong className="mt-1 block text-[13px] text-brand-ink">版本化职业报告 + 可追问的回答</strong>
              </div>
            </div>
            <div className="grid gap-4 sm:grid-cols-2">
              <article className="rounded-2xl border border-border bg-card p-6">
                <span className="font-mono text-[10.5px] font-semibold tracking-[0.16em] text-primary uppercase">
                  PATH A / DECISION
                </span>
                <h3 className="mt-3 text-[18px] font-bold tracking-[-0.02em]">Evidence → Profile → JD</h3>
                <p className="mt-2 text-[12.5px] leading-[1.75] text-muted-foreground">
                  画像条目携带 Evidence ID。岗位服务提取要求后与画像逐项对照，输出匹配与缺口。
                </p>
                <b className="mt-5 block border-t border-border pt-3 font-mono text-[11px] font-semibold text-primary">
                  规则对照 · 非逐项向量检索
                </b>
              </article>
              <article className="rounded-2xl border border-border bg-card p-6">
                <span className="font-mono text-[10.5px] font-semibold tracking-[0.16em] text-primary uppercase">
                  PATH B / COPILOT
                </span>
                <h3 className="mt-3 text-[18px] font-bold tracking-[-0.02em]">Question → Retrieval → Answer</h3>
                <p className="mt-2 text-[12.5px] leading-[1.75] text-muted-foreground">
                  对话按用户范围检索原始 Evidence，再约束回答只能引用检索结果中的 ID。
                </p>
                <b className="mt-5 block border-t border-border pt-3 font-mono text-[11px] font-semibold text-primary">
                  Dense + Sparse · RRF · Rerank
                </b>
              </article>
            </div>
          </div>
        </section>

        <section className="mt-16">
          <SectionHead
            kicker="CAREER COPILOT / 03"
            title={<>Agent 工作流，<br />有边界也有回退。</>}
            note="意图识别后走有限条件分支，不是多个自主 Agent。"
          />
          <div className="grid items-stretch gap-4 lg:grid-cols-[1fr_auto_1fr_auto_1fr]">
            {nodes.map((node, index) => (
              <div key={node.no} className="contents">
                <article className="rounded-2xl border border-border bg-card p-6">
                  <div className="flex items-center justify-between">
                    <b className="font-mono text-[11px] font-bold text-primary">{node.no}</b>
                    <span className="font-mono text-[9.5px] font-semibold tracking-[0.1em] text-faint">{node.tag}</span>
                  </div>
                  <h3 className="mt-3 text-[17px] font-bold tracking-[-0.02em]">{node.title}</h3>
                  <p className="mt-2 text-[12.5px] leading-[1.75] text-muted-foreground">{node.body}</p>
                </article>
                {index < nodes.length - 1 ? (
                  <div className="hidden items-center text-faint lg:flex" aria-hidden="true">
                    →
                  </div>
                ) : null}
              </div>
            ))}
          </div>
          <p className="mt-4 rounded-xl border border-dashed border-line-strong bg-secondary px-4 py-3 text-[12px] leading-[1.7] text-muted-foreground">
            画像偏好修正只提示进入“草案 → 确认”流程；对话不会直接写入长期画像。
          </p>
        </section>

        <section className="mt-16">
          <SectionHead
            kicker="TRUST BOUNDARIES / 04"
            title={<>数据可控，<br />输出可核验。</>}
            note="本地演示与对公网部署是不同的安全场景。"
          />
          <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-4">
            {boundaries.map((item) => (
              <article key={item.no} className="rounded-2xl border border-border bg-card p-5">
                <span className="flex items-center gap-2 font-mono text-[10.5px] font-semibold tracking-[0.14em] text-primary uppercase">
                  <ShieldCheck className="size-3.5" /> {item.no}
                </span>
                <h3 className="mt-3 text-[17px] font-bold tracking-[-0.02em]">{item.title}</h3>
                <p className="mt-2 text-[12.5px] leading-[1.75] text-muted-foreground">{item.body}</p>
              </article>
            ))}
          </div>
        </section>

        <section data-theme-scope="dark" className="mt-16 overflow-hidden rounded-3xl bg-[#120f0a] p-8 text-[#f6efe2] md:p-12">
          <div className="flex flex-wrap items-center justify-between gap-8">
            <div>
              <Kicker>FROM ARCHITECTURE TO ACTION</Kicker>
              <h2 className="mt-3 text-[28px] leading-[1.18] font-extrabold tracking-[-0.035em] sm:text-[34px]">
                看完设计，<br />亲自跑一遍。
              </h2>
              <p className="mt-3 max-w-[540px] text-[13px] leading-[1.75] text-[#f6efe2]/65">
                所有关键流程都可以在本地工作台体验，接口与代码路径在 GitHub 文档中可查。
              </p>
            </div>
            <Link
              href="/workspace"
              className="inline-flex h-12 items-center gap-2 rounded-xl bg-[#efe6d3] px-6 text-[14px] font-bold text-[#1a1611] transition-transform hover:-translate-y-0.5"
            >
              打开工作台 <ArrowUpRight className="size-4" />
            </Link>
          </div>
        </section>
      </div>
      <SiteFooter />
    </main>
  );
}
