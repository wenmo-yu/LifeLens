import type { Metadata } from "next";
import Link from "next/link";
import { ArrowUpRight, BookOpen, Compass, Sparkles } from "lucide-react";

import { SiteFooter, SiteHeader } from "@/components/site-chrome";
import { demoStory } from "@/lib/demo-story";

export const metadata: Metadata = {
  title: "虚构案例体验 · LifeLens",
  description: "用一组明确标注为虚构的个人资料与经历，了解从自我分析到本周行动，再到职业发展的完整路径。",
};

const steps = [
  {
    step: "01",
    icon: BookOpen,
    title: "同一批资料",
    body: "个人记录写明可用时间；目标写明“完成可运行的最小项目”。事实来自本人记录与目标，不由模型改写。",
    note: "事实来自本人记录与目标",
  },
  {
    step: "02",
    icon: Sparkles,
    title: "AI 个人说明书",
    body: "已确认事实列出来源 ID；洞察区分观察、假设与建议，并给出不确定项。无来源的推断不会标成有依据。",
    note: "每条洞察都能回查依据",
  },
  {
    step: "03",
    icon: Compass,
    title: "阶段路线 → 本周",
    body: "采纳“项目驱动学习”，生成 8 周路线与本周已校验草稿，未选方案保留为备选。路线、草稿 ID 与分析周会一起保存。",
    note: "路线与草稿一起保存",
  },
];

const outputs = [
  {
    label: "LEARNING PATH",
    title: "能力缺口 → 学习动作",
    items: [
      ["01", "MCP 项目实践", "做一个可演示工具，并保存项目证据。"],
      ["02", "Kubernetes 基础", "完成部署练习与复盘记录。"],
    ],
  },
  {
    label: "VERSIONED REPORT",
    title: "职业报告 v1",
    body: "汇总画像、证据目录、岗位分析、能力缺口与行动建议。每次生成保留新版本，引用的 Evidence 变化后可标记历史版本为陈旧。",
    href: "/workspace#report",
    cta: "在工作台生成报告",
  },
  {
    label: "CAREER COPILOT",
    title: "继续追问依据",
    body: "“为什么是这个方向？”“这项能力的证据在哪里？”对话会检索当前用户的 Evidence，展示引用和检索诊断。",
    href: "/workspace#copilot",
    cta: "打开 Career Copilot",
  },
];

function Kicker({ children }: { children: React.ReactNode }) {
  return (
    <span className="inline-flex items-center gap-2 font-mono text-[10.5px] font-semibold tracking-[0.18em] text-primary uppercase">
      <span className="h-px w-5 bg-primary/40" />
      {children}
    </span>
  );
}

function SectionHead({
  kicker,
  title,
  note,
}: {
  kicker: string;
  title: React.ReactNode;
  note: string;
}) {
  return (
    <div className="mb-8 flex flex-wrap items-end justify-between gap-5">
      <div>
        <Kicker>{kicker}</Kicker>
        <h2 className="mt-3 text-[28px] leading-[1.18] font-extrabold tracking-[-0.035em] text-ink sm:text-[34px]">
          {title}
        </h2>
      </div>
      <p className="max-w-[360px] text-[13px] leading-[1.75] text-muted-foreground">{note}</p>
    </div>
  );
}

