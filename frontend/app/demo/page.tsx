import type { Metadata } from "next";
import Link from "next/link";
import { ArrowUpRight, BookOpen, Compass, Layers, ShieldCheck } from "lucide-react";

import { SiteFooter, SiteHeader } from "@/components/site-chrome";
import { demoStory } from "@/lib/demo-story";
import { DemoWalkthrough } from "./demo-walkthrough";

export const metadata: Metadata = {
  title: "示例体验 · LifeLens",
  description: "用一份示例记录，走完从证据确认、安排周容量、记录真实投入到周期复盘的完整链路。",
};

const highlights = [
  {
    step: "01",
    icon: BookOpen,
    title: "从记录出发",
    body: "手写记录、对话存档与资料导入都保留日期、来源和版本。事实先落地，不由模型替你编写。",
    note: "来源可回查",
  },
  {
    step: "02",
    icon: ShieldCheck,
    title: "逐条确认证据",
    body: "本人、他人、AI 建议与引用内容分别标记；泛化推断必须逐条确认，拒绝不会删除原文。",
    note: "确认与撤回都在版本里",
  },
  {
    step: "03",
    icon: Compass,
    title: "按真实容量安排",
    body: "先设周容量与目标，再排本周行动。超额会被拦下，实际投入只来自你亲手记录的事件。",
    note: "计划与投入分开",
  },
  {
    step: "04",
    icon: Layers,
    title: "复盘并导出报告",
    body: "周期复盘汇总认知变化、用户反馈与真实投入，生成可编辑、可导出的 Markdown 与 JSON。",
    note: "每一步都能回到原始记录",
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

export default function DemoPage() {
  return (
    <main className="site-page">
      <SiteHeader active="demo" />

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
            <Kicker>EXAMPLE WALKTHROUGH / LIFELENS</Kicker>
            <h1 className="mt-5 text-[42px] leading-[1.06] font-extrabold tracking-[-0.045em] sm:text-[52px]">
              先看一个人
              <br />
              <span className="bg-gradient-to-r from-[#ff835f] via-[#f2ecdf] to-[#c9f27a] bg-clip-text text-transparent">
                如何理清楚。
              </span>
            </h1>
            <p className="mt-5 max-w-[560px] text-[14px] leading-[1.8] text-[#f6efe2]/70">
              从记录经历、确认可回查证据，到按周容量安排行动、记下真实投入，最后完成一次复盘。下面五步都可以直接点击操作。
            </p>
            <div className="mt-7 flex flex-wrap items-center gap-4">
              <Link
                href="/home"
                className="inline-flex h-11 items-center gap-2 rounded-xl bg-[#efe6d3] px-5 text-[13.5px] font-bold text-[#1a1611] transition-transform hover:-translate-y-0.5"
              >
                自己动手体验 <ArrowUpRight className="size-4" />
              </Link>
              <a href="#walkthrough" className="text-[13px] font-semibold text-[#ffc39e] underline-offset-4 hover:underline">
                直接开始操作 ↓
              </a>
            </div>
          </div>
          <aside className="rounded-3xl border border-white/10 bg-white/[0.045] p-7 backdrop-blur-sm">
            <span className="font-mono text-[10.5px] font-semibold tracking-[0.18em] text-[#ffb28a] uppercase">
              CASE FILE 001
            </span>
            <strong className="mt-3 block text-[26px] font-extrabold tracking-[-0.03em]">{demoStory.person}</strong>
            <p className="mt-1 text-[12.5px] font-semibold text-[#c9f27a]">{demoStory.role}</p>
            <p className="mt-3 text-[13px] leading-[1.8] text-[#f6efe2]/68">{demoStory.summary}</p>
            <small className="mt-5 block border-t border-white/10 pt-4 font-mono text-[11px] text-[#f6efe2]/45">
              {demoStory.badge}
            </small>
          </aside>
        </div>
      </section>

      <div className="mx-auto max-w-[1160px] px-6 py-14 md:px-10 md:py-16">
        <section id="walkthrough">
          <div className="mb-8 flex flex-wrap items-end justify-between gap-5">
            <div>
              <Kicker>TRY IT / 五步实操</Kicker>
              <h2 className="mt-3 text-[28px] leading-[1.18] font-extrabold tracking-[-0.035em] text-ink sm:text-[34px]">
                一条链路，<br />每一步都能回查。
              </h2>
            </div>
            <p className="max-w-[360px] text-[13px] leading-[1.75] text-muted-foreground">
              示例数据只在这页运行，不连接后端，也不会写入你的个人工作区。
            </p>
          </div>
          <DemoWalkthrough />
        </section>

        <section className="mt-16">
          <div className="mb-8 flex flex-wrap items-end justify-between gap-5">
            <div>
              <Kicker>DESIGN PRINCIPLES / 为什么这样设计</Kicker>
              <h2 className="mt-3 text-[28px] leading-[1.18] font-extrabold tracking-[-0.035em] text-ink sm:text-[34px]">
                记录、计划与复盘，<br />各自守住自己的边界。
              </h2>
            </div>
            <p className="max-w-[360px] text-[13px] leading-[1.75] text-muted-foreground">
              不把待办伪装成已发生，不把推断伪装成事实，也不把模型输出直接写进记录。
            </p>
          </div>
          <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
            {highlights.map((item) => (
              <article
                key={item.step}
                className="group rounded-2xl border border-border bg-card p-6 shadow-[var(--shadow-xs)] transition-all hover:-translate-y-0.5 hover:border-primary/30 hover:shadow-[var(--shadow-md)]"
              >
                <div className="flex items-center justify-between">
                  <span className="grid size-10 place-items-center rounded-xl bg-primary/10 text-primary transition-colors group-hover:bg-[#ff6a3d] group-hover:text-[#1a0d08]">
                    <item.icon className="size-[18px]" />
                  </span>
                  <span className="font-mono text-[11px] font-semibold tracking-[0.12em] text-faint">
                    STEP {item.step}
                  </span>
                </div>
                <h3 className="mt-5 text-[17px] font-bold tracking-[-0.015em]">{item.title}</h3>
                <p className="mt-2 text-[13px] leading-[1.75] text-muted-foreground">{item.body}</p>
                <small className="mt-4 block border-t border-border pt-3 text-[11.5px] text-faint">{item.note}</small>
              </article>
            ))}
          </div>
        </section>

        <section className="mt-16 overflow-hidden rounded-3xl bg-[#120f0a] p-8 text-[#f6efe2] md:p-12">
          <div className="flex flex-wrap items-center justify-between gap-8">
            <div>
              <Kicker>TRY THE REAL FLOW</Kicker>
              <h2 className="mt-3 text-[28px] leading-[1.18] font-extrabold tracking-[-0.035em] sm:text-[34px]">
                示例看完，<br />现在轮到你记录。
              </h2>
              <p className="mt-3 max-w-[540px] text-[13px] leading-[1.75] text-[#f6efe2]/65">
                示例数据留在这页。进入个人主页后，从一条真实记录开始，把经历、目标、投入与复盘连起来。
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
