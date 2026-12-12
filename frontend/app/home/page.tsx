"use client";

import Link from "next/link";
import { useEffect, useRef, useState } from "react";
import { SiteHeader } from "@/components/site-chrome";
import {
  createPersonalRecord, getPersonalWorkspaceSession, listGoals, listPlans, listProfileClaims,
  readLedger, readPersonalCalendar, readPersonalWeek, type PersonalCalendar,
} from "@/lib/api";
import { inboxCounts } from "@/lib/chat-archive";
import { shiftCalendarDay, usePersonalCalendar } from "@/lib/personal-calendar";
import { usePersonalSessionRevision } from "@/lib/use-personal-session";
import styles from "../records/records.module.css";
import layout from "./home.module.css";

type HomeData = {
  ledger: Awaited<ReturnType<typeof readLedger>> | null;
  plans: Awaited<ReturnType<typeof listPlans>>;
  week: Awaited<ReturnType<typeof readPersonalWeek>> | null;
  goals: Awaited<ReturnType<typeof listGoals>>;
  claims: Awaited<ReturnType<typeof listProfileClaims>>;
};

export default function PersonalHome() {
  const revision = usePersonalSessionRevision();
  return <main className="site-page">
    <SiteHeader active="today" />
    <div className={styles.workspace}>
      <header className={styles.title}><h1>我的主页</h1></header>
      <HomeSession key={revision} />
    </div>
  </main>;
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
  if (state === "loading") return <p role="status">正在确认账户…</p>;
  return <section className={styles.panel}>
    <h2>{state === "error" ? "无法连接个人工作区" : "开始使用个人工作区"}</h2>
    <p>连接账户后，可以记录经历、安排本周行动，并回看成长进展。</p>
    <div className={styles.actions}><Link href="/workspace">连接账户</Link><Link href="/demo">查看案例</Link></div>
  </section>;
}

function Today() {
  const result = usePersonalCalendar();
  if (result?.error) return <p role="alert" className={styles.error}>{result.error}</p>;
  if (!result?.data) return <p role="status">正在读取周历…</p>;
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
      readLedger(week), listPlans(week, controller.signal), readPersonalWeek(week, undefined, controller.signal),
      listGoals(controller.signal), listProfileClaims(),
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
        ...action, goal: action.goal_ids.map((id) => data.goals.find((goal) => goal.id === id)?.title)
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

  return <>
    <div className={layout.toolbar}>
      <p>{calendar.today} · {calendar.window.time_zone}</p>
      <Link href="/agent">问个人助手</Link>
      <Link href={weekHref}>安排本周</Link>
    </div>
    <div className={layout.dashboard}>
      <section className={styles.panel}>
        <h2>本周行动</h2>
        {!data && <p role="status">正在读取行动和时间预算…</p>}
        {failed.length > 0 && <p role="alert">暂时无法读取{failed.join("、")}。 <button type="button" className="secondary"
          onClick={() => setRefresh((value) => value + 1)}>重试</button></p>}
        {data && <>
          <p>{week} 至 {shiftCalendarDay(calendar.window.week_end, -1)}</p>
          <h3>今天到期与逾期</h3>
          <ActionList items={due} empty="今天没有到期或逾期的行动。" />
          <h3>本周其他行动</h3>
          <ActionList items={later} empty="本周没有其他待执行行动。" />
          {!actions.length && !failed.length && <Link href={planHref}>从发展目标安排下一步</Link>}
        </>}
        <Carryover previousDay={shiftCalendarDay(week, -1)} planHref={planHref} />
      </section>
      <div className={layout.aside}>
        <QuickRecord today={calendar.today} />
        <section className={styles.panel}>
          <h2>待处理</h2>
          <p>聊天认知 {(inbox.chat_insight ?? 0) + (inbox.source_review ?? 0)} 项 · 档案候选 {inbox.profile_claim ?? 0} 项</p>
          <Link href="/inbox">打开待审核列表</Link>
        </section>
        {data && <section className={styles.panel}>
          <h2>本周剩余时间</h2>
          <p>{!data.ledger ? "周预算暂不可用" : data.ledger.available_minutes === null ? "尚未设置周容量" : `${data.ledger.available_minutes} 分钟可安排`}</p>
          {data.ledger?.needs_replan && <p role="status">投入和预留超过周容量，请调整本周计划。</p>}
          {data.week?.day_minutes?.[calendar.today] !== undefined &&
            <p>今天预算 {data.week?.day_minutes?.[calendar.today]} 分钟</p>}
          <Link href={weekHref}>查看周预算</Link>
          {claims > 0 && <p><Link href="/profile">{claims} 条个人资料待确认</Link></p>}
          <h3>当前发展目标</h3>
          {goals.length ? <ul className={styles.list}>{goals.map((goal) => <li key={goal.id}>
            <Link href={`/planning#goal-${goal.id}`}>{goal.title}</Link>
          </li>)}</ul> : !failed.includes("发展目标") && <Link href="/planning">建立一个目标</Link>}
          <p><Link href="/review">回顾实际成果</Link></p>
        </section>}
      </div>
    </div>
  </>;
}

function Carryover({ previousDay, planHref }: { previousDay: string; planHref: string }) {
  const [carryover, setCarryover] = useState<{ title: string; href: string }[]>([]);
  const [failed, setFailed] = useState(false);
  useEffect(() => {
    const controller = new AbortController();
    void readPersonalCalendar(previousDay, controller.signal).then(async ({ window }) => {
      const week = window.week_start;
      const [plans, ordinary] = await Promise.allSettled([
        listPlans(week, controller.signal), readPersonalWeek(week, undefined, controller.signal),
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

  return <>
    {failed && <p role="status">上周部分行动暂时无法读取。</p>}
    {carryover.length > 0 && <details className={styles.extra}>
      <summary>上周未完成 · {carryover.length} 项</summary>
      <ul>{carryover.map((item) => <li key={item.href}><Link href={item.href}>{item.title}</Link></li>)}</ul>
      <Link href={planHref}>在本周规划重新安排</Link>
    </details>}
  </>;
}

function ActionList({ items, empty }: { items: {
  href: string; title: string; due_date: string | null; planned_minutes: number;
  goal: string; blocked: boolean; expected_outcome: string;
}[]; empty: string }) {
  if (!items.length) return <p>{empty}</p>;
  return <ul className={layout.actions}>{items.map((item) => <li key={item.href}>
    <strong>{item.title}</strong>
    <small>{item.due_date ? `截止 ${item.due_date}` : "未指定日期"} · {item.planned_minutes} 分钟
      {item.goal && ` · ${item.goal}`}{item.blocked && " · 等待前置行动"}</small>
    {item.expected_outcome && <span>{item.expected_outcome}</span>}
    <Link href={item.href} aria-label={`记录进展 · ${item.title}`}>记录进展</Link>
  </li>)}</ul>;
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
  return <section className={styles.panel}>
    <h2>记录今天</h2>
    <form className={styles.form} onSubmit={(event) => { event.preventDefault(); void save(); }}>
      <label>今天发生了什么？<textarea value={body} onChange={(event) => setBody(event.target.value)}
        maxLength={10000} rows={3} required disabled={busy} /></label>
      <button disabled={busy || !body.trim()} type="submit">保存记录</button>
    </form>
    {error && <p role="alert" className={styles.error}>{error}</p>}
    {saved && <p role="status">记录已保存。 <Link href={`/records?record=${saved}`}>查看原记录</Link></p>}
  </section>;
}
