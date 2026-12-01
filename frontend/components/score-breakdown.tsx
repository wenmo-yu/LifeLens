"use client";

import { getEvidence, type CareerReport, type EvidenceItem, type JobAnalysis, type Match } from "@/lib/api";
import { buildScoreBreakdown } from "@/lib/profile-views";
import { useState } from "react";

export function matchStatus(match: Match) {
  if (match.status === "strong") return "有证据支持";
  if (match.status === "partial") return "部分支持";
  if (match.assessment_source === "user_confirmed") return "确认缺口";
  return "待核实";
}

export function ScoreBreakdown({ analysis }: { analysis: JobAnalysis | null }) {
  const data = buildScoreBreakdown(analysis);
  if (!analysis) return <p className="insight-empty">{data.note}</p>;
  const coverage = analysis.report.match_coverage;
  return (
    <div className="score-breakdown">
      <div className="score-breakdown-head">
        <span>岗位决策依据</span>
        <b>{analysis.matches.length ? `${analysis.score}%` : "仅提取到资格"}</b>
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
      <p className="insight-note">{data.note}</p>
    </div>
  );
}

export function ReportOverview({ content }: { content: CareerReport["content"] }) {
  const [source, setSource] = useState<EvidenceItem | null>(null);
  const [sourceError, setSourceError] = useState("");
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
      </div></details>
      <details><summary>核心能力</summary><ul className="report-overview-body">
        {content.core_capabilities.map((item) => <li key={item.category + item.name}>
          <strong>{item.name}</strong> · L{item.level} · {item.evidence_ids.length} 条证据
        </li>)}
      </ul></details>
      <details><summary>岗位要求与能力核实</summary><ul className="report-overview-body">
        {content.job_matching.map((item) => <li key={item.name}>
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
