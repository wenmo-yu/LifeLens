import { adoptModelExtraction, type ExtractionApproval, type ModelExtraction } from "@/lib/api";
import styles from "@/app/records/records.module.css";
import Link from "next/link";
import { useState, type FormEvent } from "react";

const labels: Record<string, string> = {
  preference: "偏好", reflection: "反思", event: "经历", goal: "目标",
  capacity: "时间约束", career: "职业经历", decision: "决策",
};

const destinations: Record<string, [string, string]> = {
  event: ["/records", "个人记录"],
  goal: ["/planning", "目标"],
  capacity: ["/week", "每周容量"],
  career: ["/workspace#dossier", "职业档案"],
  decision: ["/planning", "决策"],
};

function savedLink(kind: string, id: string): [string, string] {
  if (kind === "claim") return [`/profile#claim-${id}`, "个人档案"];
  if (kind === "event") return [`/records?record=${id}`, "个人记录"];
  if (kind === "goal") return [`/planning#goal-${id}`, "目标"];
  if (kind === "decision") return [`/planning#decision-${id}`, "决策"];
  if (kind === "career") return [`/workspace#dossier-entry-${id}`, "职业档案"];
  return ["/week", "每周容量"];
}

function readApproval(values: FormData, index: number, kind: string): ExtractionApproval {
  function text(name: string) { return String(values.get(`${name}-${index}`) ?? "").trim(); }
  const data: ExtractionApproval = { index, text: text("text") };
  if (kind === "event" || kind === "goal") data.event_date = text("date") || undefined;
  if (kind === "decision") data.decision_options = text("options").split("\n").map((item) => item.trim()).filter(Boolean);
  if (kind === "career") {
    data.career_section = text("section") || undefined;
    data.career_title = text("title") || undefined;
  }
  if (kind === "capacity") {
    data.week = text("week") || undefined;
    data.capacity_minutes = text("minutes") ? Number(text("minutes")) : undefined;
    data.week_goal = text("week-goal") || undefined;
    data.time_zone = text("zone");
  }
  return data;
}

function CandidateFields({ index, kind }: { index: number; kind: string }) {
  if (kind === "event" || kind === "goal") {
    return <label>{kind === "event" ? "发生日期" : "目标日期"}
      <input type="date" name={`date-${index}`} /></label>;
  }
  if (kind === "decision") return <label>备选项（每行一项，至少两项）
    <textarea name={`options-${index}`} rows={2} /></label>;
  if (kind === "career") return <>
    <label>职业条目类型<select name={`section-${index}`} defaultValue="">
      <option value="">请选择</option>
      <option value="internship">实习</option><option value="work">工作</option>
      <option value="education">教育</option><option value="project">项目</option>
      <option value="research">研究</option><option value="award">奖项</option>
      <option value="certificate">证书</option><option value="volunteering">志愿服务</option>
    </select></label>
    <label>职业条目标题<input name={`title-${index}`} maxLength={160} /></label>
  </>;
  if (kind === "capacity") return <>
    <label>生效周（周一）<input type="date" name={`week-${index}`} /></label>
    <label>本周容量（分钟）<input type="number" min={0} max={10080} name={`minutes-${index}`} /></label>
    <label>该周目标（留空保留已有目标）<input maxLength={500} name={`week-goal-${index}`} /></label>
    <label>新建周时的时区<input name={`zone-${index}`}
      defaultValue={Intl.DateTimeFormat().resolvedOptions().timeZone} /></label>
  </>;
  return null;
}

export function ExtractionCandidates({ task, extraction }: {
  task: string; extraction: ModelExtraction;
}) {
  const [busy, setBusy] = useState(false);
  const [saved, setSaved] = useState<{ id: string; kind: string }[] | null>(null);
  const [error, setError] = useState("");
  if (!extraction.candidates.length) return <p>本次没有找到带原文依据的候选。</p>;

  async function save(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (busy || saved !== null) return;
    const values = new FormData(event.currentTarget);
    const selected = values.getAll("confirm").map((value) => {
      const index = Number(value);
      return readApproval(values, index, extraction.candidates[index].kind);
    });
    if (!selected.length || selected.some((item) => !item.text)) {
      setError("请选择要确认的候选，并填写需要保留的文字。");
      return;
    }
    setError("");
    setBusy(true);
    try {
      const confirmed = await adoptModelExtraction(task, extraction, selected);
      setSaved(confirmed);
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "确认失败，请重新预览。");
    } finally {
      setBusy(false);
    }
  }

  return <section aria-label="待核对的模型候选">
    <h3>{saved ? "保存结果" : "待核对的模型候选"}</h3>
    {error && <p role="alert" className={styles.error}>{error}</p>}
    {saved === null ? <form className={styles.form} onSubmit={(event) => void save(event)}>
      <ul className={styles.list}>
        {extraction.candidates.map((candidate, index) => {
          const destination = destinations[candidate.kind];
          return <li key={`${candidate.source_id}:${index}`}>
            <strong>{labels[candidate.kind] ?? candidate.kind}</strong>
            <blockquote className={styles.content}>{candidate.quote}</blockquote>
            {candidate.uncertainty && <small>待核对 · {candidate.uncertainty}</small>}
            <fieldset disabled={busy}>
              <legend>保存到{destination?.[1] ?? "个人档案"}</legend>
              <label>确认后的文字<textarea name={`text-${index}`} rows={2} maxLength={500}
                defaultValue={candidate.text} /></label>
              <CandidateFields index={index} kind={candidate.kind} />
              <div className={styles.choice}>
                <input id={`${task}-${index}`} type="checkbox" name="confirm" value={index} />
                <label htmlFor={`${task}-${index}`}>选中这条候选</label>
              </div>
            </fieldset>
          </li>;
        })}
      </ul>
      <button type="submit" disabled={busy}>确认并保存所选条目</button>
    </form> : <>
      <p role="status">已保存 {saved.length} 项。</p>
      <ul>{saved.map((item) => {
        const [href, title] = savedLink(item.kind, item.id);
        return <li key={item.id}><Link href={href}>打开{title} ↗</Link></li>;
      })}</ul>
    </>}
  </section>;
}
