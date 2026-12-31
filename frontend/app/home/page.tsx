"use client";

import Link from "next/link";
import { useEffect, useRef, useState } from "react";
import {
  ArrowRight,
  CalendarCheck,
  Check,
  Clock3,
  Feather,
  Inbox,
  Lock,
  RefreshCw,
  Sparkles,
  Target,
  Timer,
  Trash2,
} from "lucide-react";

import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import {
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
} from "@/components/ui/card";
import { Skeleton } from "@/components/ui/skeleton";
import { Textarea } from "@/components/ui/textarea";
import { InlineAlert, PageContainer, PageHeader } from "@/components/page";
import { cn } from "@/lib/utils";
import {
  clearSampleWorkspace,
  createPersonalRecord,
  getPersonalWorkspaceSession,
  getSampleWorkspace,
  listGoals,
  listPersonalRecords,
  listPlans,
  listProfileClaims,
  loadSampleWorkspace,
  readLedger,
  readPersonalCalendar,
  readPersonalWeek,
  type PersonalCalendar,
  type SampleWorkspaceStatus,
} from "@/lib/api";
import { inboxCounts } from "@/lib/chat-archive";
import { shiftCalendarDay, usePersonalCalendar } from "@/lib/personal-calendar";
import { usePersonalSessionRevision } from "@/lib/use-personal-session";

type HomeData = {
  ledger: Awaited<ReturnType<typeof readLedger>> | null;
  plans: Awaited<ReturnType<typeof listPlans>>;
  week: Awaited<ReturnType<typeof readPersonalWeek>> | null;
  goals: Awaited<ReturnType<typeof listGoals>>;
  claims: Awaited<ReturnType<typeof listProfileClaims>>;
  records: Awaited<ReturnType<typeof listPersonalRecords>>;
};

export default function PersonalHome() {
  const revision = usePersonalSessionRevision();
  return <HomeSession key={revision} />;
}

function HomeSession() {
  const [state, setState] = useState<"loading" | "signed-in" | "guest" | "error">("loading");
  useEffect(() => {
    const controller = new AbortController();
    void getPersonalWorkspaceSession(controller.signal).then((session) => {
      if (!controller.signal.aborted) setState(session.user_id ? "signed-in" : "guest");
    }, () => {
      if (!controller.signal.aborted) setState("error");
    });
    return () => controller.abort();
  }, []);

  if (state === "signed-in") return <Today />;

  const welcomeSteps = [
    {
      icon: Feather,
      title: "写下一段经历",
      body: "手写记录、粘贴聊天片段，或导入已有的对话存档。原文、日期与来源都会保留。",
    },
    {
      icon: Target,
      title: "核对哪些算是「关于我」",
      body: "候选陈述逐条确认后才进入档案。他人转述与模型推断不会被当成你的事实。",
    },
    {
      icon: CalendarCheck,
      title: "按真实可用时间安排下一步",
      body: "先定本周容量，再排行动。计划分钟与实际投入分开记账，超额会被拦下。",
    },
  ];

  return (
    <PageContainer>
      <PageHeader
        eyebrow="Today"
        title="我的主页"
        description="连接个人工作区后，这里会汇总今天到期的行动、本周时间预算与待处理事项。"
      />
      {state === "loading" ? (
        <div className="mt-8 grid gap-4 md:grid-cols-3">
          {[0, 1, 2].map((item) => (
            <Skeleton key={item} className="h-44 rounded-2xl" />
          ))}
        </div>
      ) : (
        <div className="mt-8 grid gap-5 lg:grid-cols-[minmax(0,1.15fr)_minmax(0,0.85fr)]">
          <Card className="relative overflow-hidden p-7 sm:p-8">
            <div
              aria-hidden="true"
              className="pointer-events-none absolute -top-24 -right-16 size-64 rounded-full bg-[radial-gradient(circle,rgba(255,106,61,.16),transparent_65%)]"
            />
            <span className="grid size-12 place-items-center rounded-2xl border border-[#ff6a3d]/35 bg-[#ff6a3d]/12 text-[#ff835f] shadow-xs">
              <Sparkles className="size-5" strokeWidth={1.9} />
            </span>
            <h2 className="mt-5 text-[22px] font-bold tracking-[-0.025em]">
              {state === "error" ? "无法连接个人工作区" : "开始使用个人工作区"}
            </h2>
            <p className="mt-2 max-w-md text-[13.5px] leading-relaxed text-muted-foreground">
              {state === "error"
                ? "请确认本地服务已经启动，然后重试连接。"
                : "连接账户后，可以记录经历、安排本周行动，并回看成长进展。数据保存在你自己的设备里，可随时导出或删除。"}
            </p>
            <div className="mt-6 flex flex-wrap gap-2.5">
              <Button asChild>
                <Link href="/workspace">
                  连接账户 <ArrowRight className="size-4" />
                </Link>
              </Button>
              <Button asChild variant="secondary">
                <Link href="/demo">先看 5 分钟示例</Link>
              </Button>
            </div>
            <ul className="mt-7 grid gap-2.5 border-t border-border pt-5 text-[12.5px] text-muted-foreground sm:grid-cols-2">
              {["不需要配置模型也能记录与复盘", "每条结论都能回到原始记录", "随时导出或删除自己的数据", "开源自托管，数据不离开本机"].map((item) => (
                <li key={item} className="flex items-start gap-2">
                  <Check className="mt-0.5 size-3.5 shrink-0 text-primary" strokeWidth={2.4} />
                  {item}
                </li>
              ))}
            </ul>
          </Card>

          <Card className="p-6 sm:p-7">
            <p className="font-mono text-[10.5px] font-semibold tracking-[0.16em] text-primary uppercase">
              How it works
            </p>
            <h2 className="mt-2 text-[17px] font-bold tracking-[-0.02em]">连接之后，三步开始</h2>
            <ol className="mt-5 grid gap-4">
              {welcomeSteps.map((step, index) => {
                const Icon = step.icon;
                return (
                  <li key={step.title} className="flex gap-3.5">
                    <span className="relative grid size-9 shrink-0 place-items-center rounded-xl border border-border bg-secondary text-ink-2">
                      <Icon className="size-4" strokeWidth={1.9} />
                      <span className="absolute -top-1.5 -left-1.5 grid size-4 place-items-center rounded-full bg-primary font-mono text-[9px] font-bold text-primary-foreground">
                        {index + 1}
                      </span>
                    </span>
                    <div className="min-w-0">
                      <p className="text-[13.5px] font-semibold tracking-[-0.01em] text-ink">{step.title}</p>
                      <p className="mt-1 text-[12.5px] leading-relaxed text-muted-foreground">{step.body}</p>
                    </div>
                  </li>
                );
              })}
            </ol>
          </Card>
        </div>
      )}
    </PageContainer>
  );
}

