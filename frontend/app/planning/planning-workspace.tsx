"use client";

import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { PersonalModelTask } from "@/components/personal-model-task";
import { PlanningClaims } from "@/components/planning-claims";
import {
  claimVersions, PersonalSourcePicker, sourceIds, type SourceChoice,
} from "@/components/personal-source-picker";
import { SourceReview, usePendingSources } from "@/components/source-review";
import { usePersonalSessionRevision } from "@/lib/use-personal-session";
import { shiftCalendarDay, todayInZone, usePersonalCalendar } from "@/lib/personal-calendar";
import { SiteHeader } from "@/components/site-chrome";
import {
  activatePlan, adoptModelDecisionAnalysis, adoptModelPlan, adoptModelStagePlan,
  amendPlanProgress, changePlanStatus, chooseDecision, createDecision, createGoal, deleteDecision,
  deleteGoal, listArtifacts, listDecisions, listGoals, listPlanProgress, listPlans, logPlanProgress,
  proposeDecisionCandidate, readDecisionCandidateCapability, readLedger, readPlan, recordDecisionFollowup, savePlanDraft,
  updateGoal, updatePlanDraft, type DecisionAnalysisResult, type DecisionCandidate, type GoalMilestone,
  type PersonalArtifact, type PersonalDecision, type PersonalGoal, type PersonalModelSelection, type PersonalPlan, type PlanActionInput,
  type PlanningOptions, type PlanProgressEntry, type PlanProgressFields, type PlanRevisions,
  type StagePlanResult,
} from "@/lib/api";
import { Suspense, useCallback, useEffect, useRef, useState, type FormEvent } from "react";
import styles from "../records/records.module.css";
import layout from "./planning.module.css";
import { DecisionModelConsent } from "./decision-model-consent";
import { PlanVersionComparison } from "./plan-version-comparison";

function errorMessage(error: unknown) {
  return error instanceof Error ? error.message : "操作失败，请重试。";
}

type DraftRow = {
  key: string; title: string; minutes: number; goalIds: string[]; previous?: PlanActionInput;
  due: string; outcome: string; dependencies: string[]; milestoneId?: string;
};
const statusLabels: Record<string, string> = {
  draft: "草稿", active: "执行中", paused: "已暂停",
  superseded: "历史版本", cancelled: "已取消", completed: "已完成",
};

export function PlanningWorkspace() {
  const sessionRevision = usePersonalSessionRevision();
  return <main className="site-page">
    <SiteHeader active="planning" />
    <div className={styles.workspace}>
      <header className={styles.title}><h1>目标与计划</h1></header>
      <Suspense fallback={<p role="status">正在读取计划…</p>}><PlanningRoute key={sessionRevision} /></Suspense>
    </div>
  </main>;
}

function revisions(plan: PersonalPlan | null, goals: PersonalGoal[], ledger: {
  revision: number; capacity_revision: number;
} | null): PlanRevisions {
  return {
    capacity_revision: plan?.capacity_revision ?? ledger?.capacity_revision ?? 0,
    ledger_revision: plan?.ledger_revision ?? ledger?.revision ?? 0,
    goal_revisions: Object.fromEntries(goals.map((goal) => [goal.id, goal.revision])),
  };
}

function PlanningRoute() {
  const params = useSearchParams();
  const initialDay = params.get("week") ?? "";
  return <PlanningCalendar key={initialDay} initialDay={initialDay} linkedPlan={params.get("plan")} linkedAction={params.get("action")} />;
}

function PlanningCalendar({ initialDay, linkedPlan, linkedAction }: {
  initialDay: string; linkedPlan: string | null; linkedAction: string | null;
}) {
  const [day, setDay] = useState(initialDay);
  const result = usePersonalCalendar(day || undefined);
  const window = result?.data?.window;
  return <>
    <label>规划周 <input type="date" value={day || window?.week_start || ""}
      onChange={(event) => setDay(event.target.value)} /></label>
    {result?.error && <p role="alert" className={styles.error}>{result.error}</p>}
    {!result && <p role="status">正在读取周历…</p>}
    {window && <PlanningBody key={`${window.week_start}:${linkedPlan}`}
      week={window.week_start} weekEnd={window.week_end} linkedPlan={linkedPlan}
      linkedAction={day === initialDay ? linkedAction : null} />}
  </>;
}

function DecisionAnalysisTask({ decisionId, week }: { decisionId: string; week: string }) {
  const [selected, setSelected] = useState<SourceChoice[]>([]);
  const [saveError, setSaveError] = useState("");
  const limits = { claim: 5, record: 3 } as const;
  const selection: PersonalModelSelection = {
    operation: "decision_analysis", week, decision_id: decisionId,
    claim_ids: sourceIds(selected, "claim"), claim_versions: claimVersions(selected),
    record_ids: sourceIds(selected, "record"),
  };
  return <details>
    <summary>分析这条决策的路径</summary>
    <p className={styles.muted}>可选补充本人陈述或记录；分析周为账户周历中的 {week}。</p>
    <PersonalSourcePicker selected={selected} onChange={setSelected} limits={limits}
      purpose="self" searchLabel="检索决策补充资料" initialSearch />
    {saveError && <p role="alert" className={styles.error}>{saveError}</p>}
    <PersonalModelTask<DecisionAnalysisResult> selection={selection} requireCurrentSelection
      recoveryKey={`lifelens:model:decision:${decisionId}`} label="预览决策路径分析"
      render={(task, result, finish) => <>
        <ul>{result.paths.map((path, index) => <li key={index}>
          <strong>{path.title}</strong>
          {path.benefits && <div>收益：{path.benefits}</div>}
          {path.costs && <div>代价：{path.costs}</div>}
          {path.next_step && <div>下一步：{path.next_step}</div>}
        </li>)}</ul>
        {result.recommendation && <p>{result.recommendation}</p>}
        <button type="button" className="secondary" onClick={() => {
          setSaveError("");
          void adoptModelDecisionAnalysis(task, result).then(() => {
            setSaveError("");
            finish();
          }, (cause: unknown) => setSaveError(errorMessage(cause)));
        }}>保存为决策分析报告</button>
      </>} />
  </details>;
}

