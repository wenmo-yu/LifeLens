"use client";

import Link from "next/link";
import { useEffect, useRef, useState } from "react";
import {
  ArrowRight,
  CalendarCheck,
  Clock3,
  Feather,
  Inbox,
  Lock,
  RefreshCw,
  Sparkles,
  Target,
  Timer,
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
  createPersonalRecord,
  getPersonalWorkspaceSession,
  listGoals,
  listPlans,
  listProfileClaims,
  readLedger,
  readPersonalCalendar,
  readPersonalWeek,
  type PersonalCalendar,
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
        <Card className="relative mt-8 max-w-2xl overflow-hidden p-8">
          <div
            aria-hidden="true"
            className="pointer-events-none absolute -top-24 -right-16 size-64 rounded-full bg-[radial-gradient(circle,rgba(224,113,63,.18),transparent_65%)]"
          />
          <span className="grid size-12 place-items-center rounded-2xl border border-[#edc5b1] bg-gradient-to-br from-[#fbeae1] to-[#fff7f1] text-[#b9451d] shadow-xs">
            <Sparkles className="size-5" strokeWidth={1.9} />
          </span>
          <h2 className="mt-5 text-[22px] font-bold tracking-[-0.025em]">
            {state === "error" ? "无法连接个人工作区" : "开始使用个人工作区"}
          </h2>
          <p className="mt-2 max-w-md text-[13.5px] leading-relaxed text-muted-foreground">
            连接账户后，可以记录经历、安排本周行动，并回看成长进展。
          </p>
          <div className="mt-6 flex flex-wrap gap-2.5">
            <Button asChild>
              <Link href="/workspace">
                连接账户 <ArrowRight className="size-4" />
              </Link>
            </Button>
            <Button asChild variant="secondary">
              <Link href="/demo">查看案例</Link>
            </Button>
          </div>
        </Card>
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

  useEffect(() => {
    const controller = new AbortController();
    void Promise.allSettled([
      readLedger(week),
      listPlans(week, controller.signal),
      readPersonalWeek(week, undefined, controller.signal),
      listGoals(controller.signal),
      listProfileClaims(),
    ]).then(([ledger, plans, current, goals, claims]) => {
      if (!controller.signal.aborted) {
        setData({
          ledger: ledger.status === "fulfilled" ? ledger.value : null,
          plans: plans.status === "fulfilled" ? plans.value : [],
          week: current.status === "fulfilled" ? current.value : null,
          goals: goals.status === "fulfilled" ? goals.value : [],
          claims: claims.status === "fulfilled" ? claims.value : [],
        });
        const labels = ["周预算", "多目标行动", "普通周行动", "发展目标", "待核对资料"];
        setFailed([ledger, plans, current, goals, claims].flatMap(
          (result, index) => result.status === "rejected" ? [labels[index]] : [],
        ));
      }
    });
    void inboxCounts(controller.signal).then((value) => {
      if (!controller.signal.aborted) setInbox(value.by_type);
    }, () => undefined);
    return () => controller.abort();
  }, [week, refresh]);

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

      <div className="mt-7 grid gap-5 lg:grid-cols-[minmax(0,1.65fr)_minmax(0,1fr)]">
        <div className="min-w-0">
          <Card>
            <CardHeader className="flex flex-row items-start justify-between gap-4">
              <div className="flex items-start gap-3">
                <span className="grid size-10 shrink-0 place-items-center rounded-xl border border-[#edc5b1] bg-gradient-to-br from-[#fbeae1] to-[#fff7f1] text-[#b9451d]">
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
                    {!actions.length && !failed.length && (
                      <div className="mt-4 flex flex-wrap items-center justify-between gap-3 rounded-xl border border-dashed border-border bg-secondary/60 px-4 py-3.5">
                        <p className="text-[13px] text-muted-foreground">本周还没有待执行行动，从一个发展目标开始拆解下一步。</p>
                        <Button asChild size="sm" variant="secondary">
                          <Link href={planHref}>
                            从发展目标安排下一步 <ArrowRight className="size-3.5" />
                          </Link>
                        </Button>
                      </div>
                    )}
                  </div>
                  <Carryover previousDay={shiftCalendarDay(week, -1)} planHref={planHref} />
                </div>
              )}
            </CardContent>
          </Card>
        </div>

        <aside className="grid min-w-0 content-start gap-5">
          <QuickRecord today={calendar.today} />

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
                  <span className="grid size-8 place-items-center rounded-lg bg-[#e2efea] text-[#1f5c4e]">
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
                  className="mt-4 flex items-center justify-between rounded-xl border border-border bg-secondary/50 px-3.5 py-3 text-[12.5px] font-semibold text-ink-2 transition-colors hover:border-[#d8b9a5] hover:bg-[#fbeae1]/50 hover:text-ink"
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
          className="group flex flex-wrap items-start justify-between gap-3 rounded-xl border border-border bg-card px-3.5 py-3 shadow-xs transition-colors hover:border-[#d8b9a5]"
        >
          <div className="flex min-w-0 flex-1 items-start gap-3">
            <span
              className={cn(
                "mt-0.5 grid size-5 shrink-0 place-items-center rounded-full border",
                item.blocked
                  ? "border-border bg-secondary text-faint"
                  : "border-[#edc5b1] bg-[#fbeae1] text-primary"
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

function QuickRecord({ today }: { today: string }) {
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
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "保存记录失败。");
    } finally {
      setBusy(false);
    }
  }
  return (
    <Card>
      <CardHeader className="flex flex-row items-center gap-2.5 pb-3">
        <span className="grid size-8 place-items-center rounded-lg bg-[#fbeae1] text-[#b9451d]">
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
          <p role="status" className="mt-3 rounded-xl border border-[#b9dccf] bg-[#e2f2ec] px-3.5 py-2.5 text-[12.5px] font-medium text-[#1c6653]">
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