function Today() {
  const result = usePersonalCalendar();
  if (result?.error) {
    return (
      <PageContainer>
        <PageHeader eyebrow="Today" title="我的主页" />
        <InlineAlert className="mt-6">{result.error}</InlineAlert>
      </PageContainer>
    );
  }
  if (!result?.data) {
    return (
      <PageContainer>
        <PageHeader eyebrow="Today" title="我的主页" />
        <div role="status" className="mt-8 grid gap-4 lg:grid-cols-[1.65fr_1fr]">
          <Skeleton className="h-80 rounded-2xl" />
          <div className="grid gap-4">
            <Skeleton className="h-38 rounded-2xl" />
            <Skeleton className="h-38 rounded-2xl" />
          </div>
          <span className="sr-only">正在读取周历…</span>
        </div>
      </PageContainer>
    );
  }
  return <Dashboard key={result.data.window.week_start} calendar={result.data} />;
}

function Dashboard({ calendar }: { calendar: PersonalCalendar }) {
  const week = calendar.window.week_start;
  const [data, setData] = useState<HomeData>();
  const [failed, setFailed] = useState<string[]>([]);
  const [inbox, setInbox] = useState<Record<string, number>>({});
  const [refresh, setRefresh] = useState(0);
  const [sample, setSample] = useState<SampleWorkspaceStatus | null>(null);
  const [sampleBusy, setSampleBusy] = useState(false);
  const [sampleError, setSampleError] = useState("");
  const [sampleNotice, setSampleNotice] = useState("");
  const [confirmClear, setConfirmClear] = useState(false);

  useEffect(() => {
    const controller = new AbortController();
    void Promise.allSettled([
      readLedger(week),
      listPlans(week, controller.signal),
      readPersonalWeek(week, undefined, controller.signal),
      listGoals(controller.signal),
      listProfileClaims(),
      listPersonalRecords(0, 3, controller.signal),
    ]).then(([ledger, plans, current, goals, claims, records]) => {
      if (!controller.signal.aborted) {
        setData({
          ledger: ledger.status === "fulfilled" ? ledger.value : null,
          plans: plans.status === "fulfilled" ? plans.value : [],
          week: current.status === "fulfilled" ? current.value : null,
          goals: goals.status === "fulfilled" ? goals.value : [],
          claims: claims.status === "fulfilled" ? claims.value : [],
          records: records.status === "fulfilled" ? records.value : [],
        });
        const labels = ["周预算", "多目标行动", "普通周行动", "发展目标", "待核对资料", "个人记录"];
        setFailed([ledger, plans, current, goals, claims, records].flatMap(
          (result, index) => result.status === "rejected" ? [labels[index]] : [],
        ));
      }
    });
    void inboxCounts(controller.signal).then((value) => {
      if (!controller.signal.aborted) setInbox(value.by_type);
    }, () => undefined);
    void getSampleWorkspace(controller.signal).then((value) => {
      if (!controller.signal.aborted) setSample(value);
    }, () => undefined);
    return () => controller.abort();
  }, [week, refresh]);

  async function loadSample() {
    setSampleBusy(true);
    setSampleError("");
    setSampleNotice("");
    try {
      const next = await loadSampleWorkspace();
      setSample(next);
      setSampleNotice("示例工作区已载入：3 条记录、2 条确认陈述、1 个目标、本周计划与复盘。");
      setRefresh((value) => value + 1);
    } catch (failure) {
      setSampleError(failure instanceof Error ? failure.message : "载入示例工作区失败，请稍后重试。");
    } finally {
      setSampleBusy(false);
    }
  }

  async function clearSample() {
    setSampleBusy(true);
    setSampleError("");
    setSampleNotice("");
    try {
      await clearSampleWorkspace();
      setConfirmClear(false);
      setSampleNotice("示例数据已清空。你后来写入的真实记录会保留。");
      setRefresh((value) => value + 1);
      const next = await getSampleWorkspace();
      setSample(next);
    } catch (failure) {
      setSampleError(failure instanceof Error ? failure.message : "清空示例工作区失败，请稍后重试。");
    } finally {
      setSampleBusy(false);
    }
  }

  const weekHref = "/week?week=" + week;
  const planHref = "/planning?week=" + week;
  const actions = data ? [
    ...data.plans.filter((plan) => plan.status === "active").flatMap((plan) => plan.actions
      .filter((action) => !action.completed).map((action) => ({
        ...action,
        goal: action.goal_ids.map((id) => data.goals.find((goal) => goal.id === id)?.title)
          .filter(Boolean).join("、"),
        href: planHref + "&action=" + action.id + "#plan-" + plan.id,
        blocked: action.depends_on.some((id) => !plan.actions.find((item) => item.id === id)?.completed),
      }))),
    ...(data.week?.actions ?? []).filter((action) => !action.completed).map((action) => ({
      ...action, due_date: null, goal: data.week?.goal ?? "", expected_outcome: "",
      href: weekHref + "&action=" + action.id + "#week-progress", blocked: false,
    })),
  ] : [];
  const due = actions.filter((item) => item.due_date && item.due_date <= calendar.today)
    .sort((left, right) => (left.due_date ?? "").localeCompare(right.due_date ?? ""));
  const later = actions.filter((item) => !item.due_date || item.due_date > calendar.today);
  const claims = data?.claims.filter((item) => item.approval_status === "proposed").length ?? 0;
  const goals = data?.goals.filter((item) => item.status === "active") ?? [];
  const hasRecords = (data?.records.length ?? 0) > 0;
  const capacitySet = data?.week?.capacity_minutes !== null && data?.week?.capacity_minutes !== undefined;
  const setupSteps = [
    { done: hasRecords, title: "写下第一条记录", body: "记下今天发生的一件事，日期可以留空。", href: "/capture", cta: "快速记录" },
    { done: capacitySet, title: "设定本周容量", body: "定下这周真正可用的分钟数与一句目标。", href: weekHref, cta: "设置容量" },
    { done: goals.length > 0, title: "安排一个下一步", body: "把目标拆成一条可执行的本周行动。", href: planHref, cta: "打开计划" },
  ];
  const setupDone = setupSteps.filter((step) => step.done).length;
  const showSetup = Boolean(data) && failed.length === 0 && setupDone < setupSteps.length;
  const pendingCount = (inbox.chat_insight ?? 0) + (inbox.source_review ?? 0);
  const claimCount = inbox.profile_claim ?? 0;
  const timeValue = !data
    ? "…"
    : typeof data.ledger?.available_minutes === "number"
      ? data.ledger.available_minutes
      : "—";
  const timeLabel = !data
    ? "读取中"
    : !data.ledger
      ? "周预算暂不可用"
      : data.ledger.available_minutes === null
        ? "尚未设置周容量"
        : "分钟可安排";

  return (
    <PageContainer>
      <PageHeader
        eyebrow={`${calendar.today} · ${calendar.window.time_zone}`}
        title="我的主页"
        description="今天到期与逾期、本周其他行动，以及你还能安排的时间。"
        actions={
          <>
            <Button asChild variant="secondary" size="sm" className="h-9">
              <Link href="/agent">
                <Sparkles className="size-3.5 text-primary" /> 问个人助手
              </Link>
            </Button>
            <Button asChild variant="secondary" size="sm" className="h-9">
              <Link href={weekHref}>
                <CalendarCheck className="size-3.5" /> 安排本周
              </Link>
            </Button>
          </>
        }
      />

      {failed.length > 0 && (
        <InlineAlert className="mt-6">
          暂时无法读取{failed.join("、")}。
          <button
            type="button"
            className="secondary h-8 rounded-lg px-3 text-xs"
            onClick={() => setRefresh((value) => value + 1)}
          >
            <RefreshCw className="size-3.5" /> 重试
          </button>
        </InlineAlert>
      )}

      {(sampleError || sampleNotice) && (
        <InlineAlert
          tone={sampleError ? "error" : "success"}
          role={sampleError ? "alert" : "status"}
          className="mt-5"
        >
          {sampleError || sampleNotice}
        </InlineAlert>
      )}

      {sample?.loaded && (
        <section
          aria-label="示例工作区"
          className="mt-5 flex flex-wrap items-center justify-between gap-4 rounded-2xl border border-[#c9f27a]/25 bg-[#c9f27a]/[0.06] px-5 py-4"
        >
          <div className="min-w-0">
            <p className="flex items-center gap-2 text-[13.5px] font-semibold text-ink">
              <Sparkles className="size-4 text-[#c9f27a]" /> 当前包含示例数据
            </p>
            <p className="mt-1 max-w-2xl text-[12.5px] leading-relaxed text-muted-foreground">
              示例工作区生成了 3 条记录、2 条已确认陈述、1 个目标、本周计划与 1 份复盘。清空时会移除这些示例内容；你之后写入的真实记录会保留。
            </p>
          </div>
          {confirmClear ? (
            <div className="flex flex-wrap items-center gap-2" role="group" aria-label="确认清空示例数据">
              <span className="text-[12.5px] font-medium text-ink-2">确定清空示例内容？</span>
              <Button
                type="button"
                variant="secondary"
                size="sm"
                onClick={() => setConfirmClear(false)}
                disabled={sampleBusy}
              >
                取消
              </Button>
              <Button
                type="button"
                size="sm"
                onClick={() => void clearSample()}
                disabled={sampleBusy}
              >
                {sampleBusy ? "正在清空…" : "确认清空"}
              </Button>
            </div>
          ) : (
            <Button
              type="button"
              variant="secondary"
              size="sm"
              onClick={() => setConfirmClear(true)}
              disabled={sampleBusy}
            >
              <Trash2 className="size-3.5" /> 清空示例数据
            </Button>
          )}
        </section>
      )}

      {showSetup && (
        <section
          aria-label="新用户引导"
          className="mt-6 rounded-2xl border border-[#ff6a3d]/25 bg-[#ff6a3d]/[0.05] p-5 sm:p-6"
        >
          <div className="flex flex-wrap items-start justify-between gap-3">
            <div>
              <p className="font-mono text-[10.5px] font-semibold tracking-[0.16em] text-primary uppercase">
                Start here · 约 2 分钟
              </p>
              <h2 className="mt-1.5 text-[18px] font-bold tracking-[-0.02em] text-ink">
                三步完成第一次完整记录
              </h2>
              <p className="mt-1 text-[13px] leading-relaxed text-muted-foreground">
                不用一次做完。先留下一条经历，再决定这周能投入多少。
              </p>
            </div>
            <span className="rounded-full border border-[#ff6a3d]/30 bg-[#ff6a3d]/10 px-3 py-1 font-mono text-[11px] font-semibold text-[#ff835f]">
              {setupDone} / {setupSteps.length}
            </span>
          </div>
          {sample?.eligible && (
            <div className="mt-5 flex flex-wrap items-center justify-between gap-3 rounded-xl border border-border bg-card/70 px-4 py-3">
              <div className="min-w-0">
                <p className="text-[13px] font-semibold text-ink">想直接看完整效果？</p>
                <p className="mt-0.5 text-[12px] leading-relaxed text-muted-foreground">
                  一键载入示例工作区（约 10 秒），自动生成记录、陈述、目标、本周计划与复盘，可随时清空。
                </p>
              </div>
              <Button type="button" size="sm" onClick={() => void loadSample()} disabled={sampleBusy}>
                <Sparkles className="size-3.5" /> {sampleBusy ? "正在载入…" : "一键载入示例工作区"}
              </Button>
            </div>
          )}
          <ol className="mt-5 grid gap-3 md:grid-cols-3">
            {setupSteps.map((step, index) => (
              <li
                key={step.title}
                className={`rounded-xl border px-4 py-3.5 ${
                  step.done
                    ? "border-[#c9f27a]/25 bg-[#c9f27a]/[0.06]"
                    : "border-border bg-card/70"
                }`}
              >
                <div className="flex items-center gap-2">
                  <span
                    className={`grid size-5 place-items-center rounded-md font-mono text-[10px] font-bold ${
                      step.done ? "bg-[#c9f27a]/20 text-[#c9f27a]" : "bg-primary/15 text-primary"
                    }`}
                  >
                    {step.done ? <Check className="size-3" strokeWidth={2.8} /> : index + 1}
                  </span>
                  <p className="text-[13.5px] font-semibold text-ink">{step.title}</p>
                </div>
                <p className="mt-1.5 text-[12.5px] leading-relaxed text-muted-foreground">{step.body}</p>
                {!step.done && (
                  <Link
                    href={step.href}
                    className="mt-2 inline-flex items-center gap-1 text-[12.5px] font-semibold text-primary hover:underline hover:underline-offset-2"
                  >
                    {step.cta} <ArrowRight className="size-3" />
                  </Link>
                )}
              </li>
            ))}
          </ol>
        </section>
      )}

      <div className="mt-7 grid gap-5 lg:grid-cols-[minmax(0,1.65fr)_minmax(0,1fr)]">
        <div className="grid min-w-0 content-start gap-5">
          <Card>
            <CardHeader className="flex flex-row items-start justify-between gap-4">
              <div className="flex items-start gap-3">
                <span className="grid size-10 shrink-0 place-items-center rounded-xl border border-[#ff6a3d]/35 bg-[#ff6a3d]/12 text-[#ff835f]">
                  <CalendarCheck className="size-4.5" strokeWidth={1.9} />
                </span>
                <div>
                  <CardTitle>
                    <h2 className="text-[17px] font-bold tracking-[-0.02em]">本周行动</h2>
                  </CardTitle>
                  <CardDescription className="mt-1">
                    {week} 至 {shiftCalendarDay(calendar.window.week_end, -1)}
                  </CardDescription>
                </div>
              </div>
              {data ? (
                <Badge variant="accent" className="mt-1">
                  {actions.length} 项待执行
                </Badge>
              ) : null}
            </CardHeader>
            <CardContent className="pt-5">
              {!data ? (
                <div className="grid gap-3" role="status">
                  <span className="sr-only">正在读取行动和时间预算…</span>
                  {[0, 1, 2].map((item) => (
                    <Skeleton key={item} className="h-16 rounded-xl" />
                  ))}
                </div>
              ) : !actions.length && !failed.length ? (
                <div className="grid gap-4">
                  <div className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-dashed border-border bg-secondary/60 px-4 py-4">
                    <div>
                      <p className="text-[13.5px] font-semibold text-ink">本周暂时没有待执行行动</p>
                      <p className="mt-1 text-[12.5px] leading-relaxed text-muted-foreground">
                        先设好本周可用时间，再把一个目标拆成下一步。
                      </p>
                    </div>
                    <Button asChild size="sm" variant="secondary">
                      <Link href={planHref}>
                        从发展目标安排下一步 <ArrowRight className="size-3.5" />
                      </Link>
                    </Button>
                  </div>
                  <Carryover previousDay={shiftCalendarDay(week, -1)} planHref={planHref} />
                </div>
              ) : (
                <div className="grid gap-6">
                  <div>
                    <div className="flex items-center justify-between gap-3">
                      <h3 className="text-[13px] font-bold tracking-[-0.01em] text-ink">今天到期与逾期</h3>
                      <span className="font-mono text-[10px] tracking-[0.08em] text-faint uppercase">{due.length} items</span>
                    </div>
                    <ActionList items={due} empty="今天没有到期或逾期的行动。" />
                  </div>
                  <div>
                    <div className="flex items-center justify-between gap-3">
                      <h3 className="text-[13px] font-bold tracking-[-0.01em] text-ink">本周其他行动</h3>
                      <span className="font-mono text-[10px] tracking-[0.08em] text-faint uppercase">{later.length} items</span>
                    </div>
                    <ActionList items={later} empty="本周没有其他待执行行动。" />
                  </div>
                  <Carryover previousDay={shiftCalendarDay(week, -1)} planHref={planHref} />
                </div>
              )}
            </CardContent>
          </Card>

          <Card>
            <CardHeader className="flex flex-row items-center justify-between gap-4 pb-3">
              <div className="flex items-center gap-2.5">
                <span className="grid size-8 place-items-center rounded-lg bg-[#ff6a3d]/12 text-[#ff835f]">
                  <Feather className="size-4" strokeWidth={1.9} />
                </span>
                <CardTitle>
                  <h2 className="text-[15px] font-bold">最近记录</h2>
                </CardTitle>
              </div>
              <Link href="/records" className="inline-flex items-center gap-1 text-[12px] font-semibold text-primary hover:underline">
                全部记录 <ArrowRight className="size-3" />
              </Link>
            </CardHeader>
            <CardContent className="pt-0">
              {!data ? (
                <div className="grid gap-2">
                  {[0, 1].map((item) => <Skeleton key={item} className="h-12 rounded-xl" />)}
                </div>
              ) : data.records.length === 0 ? (
                <div className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-dashed border-border bg-secondary/50 px-4 py-3.5">
                  <p className="text-[12.5px] leading-relaxed text-muted-foreground">
                    还没有记录。写下今天发生的一件事，它会出现在这里，并可被认知、计划与复盘引用。
                  </p>
                  <Button asChild size="sm" variant="secondary">
                    <Link href="/capture">去写一条</Link>
                  </Button>
                </div>
              ) : (
                <ul className="grid gap-2">
                  {data.records.map((record) => (
                    <li key={record.id}>
                      <Link
                        href={`/records?record=${encodeURIComponent(record.id)}`}
                        className="flex items-start justify-between gap-3 rounded-xl border border-border bg-secondary/40 px-3.5 py-2.5 transition-colors hover:border-primary/40 hover:bg-secondary/70"
                      >
                        <span className="line-clamp-2 text-[12.5px] leading-relaxed text-ink-2">{record.body}</span>
                        <span className="shrink-0 font-mono text-[10.5px] text-faint">
                          {record.event_date ?? "日期未填"}
                        </span>
                      </Link>
                    </li>
                  ))}
                </ul>
              )}
            </CardContent>
          </Card>
        </div>

        <aside className="grid min-w-0 content-start gap-5">
          <QuickRecord today={calendar.today} onSaved={() => setRefresh((value) => value + 1)} />

          <Card>
            <CardHeader className="flex flex-row items-center justify-between gap-3 pb-3">
              <div className="flex items-center gap-2.5">
                <span className="grid size-8 place-items-center rounded-lg bg-secondary text-ink-2">
                  <Inbox className="size-4" strokeWidth={1.9} />
                </span>
                <CardTitle>
                  <h2 className="text-[15px] font-bold">待处理</h2>
                </CardTitle>
              </div>
              <Link href="/inbox" className="inline-flex items-center gap-1 text-[12px] font-semibold text-primary hover:underline">
                打开待审核列表 <ArrowRight className="size-3" />
              </Link>
            </CardHeader>
            <CardContent className="pt-0">
              <div className="grid grid-cols-2 gap-2.5">
                <div className="rounded-xl border border-border bg-secondary/50 px-3.5 py-3">
                  <p className="text-[22px] font-extrabold tracking-[-0.03em] text-ink tabular-nums">{pendingCount}</p>
                  <p className="mt-0.5 text-[11.5px] text-muted-foreground">聊天认知 / 来源复核</p>
                </div>
                <div className="rounded-xl border border-border bg-secondary/50 px-3.5 py-3">
                  <p className="text-[22px] font-extrabold tracking-[-0.03em] text-ink tabular-nums">{claimCount}</p>
                  <p className="mt-0.5 text-[11.5px] text-muted-foreground">档案候选待核对</p>
                </div>
              </div>
            </CardContent>
          </Card>

          {data && (
            <Card>
              <CardHeader className="flex flex-row items-center justify-between gap-3 pb-3">
                <div className="flex items-center gap-2.5">
                  <span className="grid size-8 place-items-center rounded-lg bg-[#c9f27a]/12 text-[#c9f27a]">
                    <Clock3 className="size-4" strokeWidth={1.9} />
                  </span>
                  <CardTitle>
                    <h2 className="text-[15px] font-bold">本周剩余时间</h2>
                  </CardTitle>
                </div>
                <Link href={weekHref} className="text-[12px] font-semibold text-primary hover:underline">
                  查看周预算
                </Link>
              </CardHeader>
              <CardContent className="pt-0">
                <p className="flex items-baseline gap-1.5 text-[26px] font-extrabold tracking-[-0.035em] text-ink tabular-nums">
                  {timeValue}
                  <span className="text-[12px] font-medium tracking-normal text-muted-foreground">{timeLabel}</span>
                </p>
                {data.ledger?.needs_replan && (
                  <InlineAlert tone="warn" role="status" className="mt-3">
                    投入和预留超过周容量，请调整本周计划。
                  </InlineAlert>
                )}
                {data.week?.day_minutes?.[calendar.today] !== undefined && (
                  <p className="mt-3 inline-flex items-center gap-1.5 rounded-full bg-secondary px-2.5 py-1 text-[11.5px] font-medium text-ink-2">
                    <Timer className="size-3.5 text-muted-foreground" /> 今天预算 {data.week.day_minutes[calendar.today]} 分钟
                  </p>
                )}
                {claims > 0 && (
                  <p className="mt-3">
                    <Link href="/profile" className="inline-flex items-center gap-1 text-[12.5px] font-semibold text-primary hover:underline">
                      {claims} 条个人资料待确认 <ArrowRight className="size-3" />
                    </Link>
                  </p>
                )}

                <div className="mt-5 border-t border-border pt-4">
                  <h3 className="flex items-center gap-1.5 text-[12px] font-bold text-ink-2">
                    <Target className="size-3.5 text-muted-foreground" /> 当前发展目标
                  </h3>
                  {goals.length ? (
                    <ul className="mt-2.5 grid gap-2">
                      {goals.map((goal) => (
                        <li key={goal.id}>
                          <Link
                            href={`/planning#goal-${goal.id}`}
                            className="flex items-center justify-between gap-2 rounded-lg px-2.5 py-2 text-[12.5px] font-medium text-ink-2 transition-colors hover:bg-secondary hover:text-ink"
                          >
                            <span className="truncate">{goal.title}</span>
                            <ArrowRight className="size-3 shrink-0 text-faint" />
                          </Link>
                        </li>
                      ))}
                    </ul>
                  ) : !failed.includes("发展目标") ? (
                    <Link href="/planning" className="mt-2 inline-flex items-center gap-1 text-[12.5px] font-semibold text-primary hover:underline">
                      建立一个目标 <ArrowRight className="size-3" />
                    </Link>
                  ) : null}
                </div>

                <Link
                  href="/review"
                  className="mt-4 flex items-center justify-between rounded-xl border border-border bg-secondary/50 px-3.5 py-3 text-[12.5px] font-semibold text-ink-2 transition-colors hover:border-[#ff6a3d]/40 hover:bg-[#ff6a3d]/10 hover:text-ink"
                >
                  回顾实际成果 <ArrowRight className="size-3.5 text-primary" />
                </Link>
              </CardContent>
            </Card>
          )}
        </aside>
      </div>
    </PageContainer>
  );
}