function PlanningBody({ week, weekEnd, linkedPlan, linkedAction }: {
  week: string; weekEnd: string; linkedPlan: string | null; linkedAction: string | null;
}) {
  const [goals, setGoals] = useState<PersonalGoal[]>([]);
  const [decisions, setDecisions] = useState<Awaited<ReturnType<typeof listDecisions>>>([]);
  const [plans, setPlans] = useState<PersonalPlan[]>([]);
  const [ledger, setLedger] = useState<Awaited<ReturnType<typeof readLedger>> | null>(null);
  const [candidates, setCandidates] = useState<Record<string, DecisionCandidate>>({});
  const [hasDemoCandidate, setHasDemoCandidate] = useState(false);
  const [hasModelConsent, setHasModelConsent] = useState(false);
  const [draftIssues, setDraftIssues] = useState<Record<string, string[]>>({});
  const [rows, setRows] = useState<DraftRow[]>([]);
  const [editingPlan, setEditingPlan] = useState<PersonalPlan | null>(null);
  const [selected, setSelected] = useState<string[]>([]);
  const [claims, setClaims] = useState<SourceChoice[]>([]);
  const [horizonWeeks, setHorizonWeeks] = useState(8);
  const claimIds = sourceIds(claims, "claim");
  const versions = claimVersions(claims);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [refresh, setRefresh] = useState(0);
  const sourceReview = usePendingSources(refresh);
  const [busy, setBusy] = useState(false);
  const running = useRef(false);
  const receiveModelCandidate = useCallback((id: string, candidate: DecisionCandidate | null) => {
    setCandidates((current) => {
      if (candidate) return { ...current, [id]: candidate };
      const next = { ...current };
      delete next[id];
      return next;
    });
  }, []);

  useEffect(() => {
    const controller = new AbortController();
    void Promise.all([
      listGoals(controller.signal), listDecisions(controller.signal),
      listPlans(week, controller.signal), readLedger(week),
      readDecisionCandidateCapability(controller.signal)
        .catch(() => ({ offline_demo: false, task_consent: false })),
    ]).then(async ([goalList, decisionList, planList, ledgerView, capability]) => {
      if (linkedPlan && !planList.some((plan) => plan.id === linkedPlan)) {
        const source = await readPlan(linkedPlan).catch(() => null);
        if (source?.week_start === week) planList.push(source);
      }
      if (controller.signal.aborted) return;
      setGoals(goalList);
      setDecisions(decisionList);
      setPlans(planList);
      setLedger(ledgerView);
      setHasDemoCandidate(capability.offline_demo);
      setHasModelConsent(Boolean(capability.task_consent));
      setCandidates({});
      setError("");
    }, (failure) => {
      if (!controller.signal.aborted) setError(errorMessage(failure));
    });
    return () => controller.abort();
  }, [week, refresh, linkedPlan]);

  async function run(action: () => Promise<unknown>, message: string) {
    if (running.current) return false;
    running.current = true;
    setBusy(true);
    setError("");
    setNotice("");
    try {
      await action();
      setNotice(message);
      setRefresh((value) => value + 1);
      return true;
    } catch (failure) {
      setError(errorMessage(failure));
      return false;
    } finally {
      running.current = false;
      setBusy(false);
    }
  }

  async function loadCandidate(decisionId: string) {
    setError("");
    setNotice("");
    try {
      const candidate = await proposeDecisionCandidate(decisionId);
      setCandidates((current) => ({ ...current, [decisionId]: candidate }));
      setNotice("候选仅供参考，不会替你保存决定。");
    } catch (failure) {
      setError(errorMessage(failure));
    }
  }

  async function adoptCandidate(
    decision: Awaited<ReturnType<typeof listDecisions>>[number],
    candidate: DecisionCandidate,
  ) {
    if (candidate.revision !== decision.revision) {
      setError("决策已更新，请重新生成候选。");
      return;
    }
    const selected = candidate.selected_option;
    if (!selected) {
      setError("模型未给出可靠候选，请自行比较选项后手工决定。");
      return;
    }
    await run(() => chooseDecision(decision.id, {
      revision: decision.revision,
      selected_option: selected,
      rationale: candidate.rationale,
    }), "已采用候选并保存为你确认的决定。");
  }

  async function submitGoal(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = event.currentTarget;
    const values = new FormData(form);
    const saved = await run(() => createGoal({
      request_key: crypto.randomUUID(),
      title: String(values.get("title")),
      domain: String(values.get("domain") || "personal"),
      priority: Number(values.get("priority")),
      success_criteria: String(values.get("criteria") ?? ""),
      target_date: String(values.get("target_date") || "") || null,
      status: "active",
    }), "目标已保存。");
    if (saved) form.reset();
  }

  async function submitDecision(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = event.currentTarget;
    const values = new FormData(form);
    const options = String(values.get("options")).split(/[,，]/).map((item) => item.trim()).filter(Boolean);
    const saved = await run(() => createDecision({
      request_key: crypto.randomUUID(),
      question: String(values.get("question")),
      options,
      criteria: [...new Set(String(values.get("criteria") ?? "").split(/\r?\n/)
        .map((item) => item.trim()).filter(Boolean))],
      assumptions: String(values.get("assumptions") ?? "").trim(),
    }), "决策问题已保存，请选择你自己的决定。");
    if (saved) form.reset();
  }

  async function submitPlan(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const input = {
      goal_ids: selected,
      actions: rows.map((row): PlanActionInput => ({
        ...row.previous, id: row.key, title: row.title, goal_ids: row.goalIds,
        planned_minutes: row.minutes, week_start: week, depends_on: row.dependencies,
        due_date: row.due || null, expected_outcome: row.outcome.trim(), milestone_id: row.milestoneId || null,
        origin: row.previous?.origin ?? "manual",
      })),
      revisions: revisions(null, goals, ledger),
    };
    const saved = await run(async () => {
      const draft = editingPlan
        ? await updatePlanDraft({ ...input, plan_id: editingPlan.id, revision: editingPlan.revision })
        : await savePlanDraft({ ...input, request_key: crypto.randomUUID(), week_start: week });
      setDraftIssues((current) => ({ ...current, [draft.id]: draft.conflicts }));
    }, "已保存草稿，请核对校验结果。");
    if (saved) clearPlanEditor();
  }

  function clearPlanEditor() {
    setEditingPlan(null);
    setRows([]);
    setSelected([]);
  }

  function editPlan(plan: PersonalPlan) {
    setEditingPlan(plan);
    setSelected(plan.goal_ids);
    setRows(plan.actions.map(({ actual_minutes, unknown_entries, completed, ...action }) => {
      // The input retains stable action identity and its existing dependency fields.
      void actual_minutes;
      void unknown_entries;
      void completed;
      return {
        key: action.id, title: action.title, minutes: action.planned_minutes,
        goalIds: action.goal_ids, previous: action, due: action.due_date ?? "",
        outcome: action.expected_outcome ?? "", dependencies: action.depends_on, milestoneId: action.milestone_id ?? "",
      };
    }));
  }

  const schedulable = goals.filter((goal) => goal.status === "active" || goal.status === "draft");

  return <>
    <section className={layout.budget} aria-label="本周时间安排">
      <div className={layout.budgetTop}>
        <div>
          <p>{week} 至 {shiftCalendarDay(weekEnd, -1)}</p>
        </div>
        <Link href={`/week?week=${week}`}>设置本周可用时间与目标 ↗</Link>
      </div>
      {ledger && <>
        <dl className={layout.metrics}>
          <div><dt>本周可用时间</dt><dd>{ledger.capacity_minutes === null ? "未设置" : `${ledger.capacity_minutes} 分钟`}</dd></div>
          <div><dt>实际投入</dt><dd>{ledger.spent_minutes} 分钟</dd></div>
          <div><dt>计划预留</dt><dd>{ledger.reserved_minutes} 分钟</dd></div>
          <div><dt>还可安排</dt><dd>{ledger.available_minutes === null ? "待设置" : `${ledger.available_minutes} 分钟`}</dd></div>
        </dl>
        {Object.keys(ledger.day_minutes ?? {}).length > 0 && <details>
          <summary>每天可安排时间</summary>
          <ul>{Object.entries(ledger.day_minutes ?? {}).sort(([a], [b]) => a.localeCompare(b)).map(([day, amount]) =>
            <li key={day}>{day} · {amount} 分钟可安排</li>)}</ul>
        </details>}
        {ledger.needs_replan && <p role="status" className={layout.overbooked}>已超出本周可用时间，请调整未执行的行动。</p>}
      </>}
    </section>
    <SavedStageRoutes goals={goals} refresh={refresh} />
    {hasModelConsent && <section className={styles.panel} aria-label="AI 方案比较">
      <h2>AI 方案比较</h2>
      <p>在下方勾选 1 至 6 个目标。编辑当前草稿或暂停版本时，方案会保留已投入的行动。</p>
      <h3>阶段路线（4–12 周）</h3>
      <p>未来周只作为条件建议；只有采纳的「本周行动」会进入本周可用时间校验。</p>
      <label>阶段周期（周）<input type="number" min={4} max={12} required value={horizonWeeks}
        onChange={(event) => setHorizonWeeks(Number(event.target.value) || 8)} /></label>
      <PersonalModelTask<StagePlanResult>
        key={`stage:${week}:${selected.join(",")}:${JSON.stringify(versions)}:${horizonWeeks}`}
        recoveryKey={`lifelens:stage-plan:${week}`}
        label="预览阶段规划资料"
        selection={ledger && selected.length >= 1 && selected.length <= 6
          && selected.every((id) => !sourceReview.find("goal", id))
          ? { operation: "stage_plan_analysis", week, horizon_weeks: horizonWeeks, goal_ids: selected,
            claim_ids: claimIds, claim_versions: versions } : null}
        render={(task, result, finish) => <>
          <ol className={styles.list}>
            {result.options.map((option, index) => <li key={index}>
              <strong>{option.title}</strong> · 当前周校验：{option.feasibility ?? "needs_input"}
              <p>重点：{option.focus}</p>
              <p>取舍：{option.tradeoff}</p>
              <ul>{option.milestones.map((milestone, position) => <li key={position}>
                里程碑 {milestone.due_week ?? "待定"} · {milestone.title}
                {milestone.outcome && <p>验收成果 · {milestone.outcome}</p>}
              </li>)}</ul>
              <ul>{option.first_week_actions.map((action, position) => <li key={position}>
                本周候选：{action.title} · {action.minutes} 分钟
              </li>)}</ul>
              {!!option.conflicts?.length && <p>{option.conflicts.join("；")}</p>}
              <button type="button" className="secondary" disabled={busy || option.feasibility !== "feasible"}
                onClick={() => void run(() => adoptModelStagePlan(task, result, index),
                  "路线已保存为报告，本周行动已生成草稿。").then((saved) => {
                  if (saved) { finish(); clearPlanEditor(); }
                })}>采纳为阶段路线并生成本周草稿</button>
            </li>)}
          </ol>
        </>} />
      <PlanningClaims selected={claims} onChange={setClaims} />
      <PersonalModelTask<PlanningOptions>
        key={`${week}:${editingPlan?.id}:${ledger?.revision}:${ledger?.capacity_revision}:${selected.join(",")}:${JSON.stringify(versions)}`}
        recoveryKey={`lifelens:planning:${week}`}
        label="预览规划资料"
        selection={ledger && selected.length >= 1 && selected.length <= 6
          && selected.every((id) => !sourceReview.find("goal", id))
          ? { operation: "plan_options", week, goal_ids: selected, plan_id: editingPlan?.id,
            claim_ids: claimIds, claim_versions: versions } : null}
        render={(task, result, finish) => <>
          {!!result.pinned_actions.length && <p>保留已有投入的行动及其前置{" "}
            {result.pinned_actions.map((item) => item.title).join("、")}
          </p>}
          <ol className={styles.list}>
          {result.options.map((option, index) => <li key={index}>
            <strong>{option.title} · {option.total_minutes} 分钟</strong>
            {index === 0 && <p>投入最少的候选</p>}
            <p>{option.tradeoff}</p>
            {option.assumptions.map((item) => <p key={item}>假设 · {item}</p>)}
            <ul>{option.actions.map((item, position) => <li key={position}>
              {item.title} · {item.minutes} 分钟
            </li>)}</ul>
            {option.conflicts.map((item) => <p key={item}>{item}</p>)}
            <button type="button" className="secondary" disabled={busy || option.feasibility !== "feasible"}
              onClick={() => void run(() => adoptModelPlan(task, result, index),
                "方案已保存为草稿，可调整后再激活。").then((saved) => {
                if (saved) {
                  finish();
                  clearPlanEditor();
                }
              })}>
              保存为计划草稿
            </button>
          </li>)}
          </ol>
        </>}
      />
    </section>}
    {error && <p role="alert" className={styles.error}>{error}{" "}
      <button type="button" className="secondary" disabled={busy}
        onClick={() => setRefresh((count) => count + 1)}>重新读取</button></p>}
    {notice && <p role="status">{notice}</p>}

    <div className={`${styles.columns} ${layout.columns}`}>
      <section className={styles.panel} aria-label="目标">
        <h2>我的目标</h2>
        {goals.length === 0 && (
          <p className={styles.muted}>
            还没有目标。在右侧表单写下一个具体、可验收的目标和期望日期，保存后会出现在这里，并可以拆成本周行动。
          </p>
        )}
        <ul className={styles.list}>{goals.map((goal) => <li key={goal.id} id={`goal-${goal.id}`}>
          <strong>{goal.title}</strong> · 优先级 {goal.priority} · {statusLabels[goal.status] ?? goal.status}
          <SourceReview source={sourceReview.find("goal", goal.id)} revision={goal.revision}
            disabled={busy} onConfirmed={sourceReview.clear} />
          {sourceReview.find("goal", goal.id) && plans.some((plan) => plan.goal_ids.includes(goal.id)) &&
            <ul className={styles.list} aria-label="本周关联计划">
              {plans.filter((plan) => plan.goal_ids.includes(goal.id)).map((plan) => <li key={plan.id}>
                <Link href={`#plan-${plan.id}`}>{plan.week_start} · 版本 {plan.revision} · {statusLabels[plan.status]}</Link>
              </li>)}
            </ul>}
          <GoalMilestones key={`milestones:${goal.revision}`} goal={goal} onRun={run} />
          <details key={goal.revision}>
            <summary>编辑目标</summary>
            <form className={styles.form} onSubmit={(event) => {
              event.preventDefault();
              const values = new FormData(event.currentTarget);
              void run(() => updateGoal(goal.id, {
                revision: goal.revision, title: String(values.get("title")),
                priority: Number(values.get("priority")), status: String(values.get("status")),
                success_criteria: String(values.get("criteria")),
                target_date: String(values.get("target_date") || "") || null,
              }), "目标已更新。");
            }}>
              <label>目标名称<input name="title" defaultValue={goal.title} required maxLength={500} /></label>
              <label>优先级<input name="priority" type="number" min={1} max={5} defaultValue={goal.priority} required /></label>
              <label>成功标准<textarea name="criteria" defaultValue={goal.success_criteria} maxLength={2000} /></label>
              <label>目标日期<input name="target_date" type="date" defaultValue={goal.target_date ?? ""} /></label>
              <label>状态<select name="status" defaultValue={goal.status}>
                <option value="draft">草稿</option><option value="active">进行中</option>
                <option value="paused">暂停</option><option value="completed">已完成</option>
                <option value="cancelled">已取消</option>
              </select></label>
              <button type="submit">保存目标修改</button>
              <button type="button" className="secondary" onClick={() => {
                if (window.confirm("删除此目标及引用它的派生报告？")) {
                  void run(() => deleteGoal(goal.id, goal.revision), "目标已删除。");
                }
              }}>隐私删除目标</button>
            </form>
          </details>
        </li>)}</ul>
        <form className={styles.form} onSubmit={(event) => { void submitGoal(event); }}>
          <label>目标名称<input name="title" required maxLength={500} /></label>
          <label>领域<select name="domain" defaultValue="personal">
            <option value="personal">个人成长</option>
            <option value="career">职业</option>
            <option value="learning">学习</option>
            <option value="life">日常生活</option>
          </select></label>
          <label>优先级<input name="priority" type="number" min={1} max={5} defaultValue={1} /></label>
          <label>成功标准<textarea name="criteria" rows={2} maxLength={2000} /></label>
          <label>目标日期<input name="target_date" type="date" /></label>
          <button type="submit">保存目标</button>
        </form>
      </section>

      <section className={styles.panel} aria-label="决策记录">
        <h2>决策记录</h2>
        <ul className={styles.list}>{decisions.map((decision) => <li key={decision.id}
          id={`decision-${decision.id}`}>
          <strong>{decision.question}</strong>
          <SourceReview source={sourceReview.find("decision", decision.id)} revision={decision.revision}
            disabled={busy} onConfirmed={sourceReview.clear} />
          <div>{decision.options.join(" / ")}</div>
          {decision.criteria.length > 0 && <p>比较标准 · {decision.criteria.join("、")}</p>}
          {decision.assumptions && <p>条件与假设 · {decision.assumptions}</p>}
          {decision.selected_option
            ? <p>已决定：{decision.selected_option}（{decision.rationale || "未填写理由"}）</p>
            : <form className={styles.form} onSubmit={(event) => {
              event.preventDefault();
              const values = new FormData(event.currentTarget);
              void run(() => chooseDecision(decision.id, {
                revision: decision.revision,
                selected_option: String(values.get("option")),
                rationale: String(values.get("rationale") ?? ""),
              }), "决定已保存。");
            }}>
              <label>我的选择<select name="option" required>{decision.options.map((option) =>
                <option key={option} value={option}>{option}</option>)}</select></label>
              <label>理由<textarea name="rationale" rows={2} maxLength={2000} /></label>
              <button type="submit">保存决定</button>
              {hasDemoCandidate
                ? <button type="button" className="secondary"
                  onClick={() => void loadCandidate(decision.id)}>查看离线演示候选</button>
                : hasModelConsent && <DecisionModelConsent
                  key={decision.revision} decisionId={decision.id}
                  onCandidate={receiveModelCandidate}
                />}
              {candidates[decision.id] && <div className={styles.extra}>
                <strong>候选：{candidates[decision.id].selected_option ?? "无可靠候选"}</strong>
                <p>{candidates[decision.id].rationale}</p>
                <small>来源：{candidates[decision.id].provider} · {candidates[decision.id].model}
                  {candidates[decision.id].fallback ? " · 模型不可用，已降级" : ""}</small>
                {candidates[decision.id].selected_option && <button type="button" className="secondary"
                  onClick={() => void adoptCandidate(decision, candidates[decision.id])}>
                  采用候选并保存决定
                </button>}
              </div>}
            </form>}
          <button type="button" className="secondary" disabled={busy} onClick={() => {
            if (window.confirm("删除这条决策以及引用它的报告，并撤销相关模型授权？")) {
              void run(() => deleteDecision(decision.id, decision.revision), "决策与相关授权已删除。");
            }
          }}>删除决策</button>
          {decision.selected_option && <DecisionFollowups key={decision.revision} decision={decision} onRun={run} />}
          <DecisionAnalysisTask decisionId={decision.id} week={week} />
        </li>)}</ul>
        <form className={styles.form} onSubmit={(event) => { void submitDecision(event); }}>
          <label>要决定的问题<input name="question" required maxLength={1000} /></label>
          <label>备选路径（逗号分隔）<input name="options" required
            placeholder="方案 A，方案 B" /></label>
          <label>比较标准（每行一项，最多 20 项）<textarea name="criteria" rows={2} maxLength={2000} /></label>
          <label>已知条件与待验证假设<textarea name="assumptions" rows={2} maxLength={2000} /></label>
          <button type="submit">新建决策</button>
        </form>
      </section>

      <section className={`${styles.panel} ${layout.mainPanel}`} aria-label="多目标计划">
        <h2>多目标计划</h2>
        {editingPlan && <p>正在为版本 {editingPlan.revision} 保存调整。</p>}
        <form className={styles.form} onSubmit={(event) => { void submitPlan(event); }}>
          <fieldset className={styles.extra}>
            <legend>关联目标</legend>
            {schedulable.length === 0 && (
              <p className={styles.muted}>还没有可排期的目标。先在上方「我的目标」里保存一个带日期的目标，再回到这里勾选并拆分行动。</p>
            )}
            {schedulable.map((goal) => <label key={goal.id} className={layout.choice}>
              <input type="checkbox" checked={selected.includes(goal.id)}
                onChange={() => setSelected((current) => current.includes(goal.id)
                  ? current.filter((id) => id !== goal.id) : [...current, goal.id])} />
              <span>{goal.title}</span>
            </label>)}
          </fieldset>
          {rows.map((row, index) => <fieldset key={row.key} className={styles.extra}>
            <legend>行动 {index + 1}</legend>
            <label>名称<input value={row.title} required maxLength={500}
              onChange={(event) => setRows(rows.map((item) => item.key === row.key
                ? { ...item, title: event.target.value } : item))} /></label>
            <label>预计分钟<input type="number" min={0} max={10080} value={row.minutes}
              onChange={(event) => setRows(rows.map((item) => item.key === row.key
                ? { ...item, minutes: event.target.valueAsNumber || 0 } : item))} /></label>
            <label>行动截止日期<input type="date" min={week} max={shiftCalendarDay(weekEnd, -1)} value={row.due}
              onChange={(event) => setRows(rows.map((item) => item.key === row.key
                ? { ...item, due: event.target.value } : item))} /></label>
            <label>预期成果<input maxLength={500} value={row.outcome}
              onChange={(event) => setRows(rows.map((item) => item.key === row.key
                ? { ...item, outcome: event.target.value } : item))} /></label>
            {(rows.length > 1 || row.dependencies.length > 0) && <label>前置行动（多选）
              <select multiple value={row.dependencies} onChange={(event) => {
                const dependencies = Array.from(event.target.selectedOptions, (option) => option.value);
                setRows(rows.map((item) => item.key === row.key ? { ...item, dependencies } : item));
              }}>
                {rows.filter((item) => item.key !== row.key).map((item) =>
                  <option key={item.key} value={item.key}>{item.title || "未命名行动"}</option>)}
                {row.dependencies.filter((id) => !rows.some((item) => item.key === id)).map((id) =>
                  <option key={id} value={id}>原计划中的前置行动</option>)}
              </select>
            </label>}
            <label>贡献目标（多选）<select multiple value={row.goalIds}
              onChange={(event) => setRows(rows.map((item) => item.key === row.key ? {
                ...item, goalIds: Array.from(event.target.selectedOptions).map((option) => option.value),
              } : item))}>
              {schedulable.map((goal) => <option key={goal.id} value={goal.id}>{goal.title}</option>)}
            </select></label>
            {(row.milestoneId || goals.some((goal) => row.goalIds.includes(goal.id) && goal.milestones?.length)) &&
              <label>关联里程碑<select value={row.milestoneId ?? ""} onChange={(event) => {
                setRows(rows.map((item) => item.key === row.key ? { ...item, milestoneId: event.target.value } : item));
              }}>
                <option value="">由目标直接安排</option>
                {goals.filter((goal) => row.goalIds.includes(goal.id)).flatMap((goal) => (goal.milestones ?? [])
                  .map((item) => <option key={goal.id + ":" + item.id} value={item.id}>{item.stage} · {item.title}</option>))}
                {row.milestoneId && !goals.some((goal) => row.goalIds.includes(goal.id)
                  && goal.milestones?.some((item) => item.id === row.milestoneId)) &&
                  <option value={row.milestoneId}>原里程碑 · 请重新选择</option>}
              </select></label>}
            <button type="button" className="secondary" disabled={rows.some((item) => item.dependencies.includes(row.key))}
              onClick={() => setRows(rows.filter((item) => item.key !== row.key))}>移除</button>
          </fieldset>)}
          <div className={styles.actions}>
            <button type="button" className="secondary"
              onClick={() => setRows([...rows, {
                key: crypto.randomUUID(), title: "", minutes: 60,
                goalIds: selected, due: "", outcome: "", dependencies: [],
              }])}>添加行动</button>
            <button type="submit" disabled={ledger?.capacity_minutes == null || !rows.length}>
              {editingPlan ? "保存新版本" : "校验并保存草稿"}
            </button>
            {editingPlan && <button type="button" className="secondary" onClick={clearPlanEditor}>退出编辑</button>}
          </div>
        </form>
        <PlanVersionComparison plans={plans} />
        <ul className={`${styles.list} ${layout.plans}`}>{plans.map((plan) => <li key={plan.id}
          className={layout.plan} id={`plan-${plan.id}`}>
          <div className={layout.planTitle}>
            <strong>{statusLabels[plan.status] ?? plan.status}</strong>
            <span>{plan.actions.length} 项行动 · 版本 {plan.revision}</span>
          </div>
          {plan.status === "draft" && plan.feasibility !== "feasible" && <p role="status">
            {draftIssues[plan.id]?.join("；") || "此草稿尚未通过校验，请核对本周可用时间或编辑行动。"}
          </p>}
          <div className={layout.commands}>
          {plan.status === "draft" && <button type="button" className="secondary" disabled={busy}
            onClick={() => { void run(() => activatePlan(plan.id, {
              plan_id: plan.id, revision: plan.revision,
              revisions: revisions(plan, goals, ledger),
            }), "计划已激活。"); }}>{plan.feasibility === "feasible" ? "激活" : "重新校验并激活"}</button>}
          {plan.status === "active" && <button type="button" className="secondary" disabled={busy}
            onClick={() => { void run(() => changePlanStatus(plan.id, {
              plan_id: plan.id, revision: plan.revision, status: "paused",
              revisions: revisions(plan, goals, ledger),
            }), "计划已暂停，未执行预留已释放。"); }}>暂停</button>}
          {plan.status === "paused" && <button type="button" className="secondary" disabled={busy}
            onClick={() => { void run(() => changePlanStatus(plan.id, {
              plan_id: plan.id, revision: plan.revision, status: "active",
              revisions: revisions(plan, goals, ledger),
            }), "计划已重新校验并恢复。"); }}>恢复</button>}
          {["draft", "paused"].includes(plan.status) && <button type="button" className="secondary" disabled={busy}
            onClick={() => editPlan(plan)}>编辑此版本</button>}
          {["active", "paused"].includes(plan.status) && <button type="button" className="secondary" disabled={busy}
            onClick={() => { if (window.confirm("取消这个计划？尚未执行的预留会释放。")) void run(() => changePlanStatus(plan.id, {
              plan_id: plan.id, revision: plan.revision, status: "cancelled",
              revisions: revisions(plan, goals, ledger),
            }), "计划已取消，实际投入已保留。"); }}>取消计划</button>}
          </div>
          <ul>{plan.actions.map((action) => <li key={action.id}>
            {action.title} · 预计 {action.planned_minutes} 分钟 · 已知 {action.actual_minutes} 分钟
            {action.unknown_entries ? ` · ${action.unknown_entries} 条未填分钟` : ""}
            {action.due_date && ` · 截止 ${action.due_date}`}
            {action.expected_outcome && <p>预期成果 · {action.expected_outcome}</p>}
            {goals.filter((goal) => action.goal_ids.includes(goal.id)).flatMap((goal) =>
              (goal.milestones ?? []).filter((item) => item.id === action.milestone_id).map((item) =>
                <p key={goal.id}><Link href={`#goal-${goal.id}`}>里程碑 · {item.title}</Link></p>))}
          </li>)}</ul>
          {(plan.status === "active" || plan.can_record_history) &&
            <ProgressForm key={plan.status + ":" + linkedAction} actionId={linkedAction} plan={plan} goals={goals} ledger={ledger} onRun={run} />}
          {plan.status !== "draft" && <ProgressHistory
            plan={plan} opened={linkedPlan === plan.id} onRun={run} refresh={refresh} />}
        </li>)}</ul>
      </section>

    </div>
  </>;
}

