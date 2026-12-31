"use client";

import Link from "next/link";
import {
  ArrowRight,
  ArrowUpRight,
  Brain,
  CalendarCheck,
  Check,
  CloudOff,
  Download,
  Feather,
  FolderInput,
  LineChart,
  PlayCircle,
  RotateCcw,
  ShieldCheck,
  Sparkles,
  Target,
  Timer,
  UserRound,
  Zap,
} from "lucide-react";

import { Button } from "@/components/ui/button";
import { SiteFooter } from "@/components/site-chrome";
import { ThemeToggle } from "@/components/theme/theme-toggle";
import { useTheme } from "@/components/theme/theme-provider";
import { LogoMark } from "@/components/shell/logo";
import {
  BlurText,
  CountUp,
  HeroBackdrop,
  Reveal,
  ShinyText,
  SpotlightCard,
} from "@/components/landing/effects";
import { ProductMockup } from "@/components/landing/product-mockup";

const navLinks = [
  { href: "#features", label: "功能" },
  { href: "#flow", label: "工作流" },
  { href: "#principles", label: "为什么是 LifeLens" },
  { href: "/demo", label: "案例体验" },
  { href: "/architecture", label: "系统设计" },
];

const stats = [
  { value: 5, suffix: " 步", label: "记录到复盘的完整闭环" },
  { value: 6, suffix: " 个", label: "核心成长模块" },
  { value: 100, suffix: "%", label: "开源可审计（MIT）" },
  { value: 0, suffix: " 项", label: "强制云端或模型依赖" },
];

const features = [
  {
    icon: Feather,
    title: "记录与导入",
    copy: "随手记录日常经历，或导入支持的聊天记录与文档，保留原文、时间和来源。",
    href: "/records",
    span: "lg:col-span-4",
    tone: "from-[var(--brand-soft)] to-transparent text-[var(--brand-ink)]",
    visual: "record" as const,
  },
  {
    icon: UserRound,
    title: "整理个人档案",
    copy: "批量核对候选陈述，沉淀当前有效的偏好、约束、能力与时间线。",
    href: "/profile",
    span: "lg:col-span-2",
    tone: "from-[var(--success-soft)] to-transparent text-[var(--success)]",
    visual: "profile" as const,
  },
  {
    icon: Brain,
    title: "认识自己",
    copy: "生成个人说明书与认知洞察，也可以向个人助手提问并回看每条来源。",
    href: "/agent",
    span: "lg:col-span-2",
    tone: "from-[var(--warn-soft)] to-transparent text-[var(--warn)]",
    visual: "insight" as const,
  },
  {
    icon: Target,
    title: "安排目标与行动",
    copy: "结合目标期限与可用时间，把下一步拆成确认后占用预算的具体行动。",
    href: "/planning",
    span: "lg:col-span-2",
    tone: "from-[var(--brand-soft)] to-transparent text-[var(--brand-ink)]",
    visual: "plan" as const,
  },
  {
    icon: LineChart,
    title: "执行与复盘",
    copy: "记录实际投入，按周、月、年回看统计，把复盘结论变成下一次调整。",
    href: "/review",
    span: "lg:col-span-2",
    tone: "from-[var(--success-soft)] to-transparent text-[var(--success)]",
    visual: "review" as const,
  },
  {
    icon: Download,
    title: "选择性导出",
    copy: "按需生成个人说明书、人生规划、决策备忘或选择性导出；随时撤回与删除。",
    href: "/review",
    span: "lg:col-span-6",
    tone: "from-[var(--warn-soft)] to-transparent text-[var(--warn)]",
    visual: "export" as const,
  },
];

const principles = [
  {
    icon: ShieldCheck,
    title: "数据在你的设备",
    copy: "记录、档案与计划保存在本地服务与数据库中，不拿你的经历换广告或训练数据。",
  },
  {
    icon: CloudOff,
    title: "模型可选，不绑定",
    copy: "未配置模型时，手工记录、档案核对、计划与复盘一样完整可用；接入模型也由你决定。",
  },
  {
    icon: RotateCcw,
    title: "每一步可追溯、可撤回",
    copy: "候选陈述需要你确认，导出与删除都有清单，原始来源始终可以回看。",
  },
];