function Carryover({ previousDay, planHref }: { previousDay: string; planHref: string }) {
  const [carryover, setCarryover] = useState<{ title: string; href: string }[]>([]);
  const [failed, setFailed] = useState(false);
  useEffect(() => {
    const controller = new AbortController();
    void readPersonalCalendar(previousDay, controller.signal).then(async ({ window }) => {
      const week = window.week_start;
      const [plans, ordinary] = await Promise.allSettled([
        listPlans(week, controller.signal),
        readPersonalWeek(week, undefined, controller.signal),
      ]);
      if (controller.signal.aborted) return;
      setFailed(plans.status === "rejected" || ordinary.status === "rejected");
      setCarryover([
        ...(plans.status === "fulfilled" ? plans.value : []).filter((plan) => plan.status === "active")
          .flatMap((plan) => plan.actions.filter((item) => !item.completed).map((item) => ({
            title: item.title, href: `/planning?week=${week}&plan=${plan.id}&action=${item.id}#plan-${plan.id}`,
          }))),
        ...(ordinary.status === "fulfilled" ? ordinary.value.actions : []).filter((item) => !item.completed)
          .map((item) => ({ title: item.title, href: `/week?week=${week}&action=${item.id}#week-progress` })),
      ]);
    }).catch(() => { if (!controller.signal.aborted) setFailed(true); });
    return () => controller.abort();
  }, [previousDay]);

  return (
    <>
      {failed && <p role="status" className="text-[12.5px] text-muted-foreground">上周部分行动暂时无法读取。</p>}
      {carryover.length > 0 && (
        <details className="group rounded-xl border border-border bg-secondary/40 px-4 py-3">
          <summary className="cursor-pointer list-none text-[12.5px] font-semibold text-ink-2 select-none group-open:text-ink">
            上周未完成 · {carryover.length} 项
          </summary>
          <ul className="mt-3 grid gap-1.5 border-t border-border pt-3">
            {carryover.map((item) => (
              <li key={item.href}>
                <Link href={item.href} className="text-[12.5px] text-ink-2 hover:text-primary hover:underline">
                  {item.title}
                </Link>
              </li>
            ))}
          </ul>
          <Link href={planHref} className="mt-3 inline-flex items-center gap-1 text-[12.5px] font-semibold text-primary hover:underline">
            在本周规划重新安排 <ArrowRight className="size-3" />
          </Link>
        </details>
      )}
    </>
  );
}

