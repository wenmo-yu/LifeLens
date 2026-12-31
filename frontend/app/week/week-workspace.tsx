"use client";

import { useSearchParams } from "next/navigation";
import Link from "next/link";
import { CalendarCheck, RotateCcw } from "lucide-react";
import { SiteHeader } from "@/components/site-chrome";
import { EmptyState } from "@/components/ui/empty-state";
import {
  correctWeekActual, listPersonalRecords, readPersonalRecord, readPersonalWeek, saveWeekActual,
  saveWeekAdjustment, saveWeekCapacity, saveWeekPlan, withdrawWeekActual,
  type PersonalRecord, type WeekPlan,
} from "@/lib/api";
import { Suspense, useEffect, useRef, useState, type FormEvent } from "react";
import { usePersonalSessionRevision } from "@/lib/use-personal-session";
import { shiftCalendarDay, todayInZone, usePersonalCalendar } from "@/lib/personal-calendar";
import styles from "../records/records.module.css";

const timeZoneLabels: Record<string, string> = {
  "Asia/Shanghai": "北京时间",
  "Asia/Hong_Kong": "香港时间",
  "Asia/Taipei": "台北时间",
  "Asia/Tokyo": "东京时间",
  UTC: "协调世界时",
};

type DraftAction = { key: string; id: string | null; title: string; minutes: number; locked: boolean };

function errorMessage(error: unknown) {
  return error instanceof Error ? error.message : "操作失败，请重试。";
}

function minutes(value: FormDataEntryValue | null) {
  return value === null || value === "" ? null : Number(value);
}

export function WeekWorkspace() {
  const session = usePersonalSessionRevision();
  return <main className="site-page">
    <SiteHeader active="week" />
    <div className={styles.workspace}>
      <header className={styles.title}>
        <div>
          <h1>每周计划</h1>
          <p>按可用时间安排本周行动，记录真实投入，并在周末回看与调整。</p>
        </div>
      </header>
      <Suspense fallback={<p role="status">正在读取每周计划…</p>}><WeekRoute key={session} /></Suspense>
    </div>
  </main>;
}

function WeekRoute() {
  const params = useSearchParams();
  const fromWeek = params.get("week") ?? "";
  return <WeekNavigation key={fromWeek} initialDay={fromWeek} actionId={params.get("action")} />;
}

function WeekNavigation({ initialDay, actionId }: { initialDay: string; actionId: string | null }) {
  const [day, setDay] = useState(initialDay);
  const result = usePersonalCalendar(day || undefined);
  const window = result?.data?.window;
  return <>
    <div className="mb-5 flex flex-wrap items-end gap-x-5 gap-y-3 rounded-2xl border border-border bg-card px-5 py-4 shadow-sm">
      <label className="w-[190px] shrink-0 gap-1.5 text-[12px]">选择一周 <input type="date" value={day || window?.week_start || ""} className="mt-0"
        onChange={(event) => { setDay(event.target.value); }} /></label>
      {window && <div className="min-w-0 flex-1">
        <p className="text-[12.5px] font-medium text-ink-2">从 {window.week_start} 至 {shiftCalendarDay(window.week_end, -1)} · {timeZoneLabels[window.time_zone] ?? window.time_zone}</p>
        <Link href="/settings#personal-calendar" className="mt-1 inline-flex text-[12px] font-semibold text-primary hover:underline">时区与周起始设置</Link>
      </div>}
    </div>
    {result?.error && <p role="alert" className={styles.error}>{result.error}</p>}
    {!result && <p role="status">正在读取周历…</p>}
    {window && <WeekPageContent key={window.week_start} weekStart={window.week_start}
      timeZone={window.time_zone} actionId={day === initialDay ? actionId : null} onOpenNext={() => setDay(window.week_end)} />}
  </>;
}

