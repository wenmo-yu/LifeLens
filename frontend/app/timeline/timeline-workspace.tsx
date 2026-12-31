"use client";

import Link from "next/link";
import { useEffect, useState, type FormEvent } from "react";
import { CalendarRange, Milestone, SlidersHorizontal } from "lucide-react";

import { Feather, Target } from "lucide-react";

import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { EmptyState } from "@/components/ui/empty-state";
import { InlineAlert, PageContainer, PageHeader } from "@/components/page";
import { listPersonalTimeline, type PersonalTimelineItem } from "@/lib/api";
import { usePersonalSessionRevision } from "@/lib/use-personal-session";

const sources = {
  record: { name: "个人记录", href: "/records", tone: "bg-[#ff6a3d]/12 text-[#ff835f]" },
  claim: { name: "档案生效", href: "/profile", tone: "bg-[#c9f27a]/12 text-[#c9f27a]" },
  target: { name: "目标日期", href: "/planning", tone: "bg-[#f0b25c]/12 text-[#f0b25c]" },
  decision: { name: "已确认决策", href: "/planning", tone: "bg-[#8fb0ff]/12 text-[#8fb0ff]" },
  progress: { name: "实际投入", href: "/planning", tone: "bg-[#c9f27a]/12 text-[#c9f27a]" },
  week_progress: { name: "每周行动投入", href: "/week", tone: "bg-[#c9f27a]/12 text-[#c9f27a]" },
  review: { name: "周期复盘", href: "/review", tone: "bg-[#ff6a3d]/12 text-[#ff835f]" },
  career: { name: "职业经历", href: "/workspace", tone: "bg-secondary text-ink-2" },
} as const;

function sourceHref(item: PersonalTimelineItem) {
  const id = encodeURIComponent(item.source_id);
  switch (item.kind) {
    case "record": return `/records?record=${id}`;
    case "claim": return `/profile#claim-${id}`;
    case "target": return `/planning#goal-${id}`;
    case "decision": return `/planning#decision-${id}`;
    case "review": return `/review#review-${id}`;
    case "progress": return `/planning?week=${item.week}&plan=${id}#plan-${id}`;
    case "week_progress": return `/week?week=${item.week}#week-log-${id}`;
    case "career": return `/workspace#dossier-entry-${id}`;
  }
}

function sourceRefLabel(reference: string) {
  if (reference.startsWith("record:")) {
    const match = reference.match(/^record:[^:]+:(\d+)$/);
    return match ? `个人记录 · 第 ${match[1]} 版` : "个人记录";
  }
  if (reference.startsWith("manual:")) return "手动添加";
  if (reference.startsWith("chat-insight:")) return "聊天认知";
  if (reference.startsWith("claim:")) return "档案陈述";
  if (reference.startsWith("goal:")) return "目标";
  if (reference.startsWith("week:")) return "每周行动";
  if (reference.startsWith("plan:")) return "计划行动";
  if (reference.startsWith("decision:")) return "决策";
  return "支持来源";
}

function TimelineEntry({ item, last }: { item: PersonalTimelineItem; last?: boolean }) {
  const source = sources[item.kind];
  return (
    <li className="relative flex gap-4 pb-5 last:pb-0">
      <div className="relative flex w-5 shrink-0 justify-center">
        {!last ? <span aria-hidden="true" className="absolute top-5 bottom-[-20px] w-px bg-border" /> : null}
        <span className={`relative mt-0.5 grid size-5 place-items-center rounded-full ring-4 ring-[var(--bg)] ${source.tone}`}>
          <Milestone className="size-2.5" strokeWidth={2.4} />
        </span>
      </div>
      <div className="min-w-0 flex-1 rounded-2xl border border-border bg-card px-4 py-3.5 shadow-xs transition-colors hover:border-[#ff6a3d]/40">
        <div className="flex flex-wrap items-center gap-2">
          {item.day ? (
            <time dateTime={item.day} className="font-mono text-[11.5px] font-semibold tracking-[0.04em] text-ink">
              {item.day}
            </time>
          ) : null}
          <Badge variant="secondary" className="text-[10px]">{source.name}</Badge>
          {item.time_basis === "planned" ? <Badge variant="warn" className="text-[10px]">计划</Badge> : null}
        </div>
        <p className="mt-2 text-[13.5px] leading-[1.75] break-words whitespace-pre-wrap text-ink-2">
          {item.text || source.name}
        </p>
        {item.period_label && item.period_label !== item.day ? (
          <p className="mt-1.5 text-[12px] text-muted-foreground">{item.period_label}</p>
        ) : null}
        {!!item.source_refs?.length && (
          <details className="mt-2.5 rounded-xl border border-border bg-secondary/50 px-3 py-2">
            <summary className="cursor-pointer text-[12px] font-semibold text-muted-foreground select-none">
              {item.source_refs.length} 条支持来源
            </summary>
            <ul className="mt-2 grid list-disc gap-1 pl-4 text-[12px] text-muted-foreground">
              {item.source_refs.map((reference) => <li key={reference} className="break-words">{sourceRefLabel(reference)}</li>)}
            </ul>
          </details>
        )}
        <Link
          href={sourceHref(item)}
          className="mt-3 inline-flex items-center gap-1 text-[12.5px] font-semibold text-primary hover:underline hover:underline-offset-2"
        >
          打开{source.name}来源 →
        </Link>
      </div>
    </li>
  );
}

export function TimelineWorkspace() {
  return <TimelineBody key={usePersonalSessionRevision()} />;
}