function GoalMilestones({ goal, onRun }: {
  goal: PersonalGoal;
  onRun: (action: () => Promise<unknown>, message: string) => Promise<boolean>;
}) {
  const milestones = goal.milestones ?? [];
  const [editing, setEditing] = useState<GoalMilestone>();
  const [busy, setBusy] = useState(false);
  const complete = milestones.filter((item) => item.actual_outcome).length;
  return <details className={styles.extra} open={milestones.length ? true : undefined}>
    <summary>阶段与里程碑 · {complete}/{milestones.length} 已记录成果</summary>
    <ul className={styles.list}>{milestones.map((item) => <li key={item.id}>
      <strong>{item.stage} · {item.title}</strong>{item.due_date && ` · ${item.due_date}`}
      <p>验收标准 · {item.expected_outcome}</p>
      {item.actual_outcome && <p className={styles.content}>实际成果 · {item.actual_outcome}</p>}
      <button type="button" className="secondary" disabled={busy} onClick={() => setEditing(item)}>编辑或记录成果</button>
    </li>)}</ul>
    <button type="button" className="secondary" disabled={busy || milestones.length >= 24}
      onClick={() => setEditing({ id: crypto.randomUUID(), stage: "", title: "", due_date: null,
        expected_outcome: "", actual_outcome: "" })}>添加里程碑</button>
    {editing && <form className={styles.form} key={editing.id} onSubmit={(event) => {
      event.preventDefault();
      const fields = new FormData(event.currentTarget);
      const entry = { id: editing.id, stage: String(fields.get("stage")), title: String(fields.get("title")),
        due_date: String(fields.get("due")) || null, expected_outcome: String(fields.get("expected")),
        actual_outcome: String(fields.get("actual")) };
      const next = milestones.some((item) => item.id === entry.id)
        ? milestones.map((item) => item.id === entry.id ? entry : item) : [...milestones, entry];
      setBusy(true);
      void onRun(() => updateGoal(goal.id, { revision: goal.revision, milestones: next }), "里程碑已保存。")
        .then((saved) => { if (saved) setEditing(undefined); }).finally(() => setBusy(false));
    }}>
      <label>阶段名称<input name="stage" defaultValue={editing.stage} maxLength={160} required /></label>
      <label>里程碑名称<input name="title" defaultValue={editing.title} maxLength={160} required /></label>
      <label>里程碑期限<input name="due" type="date" max={goal.target_date ?? undefined}
        defaultValue={editing.due_date ?? ""} /></label>
      <label>验收标准<textarea name="expected" defaultValue={editing.expected_outcome} maxLength={1000} required /></label>
      <label>达到标准后的实际成果<textarea name="actual" defaultValue={editing.actual_outcome}
        maxLength={1000} /></label>
      <div className={styles.actions}>
        <button type="submit" disabled={busy}>保存里程碑</button>
        <button type="button" className="secondary" disabled={busy} onClick={() => setEditing(undefined)}>取消</button>
      </div>
    </form>}
  </details>;
}

