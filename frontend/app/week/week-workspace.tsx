"use client";

import { useSearchParams } from "next/navigation";
import { SiteHeader } from "@/components/site-chrome";
import {
  listPersonalRecords, readPersonalRecord, readPersonalWeek, saveWeekActual, saveWeekAdjustment,
  saveWeekCapacity, saveWeekPlan, type PersonalRecord, type WeekPlan,
} from "@/lib/api";
import { Suspense, useEffect, useRef, useState, type FormEvent } from "react";
import styles from "../records/records.module.css";

type DraftAction = { key: string; id: string | null; title: string; minutes: number; locked: boolean };

function localDay() {
  const date = new Date();
  return [date.getFullYear(), date.getMonth() + 1, date.getDate()]
    .map((part) => String(part).padStart(2, "0")).join("-");
}

function shiftDay(day: string, offset: number) {
  const date = new Date(day + "T12:00:00Z");
  date.setUTCDate(date.getUTCDate() + offset);
  return date.toISOString().slice(0, 10);
}

function mondayOf(day: string) {
  const weekday = new Date(day + "T12:00:00Z").getUTCDay();
  return shiftDay(day, -((weekday + 6) % 7));
}

function errorMessage(error: unknown) {
  return error instanceof Error ? error.message : "操作失败，请重试。";
}

function minutes(value: FormDataEntryValue | null) {
  return value === null || value === "" ? null : Number(value);
}

export function WeekWorkspace() {
  return <main className="site-page">
    <SiteHeader active="week" />
    <div className={styles.workspace}>
      <header className={styles.title}><h1>每周计划</h1></header>
      <Suspense fallback={<p role="status">正在读取每周计划…</p>}><WeekRoute /></Suspense>
    </div>
  </main>;
}

function WeekRoute() {
  const fromWeek = useSearchParams().get("week") ?? "";
  const date = new Date(`${fromWeek}T12:00:00Z`);
  const monday = /^\d{4}-\d{2}-\d{2}$/.test(fromWeek) && Number.isFinite(date.getTime())
    ? mondayOf(fromWeek) : mondayOf(localDay());
  return <WeekNavigation key={monday} initialWeek={monday} />;
}

function WeekNavigation({ initialWeek }: { initialWeek: string }) {
  const [monday, setMonday] = useState(initialWeek);
  return <>
    <label>选择一周 <input type="date" value={monday} onChange={(event) => {
      if (event.target.value) setMonday(mondayOf(event.target.value));
    }} /></label>
    <p>从 {monday} 至 {shiftDay(monday, 6)}</p>
    <WeekPageContent key={monday} monday={monday} onOpenNext={() => setMonday(shiftDay(monday, 7))} />
  </>;
}

function WeekPageContent({ monday, onOpenNext }: { monday: string; onOpenNext: () => void }) {
  const [week, setWeek] = useState<WeekPlan | null>(null);
  const [sources, setSources] = useState<PersonalRecord[]>([]);
  const [refresh, setRefresh] = useState(0);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");

  useEffect(() => {
    const controller = new AbortController();
    void Promise.all([readPersonalWeek(monday, undefined, controller.signal),
      listPersonalRecords(0, 50, controller.signal)]).then(([current, records]) => {
      if (controller.signal.aborted) return;
      setWeek(current);
      setSources(records);
      setError("");
    }, (failure) => {
      if (!controller.signal.aborted) setError(errorMessage(failure));
    });
    return () => controller.abort();
  }, [monday, refresh]);

  return <>
    <div className={styles.actions}>
      {!week && !error && <p>正在读取本周计划…</p>}
      <button className="secondary" type="button" onClick={() => setRefresh((value) => value + 1)}>重新读取</button>
    </div>
    {error && <p role="alert" className={styles.error}>{error}</p>}
    {notice && <p role="status">{notice}</p>}
    {week && <WeekForms key={week.revision} week={week} sources={sources} onSaved={setWeek}
      onNotice={setNotice}
      onOpenNext={onOpenNext} onRefresh={() => setRefresh((value) => value + 1)} />}
  </>;
}

