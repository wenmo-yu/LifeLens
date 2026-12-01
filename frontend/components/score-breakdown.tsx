"use client";

import { getEvidence, type CareerReport, type EvidenceItem, type JobAnalysis, type Match } from "@/lib/api";
import { buildScoreBreakdown } from "@/lib/profile-views";
import { useState } from "react";

export function matchStatus(match: Match) {
  if (match.unresolved_group) return "条件尚未完整解析";
  if (match.status === "strong") return "有证据支持";
  if (match.status === "partial") return "部分支持";
  if (match.assessment_source === "user_confirmed") return "确认缺口";
  return "待核实";
}

export function EvidenceReference({ id, label }: { id: string; label: string }) {
  const [source, setSource] = useState<EvidenceItem | null>(null);
  const [error, setError] = useState(false);
  return <details onToggle={(event) => {
    if (!event.currentTarget.open || source) return;
    setError(false);
    void getEvidence(id).then(setSource, () => setError(true));
  }}>
    <summary>{label}</summary>
    {error ? <p role="alert">证据已删除或当前工作区无法读取。</p>
      : source ? <blockquote><strong>{source.source_name}</strong><p>{source.content}</p></blockquote>
      : <small>正在读取证据…</small>}
  </details>;
}

export function ScoreBreakdown({ analysis }: { analysis: JobAnalysis | null }) {
  const data = buildScoreBreakdown(analysis);
  if (!analysis) return <p className="insight-empty">{data.note}</p>;
  const coverage = analysis.report.match_coverage;
  return (
    <div className="score-breakdown">
      <div className="score-breakdown-head">
        <span>岗位决策依据</span>
        <b>{analysis.skill_match_score != null ? `${analysis.skill_match_score}%`
          : analysis.score_applicable === false ? "本次无技能分" : "历史分析"}</b>
      </div>
      <div className="score-breakdown-grid">
        <div><span>必需 / 加分</span><b>{data.required} / {data.preferred}</b></div>
        <div><span>有证据 / 部分支持 / 待核实或缺口</span><b>{data.strong} / {data.partial} / {data.total - data.strong - data.partial}</b></div>
        <div><span>{coverage ? "有证据的要求组" : "对照要求"}</span><b>{coverage
          ? `${coverage.assessed_groups} / ${coverage.total_skill_groups}` : `${data.total} 项`}</b></div>
      </div>
      {!!coverage?.qualification_checks.length && <div className="insight-note">
        <p>招聘资格</p>
        <ul>{coverage.qualification_checks.map((item) => <li key={item.requirement_id}>
          {item.name} · {item.priority === "preferred" ? "加分" : "必需"} · {
            item.status === "met" ? "自陈符合" : item.status === "not_met" ? "自陈暂不符合" : "待核对"
          }
        </li>)}</ul>
      </div>}
      {analysis.report.unresolved_required && <p className="insight-note">有必需条件需对照原文核实。</p>}
      <p className="insight-note">{data.note}</p>
    </div>
  );
}

export function ReportOverview({ content, busy, onSave }: {
  content: CareerReport["content"]; busy: boolean; onSave: (actions: string[], note: string) => void;
}) {
  const [source, setSource] = useState<EvidenceItem | null>(null);
  const [sourceError, setSourceError] = useState("");
  const [actions, setActions] = useState(content.action_plan.join("\n"));
  const [note, setNote] = useState(content.user_note ?? "");
  async function openSource(id: string) {
    setSourceError("");
    setSource(null);
    try {
      setSource(await getEvidence(id));
    } catch {
      setSourceError("无法打开证据。请检查访问权限或该资料是否已删除。");
    }
  }
  return (
    <div className="report-overview">
      <details open><summary>下一步行动</summary><div className="report-overview-body">
        <p>{content.career_direction.recommendation}</p>
        <ol>{content.action_plan.map((item, index) => <li key={index}>{item}</li>)}</ol>
        {content.user_note && <p>{content.user_note}</p>}
      </div></details>
      <details><summary>编辑行动建议与备注</summary><form className="report-overview-body input-panel"
        onSubmit={(event) => {
          event.preventDefault();
          onSave(actions.split("\n").map((item) => item.trim()).filter(Boolean), note);
        }}>
        <label>行动建议（每行一项，最多 12 项）<textarea value={actions} rows={4}
          onChange={(event) => setActions(event.target.value)} /></label>
        <label>本人备注<textarea value={note} rows={2} maxLength={2000}
          onChange={(event) => setNote(event.target.value)} /></label>
        <button disabled={busy}>保存为报告新版本</button>
      </form></details>
      {!!content.self_exploration?.length && <details><summary>本人选择的自我探索记录</summary>
        <ul className="report-overview-body">{content.self_exploration.map((item, index) =>
          <li key={index}>{item.instrument} · {item.version} · {JSON.stringify(item.scores)}</li>)}</ul>
      </details>}
      <details><summary>核心能力</summary><ul className="report-overview-body">
        {content.core_capabilities.map((item) => <li key={item.category + item.name}>
          <strong>{item.name}</strong> · L{item.level} · {item.evidence_ids.length} 条证据
        </li>)}
      </ul></details>
      <details><summary>岗位要求与能力核实</summary><ul className="report-overview-body">
        {content.job_matching.map((item, index) => <li key={item.id ?? index}>
          <strong>{item.name}</strong> · {matchStatus(item)} · {item.evidence_ids.length} 条证据
          {item.raw_quote && <div><q>{item.raw_quote}</q></div>}
        </li>)}
      </ul></details>
      <details><summary>学习与练习</summary><ol className="report-overview-body">
        {content.learning_path.map((step) => <li key={step.stage}>
          <strong>{step.skill} · {step.weeks} 周</strong><p>{step.goal}</p>
          <small>{step.deliverables.join("，")}</small>
        </li>)}
      </ol></details>
      <details><summary>证据原文</summary><div className="report-overview-body">
        <ul>{content.evidence_catalog.map((item) => <li key={item.id}>
          <button type="button" className="linklike" onClick={() => void openSource(item.id)}>
            {item.source_name || "打开证据"}
          </button>
        </li>)}</ul>
        {sourceError && <p role="alert">{sourceError}</p>}
        {source && <blockquote><strong>{source.source_name}</strong><p>{source.content}</p></blockquote>}
      </div></details>
    </div>
  );
}