function SavedStageRoutes({ goals, refresh }: { goals: PersonalGoal[]; refresh: number }) {
  const [artifacts, setArtifacts] = useState<PersonalArtifact[]>([]);
  const [error, setError] = useState(false);
  useEffect(() => {
    let active = true;
    void listArtifacts().then((items) => {
      if (active) {
        setArtifacts(items.filter((item) => item.artifact_type === "stage_plan"));
        setError(false);
      }
    }, () => {
      if (active) setError(true);
    });
    return () => { active = false; };
  }, [refresh]);
  const routes = artifacts.flatMap((artifact) => {
    const result = artifact.content.structured as StagePlanResult | undefined;
    const option = result?.adopted_option == null ? null : result.options?.[result.adopted_option];
    return result && option ? [{ artifact, option, result }] : [];
  });
  if (error) return <p role="status">已保存阶段路线暂时无法读取。</p>;
  if (!routes.length) return null;
  return <section className={styles.panel} aria-label="已采纳阶段路线">
    <h2>已采纳阶段路线</h2>
    {routes.map(({ artifact, option, result }) => <details key={artifact.id} className={styles.extra}>
      <summary>{option.title} · {result.horizon_weeks} 周</summary>
      <p>{option.focus}</p>
      <ul>{goals.filter((goal) => artifact.source_refs.includes(goal.id)).map((goal) => <li key={goal.id}>
        <Link href={`#goal-${goal.id}`}>{goal.title}</Link>
        {goal.success_criteria && <span> · 成功标准 {goal.success_criteria}</span>}
      </li>)}</ul>
      <ol>{option.milestones.map((milestone, index) => <li key={index}>
        {milestone.due_week && `${milestone.due_week} · `}{milestone.title}
        {milestone.outcome && <p>验收成果 · {milestone.outcome}</p>}
      </li>)}</ol>
      {result.adopted_plan_id && result.adopted_week &&
        <Link href={`/planning?week=${result.adopted_week}&plan=${result.adopted_plan_id}#plan-${result.adopted_plan_id}`}>
          查看由此路线生成的周计划
        </Link>}
    </details>)}
  </section>;
}

