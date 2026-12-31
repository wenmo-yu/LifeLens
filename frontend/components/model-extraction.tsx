import {
  adoptModelExtraction, type AdoptedExtractionCandidate, type ClaimPurpose, type ExtractionApproval,
  type ModelExtraction,
} from "@/lib/api";
import styles from "@/app/records/records.module.css";
import Link from "next/link";
import { useId, useState, type FormEvent } from "react";

const labels: Record<string, string> = {
  preference: "偏好", reflection: "反思", event: "经历", goal: "目标",
  capacity: "时间约束", career: "职业经历", decision: "决策",
};

const destinations: Record<string, [string, string]> = {
  event: ["/records", "个人记录"],
  goal: ["/planning", "目标"],
  capacity: ["/week", "本周可用时间"],
  career: ["/workspace#dossier", "职业档案"],
  decision: ["/planning", "决策"],
};

const claimPurposes = { self: "个人助手", planning: "计划", export: "导出" } as const;

function savedLink(kind: string, id: string): [string, string] {
  if (kind === "claim") return [`/profile?claim=${id}#claim-${id}`, "个人档案"];
  if (kind === "event") return [`/records?record=${id}`, "个人记录"];
  if (kind === "goal") return [`/planning#goal-${id}`, "目标"];
  if (kind === "decision") return [`/planning#decision-${id}`, "决策"];
  if (kind === "career") return [`/workspace#dossier-entry-${id}`, "职业档案"];
  return ["/week", "本周可用时间"];
}

function readApproval(values: FormData, index: number, kind: string): ExtractionApproval {
  function text(name: string) { return String(values.get(`${name}-${index}`) ?? "").trim(); }
  const data: ExtractionApproval = { index, text: text("text") };
  if (kind === "preference" || kind === "reflection") {
    const selected = values.getAll(`purpose-${index}`);
    data.claim = {
      kind: text("claim-kind"), subject_key: text("subject") || undefined,
      valid_from: text("starts") || undefined, valid_to: text("ends") || undefined,
      date_precision: text("precision"), privacy_scope: text("privacy"),
      allowed_purposes: (Object.keys(claimPurposes) as ClaimPurpose[]).filter((item) => selected.includes(item)),
    };
  }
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
  if (kind === "preference" || kind === "reflection") return <ClaimFields index={index} kind={kind} />;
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
    <label>本周可用时间（分钟）<input type="number" min={0} max={10080} name={`minutes-${index}`} /></label>
    <label>该周目标（留空保留已有目标）<input maxLength={500} name={`week-goal-${index}`} /></label>
    <label>新建周时的时区<input name={`zone-${index}`}
      defaultValue={Intl.DateTimeFormat().resolvedOptions().timeZone} /></label>
  </>;
  return null;
}

function ClaimFields({ index, kind }: { index: number; kind: string }) {
  const id = useId();
  const [privacy, setPrivacy] = useState("sensitive");
  const [precision, setPrecision] = useState("unknown");
  return <details className={styles.extra}>
    <summary>编辑陈述类别、日期与使用范围</summary>
    <label>陈述类型<select name={`claim-kind-${index}`} defaultValue={kind}>
      <option value="preference">偏好</option><option value="reflection">反思</option>
      <option value="self_report">自述</option><option value="fact">事实</option>
      <option value="hypothesis">假设</option><option value="intention">意向</option>
    </select></label>
    <label>档案类别<select name={`subject-${index}`} defaultValue="">
      <option value="">其他陈述</option><option value="preferences.learning_method">学习方式</option>
      <option value="self_report.current_focus">当前关注</option><option value="reflection.note">反思记录</option>
    </select></label>
    <p>学习方式和当前关注在重叠的有效期内会替换原有值。</p>
    <label>日期精度<select name={`precision-${index}`} value={precision}
      onChange={(event) => setPrecision(event.target.value)}>
      <option value="unknown">未知</option><option value="day">日</option>
      <option value="month">月</option><option value="year">年</option>
    </select></label>
    {precision !== "unknown" && <>
      <label>生效日期（可留空）<input type="date" name={`starts-${index}`} /></label>
      <label>失效日期（当天起不再有效）<input type="date" name={`ends-${index}`} /></label>
      {precision !== "day" && <p>日期使用对应{precision === "month" ? "月份" : "年份"}的第一天。</p>}
    </>}
    <label>隐私范围<select name={`privacy-${index}`} value={privacy}
      onChange={(event) => setPrivacy(event.target.value)}>
      <option value="sensitive">私密</option><option value="personal">一般个人资料</option>
    </select></label>
    <fieldset>
      <legend>允许用途</legend>
      {Object.entries(claimPurposes).map(([purpose, label]) => <div key={purpose} className={styles.choice}>
        <input type="checkbox" id={`${id}-${purpose}`} name={`purpose-${index}`} value={purpose}
          disabled={privacy === "sensitive" && purpose !== "self"} />
        <label htmlFor={`${id}-${purpose}`}>{label}</label>
      </div>)}
      <p>默认仅在个人档案查看。勾选助手或规划后，发送时仍需单次确认。</p>
    </fieldset>
  </details>;
}

export function ExtractionReceipts({ saved }: { saved: AdoptedExtractionCandidate[] }) {
  return <>
    <p role="status">已保存 {saved.length} 项。</p>
    <ul>{saved.map((item) => {
      const [href, title] = savedLink(item.kind, item.id);
      return <li key={item.index}><Link href={href}>打开{title} ↗</Link></li>;
    })}</ul>
  </>;
}

export function ExtractionCandidates({ task, extraction, receipts, finish }: {
  task: string; extraction: ModelExtraction; receipts: AdoptedExtractionCandidate[]; finish: () => void;
}) {
  const [busy, setBusy] = useState(false);
  const [saved, setSaved] = useState(receipts);
  const [error, setError] = useState("");
  if (!extraction.candidates.length) return <p>本次没有找到带原文依据的候选。</p>;
  const pending = extraction.candidates.length - saved.length;

  async function save(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (busy || !pending) return;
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
      setSaved((current) => [...current, ...confirmed]);
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "确认失败，请重新预览。");
    } finally {
      setBusy(false);
    }
  }

  return <section aria-label="待核对的模型候选">
    <h3>{pending ? "待核对的模型候选" : "保存结果"}</h3>
    {error && <p role="alert" className={styles.error}>{error}</p>}
    {!!saved.length && <ExtractionReceipts saved={saved} />}
    {!!pending && <form className={styles.form} onSubmit={(event) => void save(event)}>
      <ul className={styles.list}>
        {extraction.candidates.map((candidate, index) => {
          if (saved.some((item) => item.index === index)) return null;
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
    </form>}
    <button type="button" className="secondary" disabled={busy} onClick={finish}>返回选材</button>
  </section>;
}
