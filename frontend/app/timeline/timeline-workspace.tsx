"use client";

import Link from "next/link";
import { useEffect, useState, type FormEvent } from "react";
import { SiteHeader } from "@/components/site-chrome";
import { listPersonalTimeline, type PersonalTimelineItem } from "@/lib/api";
import styles from "../records/records.module.css";

const sources = {
  record: { name: "个人记录", href: "/records" },
  claim: { name: "档案生效", href: "/profile" },
  target: { name: "计划日期", href: "/planning" },
  progress: { name: "实际投入", href: "/planning" },
  review: { name: "周期复盘", href: "/review" },
};

export function TimelineWorkspace() {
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
        <ul className={styles.list}>{items.map((item) => {
          const source = sources[item.kind];
          return <li key={`${item.kind}:${item.id}`}>
            <strong>{item.day ?? "日期未知"} · {source.name}</strong>
            <p className={styles.content}>{item.text || source.name}</p>
            <Link href={source.href}>查看来源模块</Link>
          </li>;
        })}</ul>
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
