"use client";

import Link from "next/link";
import { useEffect, useState, type FormEvent } from "react";
import { SiteHeader } from "@/components/site-chrome";
import { listPersonalTimeline, type PersonalTimelineItem } from "@/lib/api";
import { usePersonalSessionRevision } from "@/lib/use-personal-session";
import styles from "../records/records.module.css";

const sources = {
  record: { name: "个人记录", href: "/records" },
  claim: { name: "档案生效", href: "/profile" },
  target: { name: "目标日期", href: "/planning" },
  decision: { name: "已确认决策", href: "/planning" },
  progress: { name: "实际投入", href: "/planning" },
  week_progress: { name: "每周行动投入", href: "/week" },
  review: { name: "周期复盘", href: "/review" },
  career: { name: "职业经历", href: "/workspace" },
};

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

function TimelineEntry({ item }: { item: PersonalTimelineItem }) {
  const source = sources[item.kind];
  return <li className={styles.extra}>
    <strong>{item.day && <time dateTime={item.day}>{item.day} · </time>}{source.name}
      {item.time_basis === "planned" && " · 计划"}</strong>
    <p className={styles.content}>{item.text || source.name}</p>
    {item.period_label && item.period_label !== item.day && <p>{item.period_label}</p>}
    {!!item.source_refs?.length && <details>
      <summary>{item.source_refs.length} 条支持来源</summary>
      <ul>{item.source_refs.map((reference) => <li key={reference}>{reference}</li>)}</ul>
    </details>}
    <Link href={sourceHref(item)}>打开{source.name}来源</Link>
  </li>;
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

  return <main className="site-page">
    <SiteHeader active="timeline" />
    <div className={styles.workspace}>
      <h1>人生时间线</h1>
      <section className={styles.panel}>
        <form className={styles.form} onSubmit={search}>
          <label>事件类型<select name="kind">
            <option value="">全部</option>
            {Object.entries(sources).map(([key, source]) =>
              <option key={key} value={key}>{source.name}</option>)}
          </select></label>
          <label>从<input type="date" name="start" /></label>
          <label>到<input type="date" name="end" /></label>
          <button type="submit">筛选时间线</button>
        </form>
        {error && <p role="alert">{error}</p>}
        {busy && <p role="status">读取时间线…</p>}
        {!busy && !error && items.length === 0 && <p>这个范围还没有事件。</p>}
        {items.some((item) => item.day) && <ul className={styles.list}>{items
          .filter((item) => item.day).map((item) =>
            <TimelineEntry key={`${item.kind}:${item.id}`} item={item} />)}</ul>}
        {items.some((item) => !item.day) && <section aria-labelledby="unknown-timeline-dates">
          <h2 id="unknown-timeline-dates">日期未填写</h2>
          <ul className={styles.list}>{items.filter((item) => !item.day).map((item) =>
            <TimelineEntry key={`${item.kind}:${item.id}`} item={item} />)}</ul>
        </section>}
        {cursor && <button type="button" className="secondary" disabled={busy} onClick={() => {
          setError("");
          setBusy(true);
          setAfter(cursor);
          setAttempt((value) => value + 1);
        }}>加载更多</button>}
      </section>
    </div>
  </main>;
}
