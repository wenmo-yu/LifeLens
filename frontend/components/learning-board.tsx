"use client";

import { useState } from "react";
import type { Course, LearningPlanStep, LearningProgressEntry, ProgressChanges, RoleSuggestion } from "@/lib/api";

const STATUS_OPTIONS = ["待开始", "进行中", "待提交作品", "已核对", "暂停"];

export function RoleSuggestions({ rows }: { rows: RoleSuggestion[] }) {
  if (!rows.length) return <p className="insight-empty">先导入证据并生成画像，再查看职业方向建议。</p>;
  return (
    <div className="role-grid">
      {rows.map((row) => (
        <article key={row.role_id}>
          <span>{row.family}</span>
          <h4>{row.name}</h4>
          <div className="role-coverage"><div className="bar"><i style={{ width: `${row.coverage * 100}%` }} /></div><b>{Math.round(row.coverage * 100)}%</b></div>
          <p>{row.reason}</p>
          <small>匹配必需：{row.matched_required.join("、") || "暂无"}</small>
          <small>缺口：{row.gaps.join("、") || "无"}</small>
          <small>可回查证据 {row.evidence_ids.length} 条 · {row.source_note}</small>
        </article>
      ))}
    </div>
  );
}

export function CourseCatalog({ courses, skill }: { courses: Course[]; skill?: string }) {
  const rows = skill ? courses.filter((row) => row.skill.toLowerCase() === skill.toLowerCase()) : courses;
  if (!rows.length) return <p className="insight-empty">当前技能在目录里没有对应资源。</p>;
  return (
    <div className="course-catalog">
      <div className="catalog-head">
        <h4>本地课程目录</h4>
        <p>按技能关联的公开学习资源，标注许可、成本与核对日期；链接指向原始站点。</p>
      </div>
      <div className="course-grid">
      {rows.map((row) => (
        <article key={row.course_id}>
          <div><span>{row.level} · {row.format}</span><b>{row.estimated_hours}h</b></div>
          <h4><a href={row.url} target="_blank" rel="noreferrer">{row.title}</a></h4>
          <small>{row.provider} · {row.language} · {row.license} · {row.cost}</small>
          <p>{row.verification}</p>
          <small>先修：{row.prerequisites.join("、") || "无"} · 核对于 {row.last_checked_at}</small>
        </article>
      ))}
      </div>
    </div>
  );
}

function ProgressEditor({ value, busy, onSave }: {
  value?: LearningProgressEntry;
  busy: boolean;
  onSave: (changes: ProgressChanges, revision: number) => void;
}) {
  const [status, setStatus] = useState(value?.status ?? "待开始");
  const [hours, setHours] = useState(value?.actual_hours ?? 0);
  const [note, setNote] = useState(value?.note ?? "");
  const [evidence, setEvidence] = useState(value?.evidence_ids.join("、") ?? "");
  return (
    <form className="learning-actions" onSubmit={(event) => {
      event.preventDefault();
      const ids = evidence.split(/[、，,\s]+/).filter(Boolean);
      const changes: ProgressChanges = {};
      if (status !== (value?.status ?? "待开始")) changes.status = status;
      if (hours !== (value?.actual_hours ?? 0)) changes.actual_hours = hours;
      if (note !== (value?.note ?? "")) changes.note = note;
      if (JSON.stringify(ids) !== JSON.stringify(value?.evidence_ids ?? [])) changes.evidence_ids = ids;
      if (Object.keys(changes).length) onSave(changes, value?.revision ?? 0);
    }}>
      <label>进度状态<select value={status} disabled={busy} onChange={(event) => setStatus(event.target.value)}>
        {STATUS_OPTIONS.map((option) => <option key={option}>{option}</option>)}
      </select></label>
      <label>实际学习小时<input type="number" min="0" max="10000" value={hours}
        disabled={busy} onChange={(event) => setHours(Number(event.target.value))} /></label>
      <label>成果证据 ID<input value={evidence} disabled={busy} onChange={(event) => setEvidence(event.target.value)} /></label>
      <label>备注<input value={note} maxLength={2000} disabled={busy} onChange={(event) => setNote(event.target.value)} /></label>
      <button className="secondary" disabled={busy}>保存学习进度</button>
    </form>
  );
}

export function LearningBoard({ steps, items, busy, onProgress, onActivate }: {
  steps: LearningPlanStep[];
  items: LearningProgressEntry[] | null;
  busy: boolean;
  onProgress: (step: LearningPlanStep, changes: ProgressChanges, revision: number) => void;
  onActivate: (step: LearningPlanStep, item: LearningProgressEntry | undefined) => void;
}) {
  if (!steps.length) return <p className="insight-empty">完成岗位分析后可生成按周排布的学习计划。</p>;
  return (
    <div className="learning-board">
      {steps.map((step) => {
        const value = items?.find((row) => row.skill === step.skill && row.stage === step.stage);
        return (
          <article key={`${step.stage}-${step.skill}`}>
            <div className="learning-week">
              <b>W{step.start_week ?? step.stage}</b>
              <span>{step.weeks ?? 1} 周 · {step.estimated_hours ?? 0} 小时</span>
            </div>
            <div className="learning-body">
              <h4>{step.skill} <small>Level {step.current_level ?? 1} → {step.target_level ?? 2}</small></h4>
              <p>{step.goal}</p>
              {!!step.resources?.length && <ul>{step.resources.map((resource) => (
                <li key={resource.course_id}><a href={resource.url} target="_blank" rel="noreferrer">{resource.title}</a>（{resource.estimated_hours}h）</li>
              ))}</ul>}
              <small className="insight-note">验收：{step.verification || step.goal}</small>
              <small>交付物：{step.deliverables.join("、") || "待定义"}</small>
              {items === null ? <small>正在读取已保存的学习进度。</small> : <ProgressEditor
                key={value?.revision ?? 0} value={value} busy={busy}
                onSave={(changes, revision) => onProgress(step, changes, revision)} />}
              <button type="button" className="secondary" disabled={!value || busy}
                onClick={() => onActivate(step, value)}>
                {value ? "纳入周计划" : "先保存进度再纳入"}
              </button>
            </div>
          </article>
        );
      })}
    </div>
  );
}