const steps = [
  {
    no: "01",
    icon: Feather,
    title: "记录与导入",
    copy: "手工记录或导入对话与文档，保留原文、日期与来源。",
    href: "/records",
    action: "从一段记录开始",
  },
  {
    no: "02",
    icon: ShieldCheck,
    title: "核对证据",
    copy: "逐条确认哪些陈述属于你本人，每句话都能回到原始来源。",
    href: "/profile",
    action: "打开个人档案",
  },
  {
    no: "03",
    icon: CalendarCheck,
    title: "时间与计划",
    copy: "先定本周可用时间，再拆行动；超额会被自动拦下。",
    href: "/week",
    action: "安排本周计划",
  },
  {
    no: "04",
    icon: Timer,
    title: "实际投入",
    copy: "完成后记录实际分钟与结果。计划与投入分开，模型不能代写。",
    href: "/week",
    action: "查看本周时间",
  },
  {
    no: "05",
    icon: RotateCcw,
    title: "复盘与导出",
    copy: "汇总认知变化与实际投入，生成可编辑、可导出的复盘与报告。",
    href: "/review",
    action: "生成复盘与导出",
  },
];

function FeatureVisual({ kind }: { kind: (typeof features)[number]["visual"] }) {
  if (kind === "record") {
    return (
      <div data-theme-scope="dark" className="mt-6 grid gap-2 sm:grid-cols-[1.2fr_1fr]">
        <div className="rounded-xl border border-white/10 bg-[#161310] p-3.5 shadow-xs">
          <div className="flex items-center gap-2 text-[11px] font-semibold text-muted-foreground">
            <span className="size-2 rounded-full bg-primary" /> 今天 · 工作记录
          </div>
          <p className="mt-2 text-[12.5px] leading-relaxed text-ink-2">
            “把本周的用户访谈整理成三条结论，其中两条可以直接放进下个迭代。”
          </p>
          <div className="mt-3 flex flex-wrap gap-1.5">
            <span className="rounded-full bg-secondary px-2 py-0.5 text-[10px] font-medium text-muted-foreground">原文保留</span>
            <span className="rounded-full bg-secondary px-2 py-0.5 text-[10px] font-medium text-muted-foreground">来源可回看</span>
          </div>
        </div>
        <div className="flex flex-col justify-center gap-2 rounded-xl border border-dashed border-border bg-[#161310]/70 p-3.5">
          {[
            { label: "手工记录", icon: Feather },
            { label: "聊天记录", icon: FolderInput },
            { label: "简历 / 文档", icon: Zap },
          ].map((item) => (
            <div key={item.label} className="flex items-center gap-2 rounded-lg bg-[#1d1915] px-2.5 py-2 text-[12px] font-medium text-ink-2 shadow-xs">
              <item.icon className="size-3.5 text-primary" />
              {item.label}
            </div>
          ))}
        </div>
      </div>
    );
  }

  if (kind === "profile") {
    return (
      <div data-theme-scope="dark" className="mt-5 grid gap-2">
        {[
          { text: "偏好：深度工作放在上午", tag: "已确认" },
          { text: "约束：每周可投入 6 小时", tag: "待核对" },
          { text: "能力：用户研究 · 写作", tag: "已确认" },
        ].map((row, index) => (
          <div key={row.text} className="flex items-center justify-between gap-2 rounded-xl border border-white/10 bg-[#161310] px-3 py-2.5 text-[12px] shadow-xs">
            <span className="flex min-w-0 items-center gap-2 text-ink-2">
              <span
                className={
                  index === 1
                    ? "size-1.5 shrink-0 rounded-full bg-[#f0b25c]"
                    : "size-1.5 shrink-0 rounded-full bg-[#6fbf9f]"
                }
              />
              <span className="truncate">{row.text}</span>
            </span>
            <span className="shrink-0 text-[10px] font-semibold text-muted-foreground">{row.tag}</span>
          </div>
        ))}
      </div>
    );
  }

  if (kind === "insight") {
    return (
      <div data-theme-scope="dark" className="mt-5 grid gap-2.5">
        <div className="ml-auto max-w-[88%] rounded-2xl rounded-br-md bg-primary px-3.5 py-2.5 text-[12px] leading-relaxed text-primary-foreground shadow-sm">
          我最近的工作节奏有什么变化？
        </div>
        <div className="max-w-[92%] rounded-2xl rounded-bl-md border border-white/10 bg-[#161310] px-3.5 py-2.5 text-[12px] leading-relaxed text-ink-2 shadow-xs">
          最近两周，你把深度工作集中到了上午，并减少了 2 次临时加塞。
          <span className="mt-1.5 block text-[10.5px] text-faint">来源：4 条记录 · 1 条复盘</span>
        </div>
      </div>
    );
  }

  if (kind === "plan") {
    return (
      <div data-theme-scope="dark" className="mt-5 grid gap-2.5 rounded-xl border border-white/10 bg-[#161310] p-3.5 shadow-xs">
        {[
          { label: "整理访谈结论", value: 80, tone: "bg-[#ff6a3d]" },
          { label: "完成课程作业", value: 45, tone: "bg-[#c9f27a]" },
          { label: "准备周复盘", value: 15, tone: "bg-[#f0b25c]" },
        ].map((row) => (
          <div key={row.label}>
            <div className="flex items-center justify-between text-[11.5px] text-ink-2">
              <span className="font-medium">{row.label}</span>
              <span className="font-mono text-[10px] text-faint">{row.value}%</span>
            </div>
            <div className="mt-1.5 h-1.5 overflow-hidden rounded-full bg-secondary">
              <div className={`h-full rounded-full ${row.tone}`} style={{ width: `${row.value}%` }} />
            </div>
          </div>
        ))}
      </div>
    );
  }

  if (kind === "review") {
    const bars = [38, 52, 30, 64, 48, 72, 58];
    return (
      <div data-theme-scope="dark" className="mt-5 rounded-xl border border-white/10 bg-[#161310] p-3.5 shadow-xs">
        <div className="flex items-end justify-between text-[10px] text-faint">
          <span>本周实际投入</span>
          <span className="font-mono">5h 20m</span>
        </div>
        <div className="mt-3 flex h-16 items-end gap-2">
          {bars.map((height, index) => (
            <div
              key={index}
              className={
                index === 5
                  ? "flex-1 rounded-t-md bg-gradient-to-t from-[#ff6a3d] to-[#ffb199]"
                  : "flex-1 rounded-t-md bg-secondary"
              }
              style={{ height: `${height}%` }}
            />
          ))}
        </div>
        <div className="mt-2 flex justify-between font-mono text-[9px] text-faint">
          {["一", "二", "三", "四", "五", "六", "日"].map((day) => <span key={day}>{day}</span>)}
        </div>
      </div>
    );
  }

  return (
    <div data-theme-scope="dark" className="mt-5 flex flex-wrap gap-2">
      {["个人说明书", "人生规划", "决策备忘", "选择性导出", "按范围导出", "随时撤回"].map((item) => (
        <span key={item} className="inline-flex items-center gap-1.5 rounded-full border border-white/10 bg-[#161310] px-3 py-1.5 text-[11.5px] font-medium text-ink-2 shadow-xs">
          <Check className="size-3 text-[#c9f27a]" strokeWidth={2.6} />
          {item}
        </span>
      ))}
    </div>
  );
}