function WeekPageContent({ weekStart, timeZone, actionId, onOpenNext }: {
  weekStart: string; timeZone: string; actionId: string | null; onOpenNext: () => void;
}) {
  const [week, setWeek] = useState<WeekPlan | null>(null);
  const [sources, setSources] = useState<PersonalRecord[]>([]);
  const [refresh, setRefresh] = useState(0);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");

  useEffect(() => {
    const controller = new AbortController();
    void Promise.all([readPersonalWeek(weekStart, undefined, controller.signal),
      listPersonalRecords(0, 50, controller.signal)]).then(([current, records]) => {
      if (controller.signal.aborted) return;
      setWeek(current);
      setSources(records);
      setError("");
    }, (failure) => {
      if (!controller.signal.aborted) setError(errorMessage(failure));
    });
    return () => controller.abort();
  }, [weekStart, refresh]);

  return <>
    <div className={styles.actions}>
      {!week && !error && <p>正在读取本周计划…</p>}
      <button className="secondary" type="button" onClick={() => setRefresh((value) => value + 1)}>重新读取</button>
    </div>
    {error && <p role="alert" className={styles.error}>{error}</p>}
    {notice && <p role="status">{notice}</p>}
    {week && <WeekForms key={week.revision + ":" + actionId} week={week} actionId={actionId} timeZone={timeZone} sources={sources} onSaved={setWeek}
      onNotice={setNotice}
      onOpenNext={onOpenNext} onRefresh={() => setRefresh((value) => value + 1)} />}
  </>;
}