function ActionList({ items, empty }: { items: {
  href: string; title: string; due_date: string | null; planned_minutes: number;
  goal: string; blocked: boolean; expected_outcome: string;
}[]; empty: string }) {
  if (!items.length) {
    return (
      <p className="mt-2.5 rounded-xl border border-dashed border-border bg-secondary/40 px-4 py-5 text-center text-[12.5px] text-muted-foreground">
        {empty}
      </p>
    );
  }
  return (
    <ul className="mt-2.5 grid gap-2.5">
      {items.map((item) => (
        <li
          key={item.href}
          className="group flex flex-wrap items-start justify-between gap-3 rounded-xl border border-border bg-card px-3.5 py-3 shadow-xs transition-colors hover:border-[#ff6a3d]/40"
        >
          <div className="flex min-w-0 flex-1 items-start gap-3">
            <span
              className={cn(
                "mt-0.5 grid size-5 shrink-0 place-items-center rounded-full border",
                item.blocked
                  ? "border-border bg-secondary text-faint"
                  : "border-[#ff6a3d]/35 bg-[#ff6a3d]/15 text-[#ff835f]"
              )}
            >
              {item.blocked ? <Lock className="size-2.5" /> : <span className="size-2 rounded-full bg-primary" />}
            </span>
            <div className="min-w-0">
              <strong className="block text-[13.5px] font-semibold tracking-[-0.01em] text-ink">{item.title}</strong>
              <small className="mt-1 block text-[12px] text-muted-foreground">
                {item.due_date ? `截止 ${item.due_date}` : "未指定日期"} · {item.planned_minutes} 分钟
                {item.goal && ` · ${item.goal}`}
                {item.blocked && " · 等待前置行动"}
              </small>
              {item.expected_outcome && (
                <span className="mt-1.5 block text-[12px] leading-relaxed text-ink-2">{item.expected_outcome}</span>
              )}
            </div>
          </div>
          <Button asChild variant="outline" size="sm">
            <Link href={item.href} aria-label={`记录进展 · ${item.title}`}>
              记录进展 <ArrowRight className="size-3" />
            </Link>
          </Button>
        </li>
      ))}
    </ul>
  );
}