function DecisionFollowups({ decision, onRun }: {
  decision: PersonalDecision;
  onRun: (action: () => Promise<unknown>, message: string) => Promise<boolean>;
}) {
  const request = useRef<{ payload: string; key: string } | null>(null);
  const [busy, setBusy] = useState(false);
  const today = usePersonalCalendar()?.data?.today;
  return <details className={styles.extra} open={decision.followups?.length ? true : undefined}>
    <summary>回访决定的实际结果</summary>
    {!!decision.followups?.length && <ul className={styles.list}>{decision.followups.map((item) => <li key={item.request_key}>
      <strong>{item.observed_on} · {item.choice}</strong>
      <p className={styles.content}>{item.outcome}</p>
      {item.learning && <p className={styles.content}>下次参考 · {item.learning}</p>}
    </li>)}</ul>}
    <form className={styles.form} onSubmit={(event) => {
      event.preventDefault();
      const form = event.currentTarget;
      const fields = new FormData(form);
      const data = { observed_on: String(fields.get("date")), outcome: String(fields.get("outcome")),
        learning: String(fields.get("learning")), revision: decision.revision };
      const payload = JSON.stringify(data);
      if (request.current?.payload !== payload) request.current = { payload, key: crypto.randomUUID() };
      const request_key = request.current.key;
      setBusy(true);
      void onRun(() => recordDecisionFollowup(decision.id, { ...data, request_key }), "决策回访已保存。")
        .then((saved) => { if (saved) form.reset(); })
        .finally(() => setBusy(false));
    }}>
      <label>观察日期<input name="date" type="date" required max={today} defaultValue={today} /></label>
      <label>实际发生了什么？<textarea name="outcome" rows={2} required maxLength={2000} /></label>
      <label>哪些假设得到验证？下次怎么做？<textarea name="learning" rows={2} maxLength={2000} /></label>
      <button type="submit" disabled={busy}>保存回访</button>
    </form>
  </details>;
}

