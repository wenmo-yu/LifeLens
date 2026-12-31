"use client";

import { usePersonalModelCapability } from "@/components/personal-model-task";
import {
  listReviewSchedules, previewReviewScheduleModel, readPersonalCalendar, revokeReviewScheduleModel, saveReviewSchedule,
  saveReviewScheduleModel, type PersonalReviewSchedule, type ReviewScheduleModelPreview,
} from "@/lib/api";
import { useEffect, useState, type FormEvent } from "react";
import styles from "../records/records.module.css";

const periods = { week: "每周", month: "每月", year: "每年" };
const taskStatus: Record<string, string> = {
  ready: "等待处理", running: "正在核对授权", admitted: "模型处理中",
  completed: "建议已保存", failed: "本次处理失败", revoked: "授权已撤回", expired: "等待超期",
  unknown: "处理结果未知，可能已计费。系统不会自动重试。",
};
const fieldLabels: Record<string, string> = {
  insufficient_data: "资料是否不足", plan_count: "多目标计划数", action_count: "行动数",
  week_plan_count: "每周计划数", week_plan_action_count: "每周行动数",
  completed_action_count: "完成数", known_actual_minutes: "已知投入分钟",
  unknown_actual_entries: "时长未知条数", week_capacity_minutes: "窗口容量分钟",
};

export function ReviewSchedules({ defaultStart, onRevoke }: {
  defaultStart: string;
  onRevoke: (schedule: string) => void;
}) {
  const modelAvailable = usePersonalModelCapability();
  const [items, setItems] = useState<PersonalReviewSchedule[]>([]);
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState("");
  const [error, setError] = useState("");
  useEffect(() => {
    const controller = new AbortController();
    void listReviewSchedules(controller.signal).then(setItems).catch((cause) => {
      if (!controller.signal.aborted) setError(cause instanceof Error ? cause.message : "读取排程失败。");
    });
    return () => controller.abort();
  }, []);
  async function save(data: Omit<PersonalReviewSchedule, "id">, align = false) {
    if (busy) return;
    setBusy(true);
    setError("");
    setMessage("");
    try {
      const day = data.period_start;
      const periodStart = !align ? day : data.period_type === "week"
        ? (await readPersonalCalendar(day)).window.week_start
        : data.period_type === "month" ? `${day.slice(0, 7)}-01` : `${day.slice(0, 4)}-01-01`;
      const saved = await saveReviewSchedule({ ...data, period_start: periodStart });
      if (!saved.model_authorized_until) onRevoke(saved.id);
      setItems((current) => [...current.filter((item) => item.id !== saved.id), saved]);
      setMessage(saved.status === "active" ? "排程已启用。" : "排程已暂停。");
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "保存排程失败。");
    } finally {
      setBusy(false);
    }
  }
  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const data = new FormData(event.currentTarget);
    void save({
      period_type: data.get("period") as PersonalReviewSchedule["period_type"],
      period_start: String(data.get("start")), status: "active",
    }, true);
  }
  return <details className={styles.extra}>
    <summary>自动生成复盘草稿</summary>
    <p>到期后按工作区记录生成统计草稿。每种周期可设置一个排程，恢复时补最近一个已结束周期。</p>
    <form className={styles.form} onSubmit={submit}>
      <label>排程周期<select name="period">
        {Object.entries(periods).map(([value, label]) => <option key={value} value={value}>{label}</option>)}
      </select></label>
      <label>首个周期内日期<input name="start" type="date" required defaultValue={defaultStart} /></label>
      <button type="submit" disabled={busy}>保存并启用排程</button>
    </form>
    <ul className={styles.list}>{items.map((item) => <li key={item.id}>
      {periods[item.period_type]} · 下次周期起始 {item.period_start} · {item.status === "active" ? "已启用" : "已暂停"}
      {item.latest_model_status && <p>最近一次模型任务 · {taskStatus[item.latest_model_status]}</p>}
      <button type="button" className="secondary" disabled={busy} onClick={() => void save({
        period_type: item.period_type, period_start: item.period_start,
        status: item.status === "active" ? "paused" : "active",
      })}>{item.status === "active" ? "暂停排程" : "恢复排程"}</button>
      {(item.model_authorized_until || modelAvailable && item.status === "active") &&
        <ScheduleModelControl
          key={`${item.id}:${item.status}:${item.period_start}`} schedule={item}
          disabled={busy || !modelAvailable} onUpdate={(until) => {
            setItems((current) => current.map(
              (row) => row.id === item.id ? { ...row, model_authorized_until: until } : row,
            ));
            if (!until) onRevoke(item.id);
          }}
        />}
    </li>)}</ul>
    {error && <p role="alert" className={styles.error}>{error}</p>}
    {message && <p role="status">{message}</p>}
  </details>;
}

function ScheduleModelControl({ schedule, disabled, onUpdate }: {
  schedule: PersonalReviewSchedule; disabled: boolean; onUpdate: (until: string | null) => void;
}) {
  const [days, setDays] = useState(30);
  const [preview, setPreview] = useState<ReviewScheduleModelPreview | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  async function run(action: () => Promise<void>) {
    setBusy(true);
    setError("");
    try {
      await action();
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "模型授权未更新。");
    } finally {
      setBusy(false);
    }
  }

  return <div className={styles.extra}>
    {error && <p role="alert" className={styles.error}>{error}</p>}
    {schedule.model_authorized_until ? <>
      <p>统计模型授权有效期至 {new Date(schedule.model_authorized_until).toLocaleString("zh-CN")}</p>
      <button type="button" className="secondary" disabled={busy} onClick={() => void run(async () => {
        await revokeReviewScheduleModel(schedule.id);
        onUpdate(null);
      })}>撤回排程模型授权</button>
    </> : preview ? <>
      <p>{preview.target.provider} · {preview.target.model} · {preview.days} 天</p>
      <p className={styles.content}>{preview.target.endpoint}</p>
      <p>授权期间，每个完成周期最多发送一次周期日期和统计。
        {preview.fields.map((item) => fieldLabels[item] ?? item).join("、")}。
        每次回答上限 {preview.target.max_output_tokens} token，结果作为待核对建议。</p>
      <button type="button" disabled={busy || disabled} onClick={() => void run(async () => {
        const saved = await saveReviewScheduleModel(schedule.id, preview);
        onUpdate(saved.authorized_until);
        setPreview(null);
      })}>授权排程发送统计</button>
      <button type="button" className="secondary" disabled={busy} onClick={() => setPreview(null)}>取消预览</button>
    </> : <>
      <label>模型授权期限<select value={days} disabled={busy || disabled}
        onChange={(event) => setDays(Number(event.target.value))}>
        {[30, 90, 366].map((value) => <option key={value} value={value}>{value} 天</option>)}
      </select></label>
      <button type="button" className="secondary" disabled={busy || disabled} onClick={() => void run(async () => {
        setPreview(await previewReviewScheduleModel(schedule.id, days));
      })}>预览排程统计模型授权</button>
    </>}
  </div>;
}