export function LandingPage() {
  const { resolved } = useTheme();
  const headlineGradient =
    resolved === "light" ? ["#c8461c", "#a63814", "#9a5b00"] : ["#ffc9a6", "#f39464", "#e9c58f"];
  return (
    <main id="main-content" tabIndex={-1} className="relative min-h-dvh overflow-x-clip bg-background text-ink outline-none">
      {/* ---------- hero ---------- */}
      <section className="relative overflow-hidden bg-[var(--hero-bg)] pb-28 text-[var(--hero-ink)]">
        <HeroBackdrop />
        <div className="relative z-10 mx-auto max-w-[1240px] px-5 sm:px-8">
          <header className="flex h-20 items-center justify-between gap-4">
            <Link href="/" className="flex w-max items-center gap-2.5" aria-label="LifeLens 首页">
              <LogoMark />
              <span className="text-[17px] font-bold tracking-[-0.03em] text-[var(--hero-ink)]">LifeLens</span>
            </Link>
            <nav aria-label="主导航" className="hidden items-center gap-1 lg:flex">
              {navLinks.map((link) => (
                <Link
                  key={link.href}
                  href={link.href}
                  className="rounded-lg px-3 py-2 text-[13px] font-medium text-[var(--hero-muted)] transition-colors hover:bg-[var(--hero-soft)] hover:text-[var(--hero-ink)]"
                >
                  {link.label}
                </Link>
              ))}
            </nav>
            <div className="flex items-center gap-2">
              <ThemeToggle variant="hero" />
              <Link
                href="/start"
                className="hidden rounded-lg px-3 py-2 text-[13px] font-medium text-[var(--hero-muted)] transition-colors hover:text-[var(--hero-ink)] sm:inline-flex"
              >
                快速开始
              </Link>
              <Button asChild size="sm" className="h-9 rounded-[10px] px-4">
                <Link href="/home">
                  进入工作台 <ArrowRight className="size-3.5" />
                </Link>
              </Button>
            </div>
          </header>

          <div className="grid items-center gap-14 py-12 lg:grid-cols-[1.02fr_0.98fr] lg:gap-10 lg:py-16">
            <div className="min-w-0">
              <div className="inline-flex items-center gap-2 rounded-full border border-[var(--hero-line)] bg-[var(--hero-soft)] px-3.5 py-1.5 text-[11.5px] font-semibold tracking-[0.02em] backdrop-blur">
                <span className="relative flex size-1.5">
                  <span className="absolute inline-flex size-full animate-ping rounded-full bg-[var(--brand)] opacity-70" />
                  <span className="relative inline-flex size-1.5 rounded-full bg-[var(--brand-hover)]" />
                </span>
                <ShinyText>LifeLens v0.1.0 · 开源本地优先的个人成长工作台</ShinyText>
              </div>

              <h1 className="mt-6 text-[46px] leading-[1.06] font-extrabold tracking-[-0.045em] text-[var(--hero-ink)] sm:text-[60px] lg:text-[68px]">
                <BlurText text="记录经历，" />
                <span className="block pb-1">
                  <BlurText
                    text="安排下一步。"
                    delay={0.32}
                    gradient={headlineGradient}
                  />
                </span>
              </h1>

              <p className="mt-6 max-w-[530px] text-[15px] leading-[1.85] text-[var(--hero-muted)]">
                回顾过去、认识当下、规划未来。LifeLens 把零散经历整理成可回看的个人档案，按可用时间安排目标与行动，并用实际投入复盘。未配置模型时，核心流程依然完整可用。
              </p>

              <div className="mt-8 flex flex-wrap items-center gap-3">
                <Button asChild size="lg" className="h-11 rounded-xl px-5 text-sm">
                  <Link href="/records">
                    开始记录 <ArrowRight className="size-4" />
                  </Link>
                </Button>
                <Button
                  asChild
                  size="lg"
                  variant="secondary"
                  className="h-11 rounded-xl border-[var(--hero-line)] bg-[var(--hero-soft)] px-5 text-sm text-[var(--hero-ink)] shadow-none hover:border-[var(--hover-line)] hover:bg-[var(--hero-soft-hover)]"
                >
                  <Link href="/demo">
                    <PlayCircle className="size-4" /> 查看示例体验
                  </Link>
                </Button>
                <Link
                  href="/start"
                  className="inline-flex h-11 items-center gap-1.5 px-2 text-[13.5px] font-semibold text-[var(--hero-muted)] transition-colors hover:text-[var(--hero-ink)]"
                >
                  查看启动方法 <span aria-hidden="true">→</span>
                </Link>
              </div>

              <div className="mt-10 grid max-w-[520px] grid-cols-2 gap-x-6 gap-y-3 text-[12px] text-[var(--hero-faint)] sm:grid-cols-4">
                {[
                  "MIT 开源",
                  "本地优先",
                  "可导出与删除",
                  "不绑定模型",
                ].map((item) => (
                  <span key={item} className="inline-flex items-center gap-1.5">
                    <Check className="size-3.5 text-[var(--pine)]" strokeWidth={2.4} />
                    {item}
                  </span>
                ))}
              </div>
            </div>

            <div className="relative min-w-0 lg:pl-4">
              <ProductMockup />
            </div>
          </div>
        </div>
      </section>

      {/* ---------- stats strip ---------- */}
      <div className="relative z-20 mx-auto -mt-14 max-w-[1080px] px-5 sm:px-8">
        <Reveal>
          <div className="grid grid-cols-2 gap-px overflow-hidden rounded-2xl border border-border bg-border shadow-lg lg:grid-cols-4">
            {stats.map((stat) => (
              <div key={stat.label} className="bg-card px-5 py-6 text-center sm:px-7 sm:py-7">
                <div className="text-[30px] font-extrabold tracking-[-0.04em] text-ink sm:text-[36px]">
                  <CountUp value={stat.value} suffix={stat.suffix} />
                </div>
                <p className="mt-1.5 text-[12px] font-medium text-muted-foreground">{stat.label}</p>
              </div>
            ))}
          </div>
        </Reveal>
      </div>

      {/* ---------- features ---------- */}
      <section id="features" className="scroll-mt-10 px-5 py-20 sm:px-8 sm:py-28">
        <div className="mx-auto max-w-[1200px]">
          <Reveal className="max-w-[720px]">
            <span className="inline-flex items-center gap-2 font-mono text-[11px] font-semibold tracking-[0.16em] text-primary uppercase">
              <span className="h-px w-6 bg-primary/50" /> 一个工作台，走完整条成长路径
            </span>
            <h2 className="mt-4 text-[34px] leading-[1.14] font-extrabold tracking-[-0.035em] sm:text-[46px]">
              从一段记录，
              <br />
              到下一步行动。
            </h2>
            <p className="mt-5 max-w-[560px] text-[15px] leading-[1.8] text-muted-foreground">
              记录、档案、目标、行动与复盘彼此相连。所有内容都保留来源，每次调整都有依据。
            </p>
          </Reveal>

          <div className="mt-12 grid gap-4 lg:grid-cols-6">
            {features.map((feature, index) => {
              const Icon = feature.icon;
              return (
                <Reveal key={feature.title} delay={index * 0.06} className={feature.span}>
                  <SpotlightCard className="flex h-full flex-col p-6">
                    <div className="flex items-start justify-between gap-4">
                      <span className={`grid size-11 place-items-center rounded-xl bg-gradient-to-br ${feature.tone} border border-[var(--line)] shadow-xs`}>
                        <Icon className="size-5" strokeWidth={1.9} />
                      </span>
                      <Link
                        href={feature.href}
                        aria-label={`前往${feature.title}`}
                        className="grid size-8 place-items-center rounded-full border border-border bg-card text-muted-foreground transition-all group-hover:border-[var(--brand-line)] group-hover:bg-[var(--brand)] group-hover:text-[var(--on-brand)]"
                      >
                        <ArrowUpRight className="size-4" />
                      </Link>
                    </div>
                    <h3 className="mt-5 text-[18px] font-bold tracking-[-0.02em]">{feature.title}</h3>
                    <p className="mt-2 max-w-[520px] text-[13.5px] leading-[1.75] text-muted-foreground">
                      {feature.copy}
                    </p>
                    <FeatureVisual kind={feature.visual} />
                  </SpotlightCard>
                </Reveal>
              );
            })}
          </div>
        </div>
      </section>

      {/* ---------- principles (dark) ---------- */}
      <section id="principles" data-theme-scope="dark" className="scroll-mt-10 relative overflow-hidden bg-[#14100b] px-5 py-20 text-[#f6efe2] sm:px-8 sm:py-28">
        <div
          aria-hidden="true"
          className="pointer-events-none absolute inset-0 bg-[radial-gradient(700px_400px_at_15%_0%,rgba(255,106,61,.16),transparent_65%),radial-gradient(640px_420px_at_92%_100%,rgba(201,242,122,.08),transparent_65%)]"
        />
        <div
          aria-hidden="true"
          className="pointer-events-none absolute inset-0 opacity-40 [background-image:linear-gradient(rgba(255,255,255,.04)_1px,transparent_1px),linear-gradient(90deg,rgba(255,255,255,.04)_1px,transparent_1px)] [background-size:56px_56px] [mask-image:radial-gradient(75%_70%_at_50%_40%,black,transparent)]"
        />
        <div className="relative z-10 mx-auto max-w-[1200px]">
          <Reveal className="mx-auto max-w-[640px] text-center">
            <span className="font-mono text-[11px] font-semibold tracking-[0.16em] text-[#ff835f] uppercase">
              Why LifeLens
            </span>
            <h2 className="mt-4 text-[32px] leading-[1.16] font-extrabold tracking-[-0.035em] sm:text-[42px]">
              本地优先，不拿你的数据做交换。
            </h2>
            <p className="mt-4 text-[14.5px] leading-[1.8] text-white/50">
              成长工具应该安静地待在你的设备里，理解你，而不是收集你。
            </p>
          </Reveal>

          <div className="mt-14 grid gap-4 md:grid-cols-3">
            {principles.map((item, index) => {
              const Icon = item.icon;
              return (
                <Reveal key={item.title} delay={index * 0.08}>
                  <div className="group relative h-full overflow-hidden rounded-2xl border border-white/[0.08] bg-white/[0.035] p-6 backdrop-blur transition-all duration-300 hover:-translate-y-1 hover:border-white/[0.16] hover:bg-white/[0.055]">
                    <span className="grid size-11 place-items-center rounded-xl border border-white/10 bg-gradient-to-br from-white/[0.12] to-white/[0.02] text-[#ff835f]">
                      <Icon className="size-5" strokeWidth={1.8} />
                    </span>
                    <h3 className="mt-5 text-[17px] font-bold tracking-[-0.015em]">{item.title}</h3>
                    <p className="mt-2.5 text-[13.5px] leading-[1.8] text-white/48">{item.copy}</p>
                  </div>
                </Reveal>
              );
            })}
          </div>

          <Reveal delay={0.1}>
            <div className="mt-10 flex flex-wrap items-center justify-center gap-x-8 gap-y-3 font-mono text-[11px] tracking-[0.08em] text-white/32">
              <span>FastAPI</span>
              <span>·</span>
              <span>Next.js 16</span>
              <span>·</span>
              <span>PostgreSQL</span>
              <span>·</span>
              <span>SQLite</span>
              <span>·</span>
              <span>OpenAI-compatible</span>
              <span>·</span>
              <span>MIT License</span>
            </div>
          </Reveal>
        </div>
      </section>

      {/* ---------- flow ---------- */}
      <section id="flow" className="scroll-mt-10 px-5 py-20 sm:px-8 sm:py-28">
        <div className="mx-auto max-w-[1200px]">
          <Reveal className="flex flex-col justify-between gap-6 md:flex-row md:items-end">
            <div>
              <span className="inline-flex items-center gap-2 font-mono text-[11px] font-semibold tracking-[0.16em] text-primary uppercase">
                <span className="h-px w-6 bg-primary/50" /> 工作流
              </span>
              <h2 className="mt-4 text-[32px] leading-[1.14] font-extrabold tracking-[-0.035em] sm:text-[42px]">
                五步，走完一个成长闭环。
              </h2>
            </div>
            <p className="max-w-[400px] text-[14px] leading-[1.8] text-muted-foreground">
              不用一次做完。今天先记下一段经历，下一步会在你需要时自然出现。
            </p>
          </Reveal>

          <div className="relative mt-12 grid gap-4 sm:grid-cols-2 lg:grid-cols-5">
            <div
              aria-hidden="true"
              className="pointer-events-none absolute top-[52px] right-[10%] left-[10%] hidden h-px bg-gradient-to-r from-transparent via-[var(--brand-line)] to-transparent lg:block"
            />
            {steps.map((step, index) => {
              const Icon = step.icon;
              return (
                <Reveal key={step.no} delay={index * 0.1}>
                  <div className="relative flex h-full flex-col rounded-2xl border border-border bg-card p-6 shadow-sm transition-all duration-300 hover:-translate-y-1 hover:shadow-md">
                    <div className="flex items-center justify-between">
                      <span className="grid size-12 place-items-center rounded-2xl border border-[var(--brand-line)] bg-[var(--brand-soft)] text-[var(--brand-ink)] shadow-xs">
                        <Icon className="size-5" strokeWidth={1.9} />
                      </span>
                      <span className="font-mono text-[28px] font-bold tracking-[-0.04em] text-border">
                        {step.no}
                      </span>
                    </div>
                    <h3 className="mt-6 text-[18px] font-bold tracking-[-0.02em]">{step.title}</h3>
                    <p className="mt-2.5 text-[13.5px] leading-[1.8] text-muted-foreground">{step.copy}</p>
                    <Link
                      href={step.href}
                      className="mt-6 inline-flex w-max items-center gap-1.5 text-[13px] font-semibold text-primary transition-all hover:gap-2.5"
                    >
                      {step.action} <ArrowRight className="size-3.5" />
                    </Link>
                  </div>
                </Reveal>
              );
            })}
          </div>

          <Reveal delay={0.1}>
            <div className="mt-12 flex flex-wrap items-center justify-center gap-3 text-[12px] text-muted-foreground">
              <span className="inline-flex items-center gap-1.5 rounded-full border border-border bg-card px-3 py-1.5 shadow-xs">
                <Sparkles className="size-3.5 text-primary" /> 个人助手可回看来源
              </span>
              <span className="inline-flex items-center gap-1.5 rounded-full border border-border bg-card px-3 py-1.5 shadow-xs">
                <CalendarCheck className="size-3.5 text-[var(--pine)]" /> 按可用时间安排
              </span>
              <span className="inline-flex items-center gap-1.5 rounded-full border border-border bg-card px-3 py-1.5 shadow-xs">
                <ShieldCheck className="size-3.5 text-[var(--pine)]" /> 所有导出可撤回
              </span>
            </div>
          </Reveal>
        </div>
      </section>

      {/* ---------- final CTA ---------- */}
      <section className="px-5 pb-6 sm:px-8">
        <Reveal className="mx-auto max-w-[1200px]">
          <div data-theme-scope="dark" className="relative overflow-hidden rounded-[28px] border border-white/[0.08] bg-[#14100b] px-6 py-16 text-center text-[#f6efe2] shadow-lg sm:px-12 sm:py-20">
            <div
              aria-hidden="true"
              className="pointer-events-none absolute inset-0 bg-[radial-gradient(600px_320px_at_50%_0%,rgba(255,106,61,.2),transparent_65%),radial-gradient(500px_300px_at_85%_100%,rgba(201,242,122,.08),transparent_65%)]"
            />
            <div
              aria-hidden="true"
              className="pointer-events-none absolute inset-0 opacity-50 [background-image:linear-gradient(rgba(255,255,255,.045)_1px,transparent_1px),linear-gradient(90deg,rgba(255,255,255,.045)_1px,transparent_1px)] [background-size:48px_48px] [mask-image:radial-gradient(70%_80%_at_50%_50%,black,transparent)]"
            />
            <div className="relative z-10">
              <span className="font-mono text-[11px] font-semibold tracking-[0.16em] text-[#ff835f] uppercase">
                Start today
              </span>
              <h2 className="mx-auto mt-4 max-w-[620px] text-[32px] leading-[1.16] font-extrabold tracking-[-0.035em] sm:text-[44px]">
                从今天的一段记录开始。
              </h2>
              <p className="mx-auto mt-4 max-w-[460px] text-[14.5px] leading-[1.8] text-white/50">
                不需要配置模型，也不用先想清楚所有目标。写下发生了什么，剩下的交给时间与回看。
              </p>
              <div className="mt-8 flex flex-wrap items-center justify-center gap-3">
                <Button asChild size="lg" className="h-11 rounded-xl px-6 text-sm">
                  <Link href="/home">
                    打开我的主页 <ArrowRight className="size-4" />
                  </Link>
                </Button>
                <Button
                  asChild
                  size="lg"
                  variant="secondary"
                  className="h-11 rounded-xl border-white/15 bg-white/[0.06] px-6 text-sm text-cream shadow-none hover:border-white/25 hover:bg-white/[0.11]"
                >
                  <Link href="/records?new=1">
                    <Feather className="size-4" /> 写一条记录
                  </Link>
                </Button>
              </div>
            </div>
          </div>
        </Reveal>
      </section>

      <SiteFooter />
    </main>
  );
}