function ProgressForm({ plan, goals, ledger, onRun, actionId }: {
  actionId: string | null;
  plan: PersonalPlan; goals: PersonalGoal[];
  ledger: Awaited<ReturnType<typeof readLedger>> | null;
  onRun: (action: () => Promise<unknown>, message: string) => Promise<boolean>;
}) {
  const keyRef = useRef<{ payload: string; key: string } | null>(null);
  const [pending, setPending] = useState(false);
  const historical = plan.status !== "active";
  const lastDay = shiftCalendarDay(plan.week_end, -1);
  const today = todayInZone(plan.time_zone);
  const defaultDate = today >= plan.week_start && today <= lastDay ? today : plan.week_start;
  const selected = plan.actions.find((action) => action.id === actionId)?.id;
  return <details className={styles.extra} open={selected ? true : undefined}>
    <summary>{historical ? "补记历史投入" : "记录实际投入"}</summary>
    {historical && <p>补记会更新这一周的实际投入。计划保留当前状态。</p>}
    <form className={styles.form} onSubmit={(event) => {
      event.preventDefault();
      const form = event.currentTarget;
      const values = new FormData(form);
      const actionId = String(values.get("action"));
      const fields = progressFields(values);
      const fingerprint = JSON.stringify([actionId, fields]);
      if (keyRef.current?.payload !== fingerprint) {
        keyRef.current = { payload: fingerprint, key: crypto.randomUUID() };
      }
      const requestKey = keyRef.current.key;
      setPending(true);
      void onRun(() => logPlanProgress(plan.id, {
        plan_id: plan.id, revision: plan.revision, request_key: requestKey,
        action_id: actionId,
        ...fields,
        historical,
        revisions: revisions(plan, goals, ledger),
      }), "实际投入已保存。").then((saved) => {
        if (saved) {
          keyRef.current = null;
          form.reset();
        }
        setPending(false);
      });
    }}>
      <label>行动<select name="action" required defaultValue={selected}>{plan.actions.map((action) =>
        <option key={action.id} value={action.id}>{action.title}</option>)}</select></label>
      <label>日期<input name="date" type="date" required min={plan.week_start} max={lastDay} defaultValue={defaultDate} /></label>
      <label>实际分钟（留空表示未知）<input name="minutes" type="number" min={0} max={60000} /></label>
      <label>结果备注<textarea name="outcome" rows={2} maxLength={2000} /></label>
      <label className={layout.choice}><input name="completed" type="checkbox" /> <span>标记完成</span></label>
      <button type="submit" disabled={pending || !plan.actions.length}>保存投入</button>
    </form>
  </details>;
}

