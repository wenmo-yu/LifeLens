"use client";

import Link from "next/link";
import { useEffect, useState, type FormEvent } from "react";
import { PersonalModelTask, usePersonalModelCapability } from "@/components/personal-model-task";
import { usePersonalSessionRevision } from "@/lib/use-personal-session";
import {
  listGoals, listPersonalRecords,
  type PersonalBrief, type PersonalGoal, type PersonalModelSelection, type PersonalRecord,
} from "@/lib/api";
import styles from "../records/records.module.css";

function monday(date: Date) {
  const value = new Date(Date.UTC(date.getFullYear(), date.getMonth(), date.getDate()));
  value.setUTCDate(value.getUTCDate() - ((value.getUTCDay() + 6) % 7));
  return value.toISOString().slice(0, 10);
}

export function PersonalBriefing() {
  const available = usePersonalModelCapability();
  const revision = usePersonalSessionRevision();
  return available ? <BriefingLoader key={revision} /> : null;
}

function BriefingLoader() {
  const [open, setOpen] = useState(false);
  return <details className={styles.panel} id="personal-assistant" open={open}
    onToggle={(event) => setOpen(event.currentTarget.open)}>
    <summary>个人助理简报</summary>
    {open && <BriefingForm />}
  </details>;
}

function BriefingForm() {
  const [records, setRecords] = useState<PersonalRecord[]>([]);
  const [goals, setGoals] = useState<PersonalGoal[]>([]);
  const [error, setError] = useState("");
  const [selection, setSelection] = useState<PersonalModelSelection | null>(null);
  useEffect(() => {
    const controller = new AbortController();
    void Promise.all([
      listPersonalRecords(0, 20, controller.signal), listGoals(controller.signal),
    ]).then(([recent, targets]) => {
      if (controller.signal.aborted) return;
      setRecords(recent);
      setGoals(targets);
    }).catch((cause) => {
      if (!controller.signal.aborted) {
        setError(cause instanceof Error ? cause.message : "读取可选资料失败。");
      }
    });
    return () => controller.abort();
  }, []);

  function select(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = new FormData(event.currentTarget);
    const recordIds = form.getAll("records").map(String);
    const goalIds = form.getAll("goals").map(String);
    if (recordIds.length > 5 || goalIds.length > 6) {
      setError("最多选择 5 条记录和 6 个目标。");
      return;
    }
    setError("");
    setSelection({
      operation: "personal_briefing", week: String(form.get("week")),
      record_ids: recordIds, goal_ids: goalIds,
    });
  }

  return <div className={styles.extra}>
    <p>选择要放入简报的资料。所选周的账本也会进入发送预览。</p>
    <form className={styles.form} onSubmit={select} onChange={() => setSelection(null)}>
      <label>周窗口（周一）<input type="date" name="week" defaultValue={monday(new Date())} required /></label>
      {records.length > 0 && <fieldset>
        <legend>最近记录</legend>
        {records.map((item) => <div className={styles.choice} key={item.id}>
          <input type="checkbox" id={`brief-record-${item.id}`} name="records" value={item.id} />
          <label htmlFor={`brief-record-${item.id}`}>{item.body.slice(0, 100)}</label>
        </div>)}
      </fieldset>}
      {goals.length > 0 && <fieldset>
        <legend>我的目标</legend>
        {goals.map((item) => <div className={styles.choice} key={item.id}>
          <input type="checkbox" id={`brief-goal-${item.id}`} name="goals" value={item.id} />
          <label htmlFor={`brief-goal-${item.id}`}>{item.title}</label>
        </div>)}
      </fieldset>}
      <button type="submit">确认资料选择</button>
    </form>
    {error && <p role="alert" className={styles.error}>{error}</p>}
    {selection && <PersonalModelTask<PersonalBrief> key={JSON.stringify(selection)}
      selection={selection} label="预览个人助理资料" render={(_task, result) => <>
        <h3>个人助理简报</h3>
        {!result.observations.length && <p>所选资料不足以形成观察。</p>}
        <ul>{result.observations.map((item, index) => <li key={index}>
          {item.text}
          <ul>{item.source_ids.map((id) => <li key={id}>
            {id === "ledger" ? <Link href="/planning">周资源账本</Link>
              : records.some((record) => record.id === id)
                ? <Link href={`/records?record=${id}`}>查看原记录</Link>
                : <Link href={`/planning#goal-${id}`}>查看原目标</Link>}
          </li>)}</ul>
        </li>)}</ul>
        {!!result.next_steps.length && <>
          <h4>可考虑的下一步</h4>
          <ul>{result.next_steps.map((step, index) => <li key={index}>{step}</li>)}</ul>
          <Link href="/planning">到目标与计划查看容量和方案 ↗</Link>
        </>}
      </>} />}
  </div>;
}