export default function DemoPage() {
  return (
    <main className="site-page">
      <SiteHeader active="demo" />

      {/* hero */}
      <section className="relative overflow-hidden bg-[#100d09] text-[#f6efe2]">
        <div
          aria-hidden="true"
          className="pointer-events-none absolute inset-0"
          style={{
            background:
              "radial-gradient(760px 420px at 84% -12%, rgba(255,106,61,0.22), transparent 62%), radial-gradient(540px 320px at 0% 100%, rgba(201,242,122,0.08), transparent 60%)",
          }}
        />
        <div className="relative mx-auto grid max-w-[1160px] gap-10 px-6 py-16 md:grid-cols-[1.15fr_0.85fr] md:items-center md:px-10 md:py-20">
          <div>
            <Kicker>CASE STUDY / FICTIONAL DATA</Kicker>
            <h1 className="mt-5 text-[42px] leading-[1.06] font-extrabold tracking-[-0.045em] sm:text-[52px]">
              先看一个人
              <br />
              <span className="bg-gradient-to-r from-[#ff835f] via-[#f2ecdf] to-[#c9f27a] bg-clip-text text-transparent">
                如何成长。
              </span>
            </h1>
            <p className="mt-5 max-w-[560px] text-[14px] leading-[1.8] text-[#f6efe2]/70">
              从个人记录与已确认陈述出发，选出本次分析范围；事实由本地程序整理，洞察逐条回查依据，最后把采纳路线落到本周草稿。
            </p>
            <div className="mt-7 flex flex-wrap items-center gap-4">
              <Link
                href="/home"
                className="inline-flex h-11 items-center gap-2 rounded-xl bg-[#efe6d3] px-5 text-[13.5px] font-bold text-[#1a1611] transition-transform hover:-translate-y-0.5"
              >
                自己动手体验 <ArrowUpRight className="size-4" />
              </Link>
              <a href="#personal-case" className="text-[13px] font-semibold text-[#ffc39e] underline-offset-4 hover:underline">
                先看个人案例 ↓
              </a>
            </div>
          </div>
          <aside className="rounded-3xl border border-white/10 bg-white/[0.045] p-7 backdrop-blur-sm">
            <span className="font-mono text-[10.5px] font-semibold tracking-[0.18em] text-[#ffb28a] uppercase">
              CASE FILE 001
            </span>
            <strong className="mt-3 block text-[26px] font-extrabold tracking-[-0.03em]">{demoStory.person}</strong>
            <p className="mt-3 text-[13px] leading-[1.8] text-[#f6efe2]/68">{demoStory.summary}</p>
            <small className="mt-5 block border-t border-white/10 pt-4 font-mono text-[11px] text-[#f6efe2]/45">
              {demoStory.badge}
            </small>
          </aside>
        </div>
      </section>

      <div className="mx-auto max-w-[1160px] px-6 py-14 md:px-10 md:py-16">
        {/* three steps */}
        <section id="personal-case">
          <SectionHead
            kicker="PERSONAL GROWTH / SYNTHETIC"
            title={<>同一批资料，<br />三次不同的用途。</>}
            note="以下为合成案例，只展示链路，不代表真实用户结论。"
          />
          <div className="grid gap-4 md:grid-cols-3">
            {steps.map((item) => (
              <article
                key={item.step}
                className="group rounded-2xl border border-border bg-card p-6 shadow-[var(--shadow-xs)] transition-all hover:-translate-y-0.5 hover:border-primary/30 hover:shadow-[var(--shadow-md)]"
              >
                <div className="flex items-center justify-between">
                  <span className="grid size-10 place-items-center rounded-xl bg-primary/10 text-primary transition-colors group-hover:bg-[#ff6a3d] group-hover:text-[#1a0d08]">
                    <item.icon className="size-[18px]" />
                  </span>
                  <span className="font-mono text-[11px] font-semibold tracking-[0.12em] text-faint">STEP {item.step}</span>
                </div>
                <h3 className="mt-5 text-[17px] font-bold tracking-[-0.015em]">{item.title}</h3>
                <p className="mt-2 text-[13px] leading-[1.75] text-muted-foreground">{item.body}</p>
                <small className="mt-4 block border-t border-border pt-3 text-[11.5px] text-faint">{item.note}</small>
              </article>
            ))}
          </div>
        </section>

        {/* two inputs */}
        <section className="mt-16" id="case-input">
          <SectionHead
            kicker="INPUT / 01"
            title={<>两份输入，<br />从这里开始。</>}
            note="以下均为虚构内容，不涉及真实个人资料。"
          />
          <div className="grid gap-4 md:grid-cols-2">
            <article className="rounded-2xl border border-border bg-card p-6">
              <span className="font-mono text-[10.5px] font-semibold tracking-[0.16em] text-primary uppercase">
                PERSONAL EVIDENCE
              </span>
              <h3 className="mt-3 text-[17px] font-bold">个人经历与自述</h3>
              <p className="mt-3 text-[13.5px] leading-[1.85] text-ink-2">{demoStory.statement}</p>
              <small className="mt-5 block border-t border-border pt-3 text-[11.5px] text-faint">
                来源：自述文本 · 可追溯 Evidence
              </small>
            </article>
            <article className="rounded-2xl border border-border bg-card p-6">
              <span className="font-mono text-[10.5px] font-semibold tracking-[0.16em] text-primary uppercase">
                TARGET JOB
              </span>
              <h3 className="mt-3 text-[17px] font-bold">{demoStory.role}</h3>
              <p className="mt-3 text-[13.5px] leading-[1.85] whitespace-pre-line text-ink-2">{demoStory.jd}</p>
              <small className="mt-5 block border-t border-border pt-3 text-[11.5px] text-faint">
                输入：岗位描述 · JD REQUIREMENTS
              </small>
            </article>
          </div>
        </section>

        {/* profile */}
        <section className="mt-16">
          <SectionHead
            kicker="PROFILE / 02"
            title={<>把经历拆成<br />可引用的能力。</>}
            note="结构化画像不是新编的履历，而是从 Evidence 中提取的条目。"
          />
          <div className="grid gap-4 md:grid-cols-[1.05fr_0.95fr]">
            <article className="rounded-2xl border border-border bg-card p-6">
              <span className="font-mono text-[10.5px] font-semibold tracking-[0.16em] text-primary uppercase">
                原始证据 / EVIDENCE
              </span>
              <blockquote className="mt-4 rounded-xl border border-brand-line bg-brand-soft/70 p-4 text-[13.5px] leading-[1.8] text-brand-ink">
                “使用 Python、FastAPI 和 LangGraph 构建过多轮 Agent；使用 Qdrant 实现 RAG 检索……”
              </blockquote>
              <small className="mt-4 block text-[11.5px] text-faint">虚构演示文本 · 来源可回看</small>
            </article>
            <article className="flex flex-col rounded-2xl border border-border bg-card p-6">
              <div className="flex items-center justify-between">
                <span className="font-mono text-[10.5px] font-semibold tracking-[0.16em] text-primary uppercase">
                  EXTRACTED PROFILE
                </span>
                <strong className="text-[13px]">技能画像</strong>
              </div>
              <div className="mt-4 flex flex-wrap gap-2">
                {demoStory.skills.map((skill, index) => (
                  <span
                    key={skill}
                    className="inline-flex items-center gap-1.5 rounded-lg border border-border bg-secondary px-2.5 py-1.5 text-[12px] font-semibold text-ink-2"
                  >
                    <span className="font-mono text-[10px] text-primary">{String(index + 1).padStart(2, "0")}</span>
                    {skill}
                  </span>
                ))}
              </div>
              <small className="mt-auto block border-t border-border pt-4 text-[11.5px] leading-[1.7] text-faint">
                本案例中的单条自述只提供有限证据，因此匹配为 partial；系统不会把这些技能都当作充分掌握。
              </small>
            </article>
          </div>
        </section>

        {/* match */}
        <section className="mt-16">
          <SectionHead
            kicker="JOB FIT / 03"
            title={<>岗位要求，<br />逐项对照。</>}
            note="这里展示的是规则匹配结果，不是录用概率或真实用户准确率。"
          />
          <div className="grid gap-4 lg:grid-cols-[260px_minmax(0,1fr)]">
            <div className="flex flex-col justify-center rounded-2xl border border-brand-line bg-gradient-to-br from-[#ff6a3d]/18 to-[#161310] p-6 shadow-[0_18px_40px_-28px_rgba(255,106,61,0.35)]">
              <span className="font-mono text-[10.5px] font-semibold tracking-[0.16em] text-[#ff835f] uppercase">
                VERIFIABLE MATCH
              </span>
              <strong className="mt-2 text-[56px] leading-none font-extrabold tracking-[-0.055em] text-[#ff6a3d] tabular-nums">
                {demoStory.score}
              </strong>
              <p className="mt-3 text-[12.5px] leading-[1.7] text-cream-muted">
                基于此虚构示例与当前规则的匹配分数。证据不足时保留“部分匹配”，不直接写成完全胜任。
              </p>
            </div>
            <div className="overflow-hidden rounded-2xl border border-border bg-card shadow-[var(--shadow-xs)]">
              <div className="hidden grid-cols-[1.4fr_0.6fr_0.7fr_0.7fr] gap-3 border-b border-border bg-secondary px-5 py-3 font-mono text-[10.5px] font-semibold tracking-[0.08em] text-faint uppercase sm:grid">
                <span>岗位要求</span>
                <span>优先级</span>
                <span>状态</span>
                <span>证据</span>
              </div>
              {demoStory.requirements.map((item) => (
                <div
                  key={item.name}
                  className="grid gap-1.5 border-b border-border px-5 py-3.5 text-[13px] last:border-b-0 sm:grid-cols-[1.4fr_0.6fr_0.7fr_0.7fr] sm:items-center sm:gap-3"
                >
                  <strong className="font-semibold">{item.name}</strong>
                  <span className="text-[12px] text-muted-foreground">{item.priority}</span>
                  <span>
                    <b
                      className={
                        item.tone === "gap"
                          ? "inline-flex rounded-full border border-[#ff6b5e]/35 bg-[#ff6b5e]/12 px-2.5 py-0.5 text-[11px] font-semibold text-[#ff6b5e]"
                          : "inline-flex rounded-full border border-[#f0b25c]/35 bg-[#f0b25c]/12 px-2.5 py-0.5 text-[11px] font-semibold text-[#f0b25c]"
                      }
                    >
                      {item.status}
                    </b>
                  </span>
                  <span className="font-mono text-[11.5px] text-muted-foreground">{item.evidence}</span>
                </div>
              ))}
            </div>
          </div>
        </section>

        {/* outputs */}
        <section className="mt-16">
          <SectionHead
            kicker="DECISION / 04"
            title={<>最后交付的，<br />不止一个分数。</>}
            note="把缺口变成可执行行动，再固化为可下载的报告。"
          />
          <div className="grid gap-4 md:grid-cols-3">
            <article className="rounded-2xl border border-border bg-card p-6">
              <span className="font-mono text-[10.5px] font-semibold tracking-[0.16em] text-primary uppercase">
                {outputs[0].label}
              </span>
              <h3 className="mt-3 text-[17px] font-bold">{outputs[0].title}</h3>
              <div className="mt-4 grid gap-3">
                {outputs[0].items?.map(([no, title, body]) => (
                  <div key={no} className="flex gap-3 rounded-xl border border-border bg-secondary p-3">
                    <b className="font-mono text-[11px] text-primary">{no}</b>
                    <p className="text-[12.5px] leading-[1.65]">
                      <strong className="block font-semibold">{title}</strong>
                      <small className="text-muted-foreground">{body}</small>
                    </p>
                  </div>
                ))}
              </div>
            </article>
            {outputs.slice(1).map((item) => (
              <article key={item.label} className="flex flex-col rounded-2xl border border-border bg-card p-6">
                <span className="font-mono text-[10.5px] font-semibold tracking-[0.16em] text-primary uppercase">
                  {item.label}
                </span>
                <h3 className="mt-3 text-[17px] font-bold">{item.title}</h3>
                <p className="mt-2 text-[13px] leading-[1.75] text-muted-foreground">{item.body}</p>
                <Link
                  href={item.href!}
                  className="mt-auto inline-flex items-center gap-1.5 pt-5 text-[12.5px] font-bold text-primary hover:underline"
                >
                  {item.cta} <ArrowUpRight className="size-3.5" />
                </Link>
              </article>
            ))}
          </div>
        </section>

        {/* CTA */}
        <section className="mt-16 overflow-hidden rounded-3xl bg-[#120f0a] p-8 text-[#f6efe2] md:p-12">
          <div className="flex flex-wrap items-center justify-between gap-8">
            <div>
              <Kicker>TRY THE REAL FLOW</Kicker>
              <h2 className="mt-3 text-[28px] leading-[1.18] font-extrabold tracking-[-0.035em] sm:text-[34px]">
                示例看完，<br />现在轮到你操作。
              </h2>
              <p className="mt-3 max-w-[540px] text-[13px] leading-[1.75] text-[#f6efe2]/65">
                示例资料留在这页。进入个人主页后，可以从真实记录继续；职业发展入口仍可从侧栏进入。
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