function QuickRecord({ today, onSaved }: { today: string; onSaved?: () => void }) {
  const [body, setBody] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [saved, setSaved] = useState("");
  const request = useRef<{ body: string; key: string }>(null);
  async function save() {
    const value = body.trim();
    if (!value || busy) return;
    setBusy(true);
    setError("");
    setSaved("");
    if (request.current?.body !== value) request.current = { body: value, key: crypto.randomUUID() };
    try {
      const record = await createPersonalRecord({ body: value, event_date: today }, request.current.key);
      request.current = null;
      setBody("");
      setSaved(record.id);
      onSaved?.();
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "保存记录失败。");
    } finally {
      setBusy(false);
    }
  }
  return (
    <Card>
      <CardHeader className="flex flex-row items-center gap-2.5 pb-3">
        <span className="grid size-8 place-items-center rounded-lg bg-[#ff6a3d]/12 text-[#ff835f]">
          <Feather className="size-4" strokeWidth={1.9} />
        </span>
        <div>
          <CardTitle>
            <h2 className="text-[15px] font-bold">记录今天</h2>
          </CardTitle>
          <CardDescription className="text-[12px]">写下发生了什么，稍后再整理</CardDescription>
        </div>
      </CardHeader>
      <CardContent className="pt-0">
        <form className="grid gap-3" onSubmit={(event) => { event.preventDefault(); void save(); }}>
          <label className="grid gap-1.5 text-[12.5px] font-semibold text-ink-2">
            今天发生了什么？
            <Textarea
              value={body}
              onChange={(event) => setBody(event.target.value)}
              maxLength={10000}
              rows={4}
              required
              disabled={busy}
              placeholder="例如：今天完成了……，我注意到……"
              className="min-h-[108px] resize-y"
            />
          </label>
          <Button disabled={busy || !body.trim()} type="submit" className="w-full">
            {busy ? "保存中…" : "保存记录"}
          </Button>
        </form>
        {error && (
          <InlineAlert className="mt-3">{error}</InlineAlert>
        )}
        {saved && (
          <p role="status" className="mt-3 rounded-xl border border-[#c9f27a]/30 bg-[#c9f27a]/12 px-3.5 py-2.5 text-[12.5px] font-medium text-[#c9f27a]">
            记录已保存。{" "}
            <Link href={`/records?record=${saved}`} className="font-semibold underline underline-offset-2">
              查看原记录
            </Link>
          </p>
        )}
      </CardContent>
    </Card>
  );
}