function WeekForms({ week, timeZone, actionId, sources, onSaved, onNotice, onOpenNext, onRefresh }: {
  week: WeekPlan; timeZone: string; actionId: string | null; sources: PersonalRecord[]; onSaved: (week: WeekPlan) => void;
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

  async function mutate(save: () => Promise<WeekPlan>, notice: string) {
    setPending(true);
    setError("");
    onNotice("");
    try {
      const current = await save();
      if (current.week_start === monday) onSaved(current);
      lastActual.current = null;
      onNotice(notice);
    } catch (failure) {
      setError(errorMessage(failure));
    } finally {
      setPending(false);
    }
  }

  function submit(event: FormEvent<HTMLFormElement>, save: (values: FormData) => Promise<WeekPlan>, notice: string) {
    event.preventDefault();
    const values = new FormData(event.currentTarget);
    return mutate(() => save(values), notice);
  }

  function requestKey(data: unknown) {
    const serialized = JSON.stringify(data);
    if (lastActual.current?.data !== serialized) lastActual.current = { key: crypto.randomUUID(), data: serialized };
    return lastActual.current.key;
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

  const today = todayInZone(week.time_zone ?? timeZone);
  const end = shiftCalendarDay(week.week_end, -1);
  const defaultDate = today >= monday && today <= end ? today : monday;
  const days = Array.from({ length: 7 }, (_, offset) => shiftCalendarDay(monday, offset))
    .filter((day) => day < week.week_end);

  return <>
    {error && <p role="alert" className={styles.error}>{error}</p>}
    <div className={styles.columns}>
      <section className={styles.panel} aria-label="本周可用时间与目标">
        <h2>本周可用时间与目标</h2>
        {week.draft_goal && <p>从上周保存的调整草稿：{week.draft_goal}</p>}
        <form className={styles.form} onSubmit={(event) => { void submit(event, (values) => saveWeekCapacity(monday, {
          revision: week.revision, time_zone: week.time_zone ?? timeZone,
          capacity_minutes: Number(values.get("capacity")), goal: String(values.get("goal")),
          source_record_id: String(values.get("source") ?? "") || null,
          day_minutes: Object.fromEntries(days.flatMap((day) => {
            const value = values.get(`minutes-${day}`);
            return value ? [[day, Number(value)]] : [];
          })),
        }), "已保存本周可用时间与目标。"); }}>
          <label>本周可用时间（分钟）<input id="week-capacity" name="capacity" type="number" min={0} max={10080} step={1}
            placeholder="例如 300" required defaultValue={week.capacity_minutes ?? ""} disabled={pending} /></label>
          <p className={styles.muted}>按本周真实可投入的时间填写，包括通勤、休息之外能留给目标的部分。之后可随时调整。</p>
          <label>本周目标<input name="goal" required maxLength={500}
            defaultValue={week.goal ?? week.draft_goal ?? ""} disabled={pending} /></label>
          <label>来源记录（可选）<select name="source" defaultValue={week.source_record?.id ?? ""} disabled={pending}>
            <option value="">手动输入</option>
            {week.source_record && !sources.some((item) => item.id === week.source_record?.id)
              && <option value={week.source_record.id}>已关联的记录</option>}
            {sources.map((record) => <option key={record.id} value={record.id}>{record.body.slice(0, 70)}</option>)}
          </select></label>
          <details open={Object.keys(week.day_minutes ?? {}).length ? true : undefined}>
            <summary>按天分配可用时间</summary>
            <p>留空表示暂未安排，填写 0 表示当天无可用时间。实际投入可照常记录。</p>
            <div className={styles.dayBudget}>{days.map((day) => <label key={day}>
              {day} 可用分钟<input name={`minutes-${day}`} type="number" min={0} max={1440}
                defaultValue={week.day_minutes?.[day] ?? ""} disabled={pending} />
            </label>)}</div>
          </details>
          <button type="submit" disabled={pending}>保存可用时间与目标</button>
        </form>
        {week.history.length > 0 && <div className={styles.extra}>
          <label>查阅历史版本<select defaultValue="" disabled={pending}
            onChange={(event) => { void loadVersion(event.target.value); }}>
            <option value="">选择版本</option>
            {week.history.map((item) => <option key={item.revision} value={item.revision}>
              版本 {item.revision} · {item.capacity_minutes} 分钟 · {new Date(item.known_at).toLocaleString("zh-CN")}
            </option>)}
          </select></label>
          {historical && <div><p>{historical.goal} · 可用时间 {historical.capacity_minutes} 分钟</p>
            {historical.actions.map((item) => <p key={item.id}>{item.title} · 预计 {item.planned_minutes} 分钟</p>)}</div>}
        </div>}
      </section>

      <section className={styles.panel} aria-label="本周行动">
        <h2>本周行动</h2>
        {week.capacity_minutes === null ? (
          <EmptyState
            icon={CalendarCheck}
            title="先定下本周可用时间"
            description="本周可用时间是这周的投入上限。设好可用时间和目标后，才能在这里添加行动，系统也会在安排超额时提醒你。"
            steps={["在左侧填写本周可用时间", "写一句本周想推进的目标", "保存后回来添加行动，并在完成后记录真实投入"]}
            action={
              <button type="button" onClick={() => document.getElementById("week-capacity")?.focus()}>
                去填写可用时间
              </button>
            }
          />
        ) : <>
          <p>实际投入 {week.spent_minutes} 分钟 · 计划预留 {week.reserved_minutes} 分钟</p>
          {week.needs_replan
            ? <p role="alert">超出本周可用时间 {Math.abs(week.available_minutes ?? 0)} 分钟，请调整行动。</p>
            : <p>还可安排 {week.available_minutes} 分钟</p>}
          {rows.length === 0 && (
            <p className={styles.muted}>还没有行动。点击下方「添加行动」，为每个行动填写名称和预计分钟；保存后，完成时可在「实际投入」里记录。</p>
          )}
          <form className={styles.form} onSubmit={(event) => { void submit(event, () => saveWeekPlan(
            monday, week.revision, rows.map((row) => ({ id: row.id, title: row.title, planned_minutes: row.minutes })),
          ), "已保存本周行动。"); }}>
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
              <button type="submit" disabled={pending}>保存本周行动</button>
            </div>
          </form>
        </>}
      </section>

      {week.actions.length > 0 && <section id="week-progress" className={styles.panel} aria-label="实际投入">
        <h2>实际投入</h2>
        <form className={styles.form} onSubmit={(event) => { void submit(event, (values) => {
          const data = { action_id: String(values.get("action")), occurred_on: String(values.get("date")),
            actual_minutes: minutes(values.get("minutes")), outcome: String(values.get("outcome") ?? ""),
            completed: values.get("completed") === "on" };
          return saveWeekActual(monday, { ...data, revision: week.revision, request_key: requestKey(data) });
        }, "实际投入已保存。"); }}>
          <label>选择行动<select name="action" defaultValue={week.actions.find((action) => action.id === actionId)?.id
            ?? week.actions.find((action) => !action.completed)?.id}
            disabled={pending}>{week.actions.map((item) => <option key={item.id} value={item.id}>{item.title}</option>)}</select></label>
          <label>投入日期<input name="date" type="date" defaultValue={defaultDate} min={monday}
            max={end} required disabled={pending} /></label>
          <label>实际分钟（留空表示未知）<input name="minutes" type="number" min={0} max={10080} step={1} disabled={pending} /></label>
          <label>结果备注<textarea name="outcome" maxLength={2000} rows={2} disabled={pending} /></label>
          <label><input name="completed" type="checkbox" disabled={pending} /> 标记行动已完成</label>
          <button type="submit" disabled={pending}>保存实际投入</button>
        </form>
      </section>}

      <section className={styles.panel} aria-label="周复盘" style={{ gridColumn: "1 / -1" }}>
        <h2>周复盘</h2>
        {!week.logs.length ? (
          <EmptyState
            compact
            icon={RotateCcw}
            tone="lime"
            title="还没有可复盘的投入"
            description="在上方「实际投入」记录一次完成情况与实际分钟，这里会汇总本周完成项与真实投入。"
          />
        ) : <>
          <p>{week.actions.filter((item) => item.completed).length} / {week.actions.length} 项行动已完成，已知实际投入 {week.spent_minutes} 分钟。</p>
          {week.logs.some((item) => item.actual_minutes === null) && <p>有投入记录未填写分钟。</p>}
          {week.source_record && <div>
            <button type="button" className="secondary" onClick={() => { void loadSource(); }}>查看时间依据</button>
            {source && <p className={styles.content}>{source.body}</p>}
          </div>}
          <ul className={styles.list}>{week.logs.map((log) => <li key={log.revision}
            id={`week-log-${log.revision}`}>
            {log.occurred_on} · {week.actions.find((item) => item.id === log.action_id)?.title}
            {" · "}{log.actual_minutes === null ? "时长未知" : log.actual_minutes + " 分钟"}
            {log.outcome && <p className={styles.content}>{log.outcome}</p>}
            <details className={styles.extra}>
              <summary>更正这条投入</summary>
              <form className={styles.form} onSubmit={(event) => { void submit(event, (values) => {
                const data = { action_id: log.action_id, occurred_on: String(values.get("date")),
                  actual_minutes: minutes(values.get("minutes")), outcome: String(values.get("outcome") ?? ""),
                  completed: values.get("completed") === "on" };
                return correctWeekActual(monday, log.revision, { ...data, revision: week.revision,
                  request_key: requestKey([log.revision, data]) });
              }, "实际投入已更正。"); }}>
                <label>投入日期<input name="date" type="date" min={monday} max={end}
                  required defaultValue={log.occurred_on} /></label>
                <label>实际分钟<input name="minutes" type="number" min={0} max={10080}
                  defaultValue={log.actual_minutes ?? ""} /></label>
                <label>结果备注<textarea name="outcome" rows={2} maxLength={2000} defaultValue={log.outcome} /></label>
                <label><input name="completed" type="checkbox" defaultChecked={log.completed} /> 标记行动已完成</label>
                <div className={styles.actions}>
                  <button type="submit" disabled={pending}>保存更正</button>
                  <button type="button" className="secondary" disabled={pending} onClick={() => {
                    if (window.confirm("撤回这条实际投入？本周统计与复盘会重新计算。")) {
                      void mutate(() => withdrawWeekActual(monday, log.revision, week.revision,
                        requestKey(["withdraw", log.revision])), "实际投入已撤回。");
                    }
                  }}>撤回这条投入</button>
                </div>
              </form>
            </details>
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