function progressFields(values: FormData): PlanProgressFields {
  return {
    occurred_on: String(values.get("date")),
    actual_minutes: String(values.get("minutes")) ? Number(values.get("minutes")) : null,
    outcome: String(values.get("outcome") ?? ""),
    completed: values.get("completed") === "on",
  };
}

function ProgressHistory({ plan, opened, onRun, refresh }: {
  plan: PersonalPlan;
  opened: boolean;
  onRun: (action: () => Promise<unknown>, message: string) => Promise<boolean>;
  refresh: number;
}) {
  const [expanded, setExpanded] = useState(opened);
  const [loads, setLoads] = useState(0);
  const [offset, setOffset] = useState(0);
  const [result, setResult] = useState<{ items: PlanProgressEntry[]; error: string } | null>(null);
  const [pending, setPending] = useState(false);
  const lastEdit = useRef<{ payload: string; key: string } | null>(null);
  useEffect(() => {
    if (!expanded) return;
    const controller = new AbortController();
    void listPlanProgress(plan.id, offset, controller.signal).then((items) => {
      if (!controller.signal.aborted) setResult({ items, error: "" });
    }, (error) => {
      if (!controller.signal.aborted) setResult({ items: [], error: errorMessage(error) });
    });
    return () => controller.abort();
  }, [expanded, plan.id, offset, refresh, loads]);

  async function amend(log: PlanProgressEntry, entry: PlanProgressFields | null) {
    const keyContent = JSON.stringify([log.id, log.revision, entry]);
    if (lastEdit.current?.payload !== keyContent) {
      lastEdit.current = { payload: keyContent, key: crypto.randomUUID() };
    }
    const requestKey = lastEdit.current.key;
    setPending(true);
    const saved = await onRun(() => amendPlanProgress(log.plan_id, log.id, {
      request_key: requestKey, revision: log.revision, ledger_revision: plan.ledger_revision, entry,
    }), entry ? "投入已更正，本周统计已重新计算。" : "投入已撤回，保留更正记录。");
    if (saved) lastEdit.current = null;
    setPending(false);
  }

  return <details className={styles.extra} open={expanded} onToggle={(event) => {
    setExpanded(event.currentTarget.open);
  }}>
    <summary>投入明细与更正</summary>
    {!result && <p role="status">正在读取投入明细…</p>}
    {result?.error && <p role="alert">{result.error}{" "}
      <button type="button" className="secondary" onClick={() => setLoads((count) => count + 1)}>重试</button>
    </p>}
    {result && !result.error && !result.items.length && <p>这一页没有投入记录。</p>}
    <ul className={styles.list}>{result?.items.slice(0, 30).map((log) => <li key={log.id}>
      <strong>{log.action_title}</strong> · {log.occurred_on} · {log.actual_minutes === null ? "分钟未知" : `${log.actual_minutes} 分钟`}
      {log.completed && " · 已完成"}{log.withdrawn && " · 已撤回"}
      {log.outcome && <p className={styles.content}>{log.outcome}</p>}
      {!log.withdrawn && <details key={log.revision}>
        <summary>更正这条投入</summary>
        <form className={styles.form} onSubmit={(event) => {
          event.preventDefault();
          void amend(log, progressFields(new FormData(event.currentTarget)));
        }}>
          <label>投入日期<input name="date" type="date" required
            min={plan.week_start} max={shiftCalendarDay(plan.week_end, -1)} defaultValue={log.occurred_on} /></label>
          <label>实际分钟<input name="minutes" type="number" min={0} max={60000} defaultValue={log.actual_minutes ?? ""} /></label>
          <label>结果备注<textarea name="outcome" maxLength={2000} defaultValue={log.outcome} /></label>
          <label className={layout.choice}>
            <input name="completed" type="checkbox" defaultChecked={log.completed} /> <span>标记完成</span>
          </label>
          <div className={styles.actions}>
            <button type="submit" disabled={pending}>保存更正</button>
            <button type="button" className="secondary" disabled={pending} onClick={() => {
              if (window.confirm("撤回这条投入？本周统计会重新计算。")) void amend(log, null);
            }}>撤回这条投入</button>
          </div>
        </form>
      </details>}
    </li>)}</ul>
    <div className={styles.actions}>
      {offset > 0 && <button type="button" className="secondary" onClick={() => setOffset(offset - 30)}>上一页</button>}
      {result && result.items.length > 30 && <button type="button" className="secondary"
        onClick={() => setOffset(offset + 30)}>下一页</button>}
    </div>
  </details>;
}
