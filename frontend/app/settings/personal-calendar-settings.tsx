"use client";

import { savePersonalCalendar, type PersonalCalendar } from "@/lib/api";
import { usePersonalCalendar } from "@/lib/personal-calendar";
import { useState, type FormEvent } from "react";

const weekdays = ["星期一", "星期二", "星期三", "星期四", "星期五", "星期六", "星期日"];
const timeZoneLabels: Record<string, string> = {
  "Asia/Shanghai": "北京时间（UTC+8）",
  "Asia/Hong_Kong": "香港时间（UTC+8）",
  "Asia/Taipei": "台北时间（UTC+8）",
  "Asia/Tokyo": "东京时间（UTC+9）",
  "UTC": "协调世界时（UTC）",
};

export function PersonalCalendarSettings() {
  const result = usePersonalCalendar();
  return <section className="input-panel" id="personal-calendar" aria-labelledby="calendar-heading">
    <h3 id="calendar-heading">时区与周起始</h3>
    {result?.data
      ? <CalendarForm key={result.key} initial={result.data} />
      : <p>{result?.error || "正在读取个人周历…"}</p>}
  </section>;
}

function CalendarForm({ initial }: { initial: PersonalCalendar }) {
  const [calendar, setCalendar] = useState(initial);
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState("");
  const [error, setError] = useState("");

  async function save(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const data = new FormData(event.currentTarget);
    setBusy(true);
    setNotice("");
    setError("");
    try {
      const saved = await savePersonalCalendar({
        first_weekday: Number(data.get("first_weekday")),
        time_zone: String(data.get("time_zone")).trim(),
      });
      setCalendar(saved);
      setNotice("周历设置已保存。");
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "周历设置未保存。");
    } finally {
      setBusy(false);
    }
  }

  return <>
    <p>当前每周从{weekdays[calendar.first_weekday]}开始，时区为 {timeZoneLabels[calendar.time_zone] ?? calendar.time_zone}。</p>
    {calendar.pending_from && <p>下次变更自 {calendar.pending_from} 起陆续生效。</p>}
    <p>已开始或已有计划的周期保留原日期。改动周起始日时，可能先经过一个较短的过渡周期。</p>
    <form onSubmit={(event) => { void save(event); }}>
      <label>每周第一天
        <select name="first_weekday" defaultValue={calendar.saved_first_weekday} disabled={busy}>
          {weekdays.map((label, index) => <option key={label} value={index}>{label}</option>)}
        </select>
      </label>
      <label>时区
        <input name="time_zone" defaultValue={calendar.saved_time_zone}
          required maxLength={128} placeholder="Asia/Shanghai" disabled={busy} />
      </label>
      <button type="submit" disabled={busy}>保存周历设置</button>
    </form>
    {notice && <p role="status">{notice}</p>}
    {error && <p role="alert">{error}</p>}
  </>;
}