function WeekForms({ week, sources, onSaved, onNotice, onOpenNext, onRefresh }: {
  week: WeekPlan; sources: PersonalRecord[]; onSaved: (week: WeekPlan) => void;
  onNotice: (message: string) => void; onOpenNext: () => void; onRefresh: () => void;
}) {
  const monday = week.week_start;
  const [rows, setRows] = useState<DraftAction[]>(() => week.actions.map((action) => ({
    key: action.id, id: action.id, title: action.title, minutes: action.planned_minutes, locked: action.completed,
  })));
  const [historical, setHistorical] = useState<WeekPlan | null>(null);
  const [source, setSource] = useState<PersonalRecord | null>(null);
  const [pending, setPending] = useState(false);
  const [error, setError] = useState("");
  const sourceRequest = useRef<AbortController | null>(null);
  const lastActual = useRef<{ key: string; data: string } | null>(null);

  useEffect(() => {
    const channel = new BroadcastChannel("lifelens-personal-records");
    channel.onmessage = () => {
      sourceRequest.current?.abort();
      setSource(null);
      onRefresh();
    };
    return () => { channel.close(); sourceRequest.current?.abort(); };
  }, [onRefresh]);

  async function submit(event: FormEvent<HTMLFormElement>, save: (values: FormData) => Promise<WeekPlan>, notice: string) {
    event.preventDefault();
    setPending(true);
    setError("");
    onNotice("");
    try {
      const current = await save(new FormData(event.currentTarget));
      if (current.week_start === monday) onSaved(current);
      onNotice(notice);
    } catch (failure) {
      setError(errorMessage(failure));
    } finally {
      setPending(false);
    }
  }

  async function loadSource() {
    if (!week.source_record) return;
    setSource(null);
    setError("");
    sourceRequest.current?.abort();
    const controller = new AbortController();
    sourceRequest.current = controller;
    try {
      const record = await readPersonalRecord(week.source_record.id, week.source_record.revision, controller.signal);
      if (!controller.signal.aborted) setSource(record);
    } catch (failure) {
      if (!controller.signal.aborted) setError(errorMessage(failure));
    }
  }

  async function loadVersion(version: string) {
    setHistorical(null);
    if (!version) return;
    setError("");
    try {
      setHistorical(await readPersonalWeek(monday, Number(version)));
    } catch (failure) {
      setError(errorMessage(failure));
    }
  }

  const today = localDay();
  const end = shiftDay(monday, 6);
  const defaultDate = today >= monday && today <= end ? today : monday;

  return <>
    {error && <p role="alert" className={styles.error}>{error}</p>}
    <div className={styles.columns}>
      <section className={styles.panel} aria-label="本周容量和目标">
        <h2>本周容量和目标</h2>
        {week.draft_goal && <p>从上周保存的调整草稿：{week.draft_goal}</p>}
        <form className={styles.form} onSubmit={(event) => { void submit(event, (values) => saveWeekCapacity(monday, {
          revision: week.revision, time_zone: week.time_zone ?? Intl.DateTimeFormat().resolvedOptions().timeZone,
          capacity_minutes: Number(values.get("capacity")), goal: String(values.get("goal")),
          source_record_id: String(values.get("source") ?? "") || null,
        }), "已保存本周容量和目标。"); }}>
          <label>周可用分钟<input name="capacity" type="number" min={0} max={10080} step={1}
            required defaultValue={week.capacity_minutes ?? ""} disabled={pending} /></label>
          <label>本周目标<input name="goal" required maxLength={500}
            defaultValue={week.goal ?? week.draft_goal ?? ""} disabled={pending} /></label>
          <label>来源记录（可选）<select name="source" defaultValue={week.source_record?.id ?? ""} disabled={pending}>
            <option value="">手动输入</option>
            {week.source_record && !sources.some((item) => item.id === week.source_record?.id)
              && <option value={week.source_record.id}>已关联的记录</option>}
            {sources.map((record) => <option key={record.id} value={record.id}>{record.body.slice(0, 70)}</option>)}
          </select></label>
          <button type="submit" disabled={pending}>保存容量和目标</button>
        </form>
        {week.history.length > 0 && <div className={styles.extra}>
          <label>查阅历史版本<select defaultValue="" disabled={pending}
            onChange={(event) => { void loadVersion(event.target.value); }}>
            <option value="">选择版本</option>
            {week.history.map((item) => <option key={item.revision} value={item.revision}>
              版本 {item.revision} · {item.capacity_minutes} 分钟 · {new Date(item.known_at).toLocaleString("zh-CN")}
            </option>)}
          </select></label>
          {historical && <div><p>{historical.goal} · 容量 {historical.capacity_minutes} 分钟</p>
            {historical.actions.map((item) => <p key={item.id}>{item.title} · 预计 {item.planned_minutes} 分钟</p>)}</div>}
        </div>}
      </section>

      <section className={styles.panel} aria-label="本周行动">
        <h2>本周行动</h2>
        {week.capacity_minutes === null ? <p>保存本周容量和目标后可添加行动。</p> : <>
          <p>实际投入 {week.spent_minutes} 分钟 · 未完成预留 {week.reserved_minutes} 分钟</p>
          {week.needs_replan
            ? <p role="alert">超出本周容量 {Math.abs(week.available_minutes ?? 0)} 分钟，请调整行动。</p>
            : <p>可新增 {week.available_minutes} 分钟</p>}
          <form className={styles.form} onSubmit={(event) => { void submit(event, () => saveWeekPlan(
            monday, week.revision, rows.map((row) => ({ id: row.id, title: row.title, planned_minutes: row.minutes })),
          ), "已保存本周计划。"); }}>
            {rows.map((row, index) => <fieldset key={row.key} className={styles.extra}>
              <legend>行动 {index + 1}</legend>
              <label>行动名称<input value={row.title} disabled={pending || row.locked} required maxLength={500}
                onChange={(event) => setRows(rows.map((entry) => entry.key === row.key ? { ...entry, title: event.target.value } : entry))} /></label>
              <label>预计分钟<input type="number" min={0} max={10080} step={1} value={row.minutes}
                disabled={pending || row.locked} required onChange={(event) => setRows(rows.map((entry) => entry.key === row.key
                  ? { ...entry, minutes: event.target.valueAsNumber || 0 } : entry))} /></label>
              {row.locked ? <p>已完成</p> : <button className="secondary" type="button"
                disabled={pending || week.logs.some((log) => log.action_id === row.id)}
                onClick={() => setRows(rows.filter((entry) => entry.key !== row.key))}>移除行动</button>}
            </fieldset>)}
            <div className={styles.actions}>
              <button type="button" className="secondary" disabled={pending || rows.length >= 50}
                onClick={() => setRows([...rows, { key: crypto.randomUUID(), id: null, title: "", minutes: 0, locked: false }])}>添加行动</button>
              <button type="submit" disabled={pending}>保存本周计划</button>
            </div>
          </form>
        </>}
      </section>

      {week.actions.length > 0 && <section className={styles.panel} aria-label="实际投入">
        <h2>实际投入</h2>
        <form className={styles.form} onSubmit={(event) => { void submit(event, (values) => {
          const data = { action_id: String(values.get("action")), occurred_on: String(values.get("date")),
            actual_minutes: minutes(values.get("minutes")), outcome: String(values.get("outcome") ?? ""),
            completed: values.get("completed") === "on" };
          const serialized = JSON.stringify(data);
          if (lastActual.current?.data !== serialized) lastActual.current = { key: crypto.randomUUID(), data: serialized };
          return saveWeekActual(monday, { ...data, revision: week.revision, request_key: lastActual.current.key });
        }, "实际投入已保存。"); }}>
          <label>选择行动<select name="action" defaultValue={week.actions.find((action) => !action.completed)?.id}
            disabled={pending}>{week.actions.map((item) => <option key={item.id} value={item.id}>{item.title}</option>)}</select></label>
          <label>投入日期<input name="date" type="date" defaultValue={defaultDate} min={monday}
            max={end} required disabled={pending} /></label>
          <label>实际分钟（留空表示未知）<input name="minutes" type="number" min={0} max={10080} step={1} disabled={pending} /></label>
          <label>结果备注<textarea name="outcome" maxLength={2000} rows={2} disabled={pending} /></label>
          <label><input name="completed" type="checkbox" disabled={pending} /> 标记行动已完成</label>
          <button type="submit" disabled={pending}>保存实际投入</button>
        </form>
      </section>}

      <section className={styles.panel} aria-label="周复盘">
        <h2>周复盘</h2>
        {!week.logs.length ? <p>记录实际投入后可查看复盘。</p> : <>
          <p>{week.actions.filter((item) => item.completed).length} / {week.actions.length} 项行动已完成，已知实际投入 {week.spent_minutes} 分钟。</p>
          {week.logs.some((item) => item.actual_minutes === null) && <p>有投入记录未填写分钟。</p>}
          {week.source_record && <div>
            <button type="button" className="secondary" onClick={() => { void loadSource(); }}>查看容量依据</button>
            {source && <p className={styles.content}>{source.body}</p>}
          </div>}
          <ul className={styles.list}>{week.logs.map((log) => <li key={log.revision}
            id={`week-log-${log.revision}`}>
            {log.occurred_on} · {week.actions.find((item) => item.id === log.action_id)?.title}
            {" · "}{log.actual_minutes === null ? "时长未知" : log.actual_minutes + " 分钟"}
            {log.outcome && <p className={styles.content}>{log.outcome}</p>}
          </li>)}</ul>
          <form className={styles.form} onSubmit={(event) => { void submit(event, (values) => saveWeekAdjustment(
            monday, week.revision, String(values.get("nextGoal")),
          ), "已保存到下周草稿。"); }}>
            <label>下周调整<input name="nextGoal" required maxLength={500} disabled={pending} /></label>
            <div className={styles.actions}><button type="submit" disabled={pending}>保存下周调整</button>
              <button type="button" className="secondary" disabled={pending} onClick={onOpenNext}>查看下周</button></div>
          </form>
        </>}
      </section>
    </div>
  </>;
}