function TimelineBody() {
  const [filters, setFilters] = useState(() => new URLSearchParams());
  const [after, setAfter] = useState("");
  const [attempt, setAttempt] = useState(0);
  const [cursor, setCursor] = useState<string | null>(null);
  const [items, setItems] = useState<PersonalTimelineItem[]>([]);
  const [busy, setBusy] = useState(true);
  const [error, setError] = useState("");

  useEffect(() => {
    const controller = new AbortController();
    const query = new URLSearchParams(filters);
    if (after) query.set("after", after);
    void listPersonalTimeline(query, controller.signal).then((result) => {
      if (controller.signal.aborted) return;
      setItems((current) => after ? [...current, ...result.items] : result.items);
      setCursor(result.next_cursor);
      setBusy(false);
    }, (failure) => {
      if (controller.signal.aborted) return;
      setError(failure instanceof Error ? failure.message : "时间线读取失败。");
      setBusy(false);
    });
    return () => controller.abort();
  }, [filters, after, attempt]);

  function search(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const data = new FormData(event.currentTarget);
    const query = new URLSearchParams();
    for (const field of ["kind", "start", "end"]) {
      const value = String(data.get(field) ?? "");
      if (value) query.set(field, value);
    }
    setError("");
    setBusy(true);
    setItems([]);
    setCursor(null);
    setAfter("");
    setFilters(query);
  }

  const dated = items.filter((item) => item.day);
  const undated = items.filter((item) => !item.day);

  return (
    <PageContainer>
      <PageHeader
        eyebrow="Life Timeline"
        title="人生时间线"
        description="把个人记录、档案生效、目标与投入、周期复盘和职业经历串成一条可回溯的时间线。"
      />

      <Card className="mt-7">
        <CardHeader className="pb-4">
          <CardTitle className="flex items-center gap-2 text-[14px] font-bold">
            <span className="grid size-8 place-items-center rounded-lg bg-secondary text-ink-2">
              <SlidersHorizontal className="size-4" strokeWidth={1.9} />
            </span>
            筛选时间线
          </CardTitle>
        </CardHeader>
        <CardContent>
          <form className="grid gap-3.5 md:grid-cols-[1.2fr_1fr_1fr_auto] md:items-end" onSubmit={search}>
            <label className="grid gap-1.5 text-[12.5px] font-semibold text-ink-2">
              事件类型
              <select name="kind" className="mt-0">
                <option value="">全部</option>
                {Object.entries(sources).map(([key, source]) =>
                  <option key={key} value={key}>{source.name}</option>)}
              </select>
            </label>
            <label className="grid gap-1.5 text-[12.5px] font-semibold text-ink-2">
              从
              <input type="date" name="start" className="mt-0" />
            </label>
            <label className="grid gap-1.5 text-[12.5px] font-semibold text-ink-2">
              到
              <input type="date" name="end" className="mt-0" />
            </label>
            <Button type="submit" className="h-10">
              <CalendarRange className="size-4" /> 筛选时间线
            </Button>
          </form>
        </CardContent>
      </Card>

      <div className="mt-6">
        {error && <InlineAlert>{error}</InlineAlert>}
        {busy && <p role="status" className="py-8 text-center text-[13px] text-muted-foreground">读取时间线…</p>}
        {!busy && !error && items.length === 0 && (
          <EmptyState
            icon={Milestone}
            title="这个范围还没有事件"
            description="个人记录、档案生效、目标日期与实际投入都会自动串进时间线。先留下第一条记录，之后就能按时间回看。"
            steps={[
              "在个人记录写下今天发生的一件事",
              "设定目标日期或安排一条本周行动",
              "回到这里按时间或类型筛选回看",
            ]}
            action={
              <Button asChild size="sm">
                <Link href="/records?new=1">
                  <Feather className="size-3.5" /> 写一条记录
                </Link>
              </Button>
            }
            secondaryAction={
              <Button asChild size="sm" variant="secondary">
                <Link href="/planning">
                  <Target className="size-3.5" /> 定一个目标
                </Link>
              </Button>
            }
          />
        )}
        {dated.length > 0 && (
          <ol className="rounded-2xl border border-border bg-card px-4 py-5 shadow-sm sm:px-6 sm:py-6">
            {dated.map((item, index) => (
              <TimelineEntry key={`${item.kind}:${item.id}`} item={item} last={index === dated.length - 1 && undated.length === 0} />
            ))}
          </ol>
        )}
        {undated.length > 0 && (
          <section aria-labelledby="unknown-timeline-dates" className="mt-7">
            <h2 id="unknown-timeline-dates" className="text-[17px] font-bold tracking-[-0.02em]">日期未填写</h2>
            <p className="mt-1 text-[12.5px] text-muted-foreground">这些记录还没有确定日期，可以回到来源补充。</p>
            <ol className="mt-4 rounded-2xl border border-border bg-card px-4 py-5 shadow-sm sm:px-6">
              {undated.map((item, index) => (
                <TimelineEntry key={`${item.kind}:${item.id}`} item={item} last={index === undated.length - 1} />
              ))}
            </ol>
          </section>
        )}
        {cursor && (
          <div className="mt-6 flex justify-center">
            <Button
              type="button"
              variant="secondary"
              disabled={busy}
              onClick={() => {
                setError("");
                setBusy(true);
                setAfter(cursor);
                setAttempt((value) => value + 1);
              }}
            >
              加载更多
            </Button>
          </div>
        )}
      </div>
    </PageContainer>
  );
}
