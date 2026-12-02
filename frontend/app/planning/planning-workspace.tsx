"use client";

import { SiteHeader } from "@/components/site-chrome";
import {
  activatePlan, changePlanStatus, chooseDecision, createDecision, createGoal, deleteGoal,
  listDecisions, listGoals, listPlans, logPlanProgress, proposeDecisionCandidate,
  readLedger, savePlanDraft, updateGoal, updatePlanDraft,
  type DecisionCandidate, type PersonalGoal, type PersonalPlan, type PlanActionInput, type PlanRevisions,
} from "@/lib/api";
import { useEffect, useRef, useState, type FormEvent } from "react";
import styles from "../records/records.module.css";

function localDay() {
  const now = new Date();
  return [now.getFullYear(), now.getMonth() + 1, now.getDate()]
    .map((part) => String(part).padStart(2, "0")).join("-");
}

function shiftDay(day: string, offset: number) {
  const date = new Date(`${day}T12:00:00Z`);
  date.setUTCDate(date.getUTCDate() + offset);
  return date.toISOString().slice(0, 10);
}

function mondayOf(day: string) {
  const weekday = new Date(`${day}T12:00:00Z`).getUTCDay();
  return shiftDay(day, -((weekday + 6) % 7));
}

function errorMessage(error: unknown) {
  return error instanceof Error ? error.message : "操作失败，请重试。";
}

type DraftRow = {
  key: string; title: string; minutes: number; goalIds: string[]; previous?: PlanActionInput;
};

export function PlanningWorkspace() {
  return <main className="site-page">
    <SiteHeader active="planning" />
    <div className={styles.workspace}>
      <header className={styles.title}><h1>目标与计划</h1></header>
      <PlanningBody />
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

function PlanningBody() {
  const [week, setWeek] = useState(() => mondayOf(localDay()));
  const [goals, setGoals] = useState<PersonalGoal[]>([]);
  const [decisions, setDecisions] = useState<Awaited<ReturnType<typeof listDecisions>>>([]);
  const [plans, setPlans] = useState<PersonalPlan[]>([]);
  const [ledger, setLedger] = useState<Awaited<ReturnType<typeof readLedger>> | null>(null);
  const [candidates, setCandidates] = useState<Record<string, DecisionCandidate>>({});
  const [rows, setRows] = useState<DraftRow[]>([]);
  const [editingPlan, setEditingPlan] = useState<PersonalPlan | null>(null);
  const [selected, setSelected] = useState<string[]>([]);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [refresh, setRefresh] = useState(0);

  useEffect(() => {
    const controller = new AbortController();
    void Promise.all([
      listGoals(controller.signal), listDecisions(controller.signal),
      listPlans(week, controller.signal), readLedger(week),
    ]).then(([goalList, decisionList, planList, ledgerView]) => {
      if (controller.signal.aborted) return;
      setGoals(goalList);
      setDecisions(decisionList);
      setPlans(planList);
      setLedger(ledgerView);
      setCandidates({});
      setError("");
    }, (failure) => {
      if (!controller.signal.aborted) setError(errorMessage(failure));
    });
    return () => controller.abort();
  }, [week, refresh]);

  async function run(action: () => Promise<unknown>, message: string) {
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
    await run(() => createDecision({
      request_key: crypto.randomUUID(),
      question: String(values.get("question")),
      options,
      criteria: [],
    }), "决策问题已保存，请选择你自己的决定。");
    form.reset();
  }

  async function submitPlan(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const input = {
      goal_ids: selected,
      actions: rows.map((row): PlanActionInput => ({
        ...row.previous, id: row.previous?.id ?? null, title: row.title, goal_ids: row.goalIds,
        planned_minutes: row.minutes, week_start: week, depends_on: row.previous?.depends_on ?? [],
        due_date: row.previous?.due_date ?? null, origin: row.previous?.origin ?? "manual",
      })),
      revisions: revisions(null, goals, ledger),
    };
    const saved = await run(() => editingPlan
      ? updatePlanDraft({ ...input, plan_id: editingPlan.id, revision: editingPlan.revision })
      : savePlanDraft({ ...input, request_key: crypto.randomUUID(), week_start: week }),
    "计划草稿已校验并保存。");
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
    setRows(plan.actions.map(({ actual_minutes, completed, ...action }) => {
      // The input retains stable action identity and its existing dependency fields.
      void actual_minutes;
      void completed;
      return {
        key: action.id, title: action.title, minutes: action.planned_minutes,
        goalIds: action.goal_ids, previous: action,
      };
    }));
  }

  const schedulable = goals.filter((goal) => goal.status === "active" || goal.status === "draft");
  const activePlans = plans.filter((plan) => plan.status === "active");

  return <>
    <label>规划周 <input type="date" value={week} onChange={(event) => {
      if (event.target.value) {
        setWeek(mondayOf(event.target.value));
        clearPlanEditor();
      }
    }} /></label>
    <p>从 {week} 至 {shiftDay(week, 6)} · 周容量 {ledger?.capacity_minutes ?? "未设置"} 分钟</p>
    <p>请在每周计划页先保存周容量；共享余量由周计划与已激活计划共同计算。</p>
    {error && <p role="alert" className={styles.error}>{error}</p>}
    {notice && <p role="status">{notice}</p>}

    <div className={styles.columns}>
      <section className={styles.panel} aria-label="目标">
        <h2>我的目标</h2>
        <ul className={styles.list}>{goals.map((goal) => <li key={goal.id} id={`goal-${goal.id}`}>
          {goal.title} · 优先级 {goal.priority} · {goal.status} · 版本 {goal.revision}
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
                if (window.confirm("删除此目标及引用它的派生产物？")) {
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
        <ul className={styles.list}>{decisions.map((decision) => <li key={decision.id}>
          <strong>{decision.question}</strong>
          <div>{decision.options.join(" / ")}</div>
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
              <button type="button" className="secondary"
                onClick={() => void loadCandidate(decision.id)}>生成候选建议</button>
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
        </li>)}</ul>
        <form className={styles.form} onSubmit={(event) => { void submitDecision(event); }}>
          <label>要决定的问题<input name="question" required maxLength={1000} /></label>
          <label>备选路径（逗号分隔）<input name="options" required
            placeholder="方案 A，方案 B" /></label>
          <button type="submit">新建决策</button>
        </form>
      </section>

      <section className={styles.panel} aria-label="多目标计划">
        <h2>多目标计划</h2>
        <p>共享余量 {ledger?.capacity_minutes === null || !ledger ? "未设置" :
          ledger.available_minutes} 分钟</p>
        {editingPlan && <p>正在为版本 {editingPlan.revision} 保存调整。</p>}
        <form className={styles.form} onSubmit={(event) => { void submitPlan(event); }}>
          <fieldset className={styles.extra}>
            <legend>关联目标</legend>
            {schedulable.length === 0 && <p>请先添加可排期的目标。</p>}
            {schedulable.map((goal) => <label key={goal.id}>
              <input type="checkbox" checked={selected.includes(goal.id)}
                onChange={() => setSelected((current) => current.includes(goal.id)
                  ? current.filter((id) => id !== goal.id) : [...current, goal.id])} />
              {goal.title}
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
            <label>贡献目标（多选）<select multiple value={row.goalIds}
              onChange={(event) => setRows(rows.map((item) => item.key === row.key ? {
                ...item, goalIds: Array.from(event.target.selectedOptions).map((option) => option.value),
              } : item))}>
              {schedulable.map((goal) => <option key={goal.id} value={goal.id}>{goal.title}</option>)}
            </select></label>
            <button type="button" className="secondary"
              onClick={() => setRows(rows.filter((item) => item.key !== row.key))}>移除</button>
          </fieldset>)}
          <div className={styles.actions}>
            <button type="button" className="secondary"
              onClick={() => setRows([...rows, {
                key: crypto.randomUUID(), title: "", minutes: 60,
                goalIds: selected,
              }])}>添加行动</button>
            <button type="submit" disabled={ledger?.capacity_minutes == null || !rows.length}>
              {editingPlan ? "保存新版本" : "校验并保存草稿"}
            </button>
            {editingPlan && <button type="button" className="secondary" onClick={clearPlanEditor}>退出编辑</button>}
          </div>
        </form>
        <ul className={styles.list}>{plans.map((plan) => <li key={plan.id}>
          {plan.week_start} · {plan.status} · {plan.actions.length} 项行动 · 版本 {plan.revision}
          {plan.conflicts.length > 0 && <p role="alert">{plan.conflicts.join("；")}</p>}
          {plan.status === "draft" && <button type="button" className="secondary"
            onClick={() => { void run(() => activatePlan(plan.id, {
              plan_id: plan.id, revision: plan.revision,
              revisions: revisions(plan, goals, ledger),
            }), "计划已激活。"); }}>激活</button>}
          {plan.status === "active" && <span> · 已使用 {plan.spent_minutes} / 预留 {plan.reserved_minutes} 分钟</span>}
          {plan.status === "active" && <button type="button" className="secondary"
            onClick={() => { void run(() => changePlanStatus(plan.id, {
              plan_id: plan.id, revision: plan.revision, status: "paused",
              revisions: revisions(plan, goals, ledger),
            }), "计划已暂停，未执行预留已释放。"); }}>暂停</button>}
          {plan.status === "paused" && <button type="button" className="secondary"
            onClick={() => { void run(() => changePlanStatus(plan.id, {
              plan_id: plan.id, revision: plan.revision, status: "active",
              revisions: revisions(plan, goals, ledger),
            }), "计划已重新校验并恢复。"); }}>恢复</button>}
          {["draft", "paused"].includes(plan.status) && <button type="button" className="secondary"
            onClick={() => editPlan(plan)}>编辑此版本</button>}
          {["active", "paused"].includes(plan.status) && <button type="button" className="secondary"
            onClick={() => { void run(() => changePlanStatus(plan.id, {
              plan_id: plan.id, revision: plan.revision, status: "cancelled",
              revisions: revisions(plan, goals, ledger),
            }), "计划已取消，实际投入已保留。"); }}>取消计划</button>}
          <ul>{plan.actions.map((action) => <li key={action.id}>
            {action.title} · 预计 {action.planned_minutes} 分钟 · 已投入 {action.actual_minutes} 分钟
          </li>)}</ul>
        </li>)}</ul>
      </section>

      {activePlans.map((plan) => <ProgressForm key={plan.id} plan={plan} goals={goals} ledger={ledger} onRun={run} />)}
    </div>
  </>;
}

function ProgressForm({ plan, goals, ledger, onRun }: {
  plan: PersonalPlan; goals: PersonalGoal[];
  ledger: Awaited<ReturnType<typeof readLedger>> | null;
  onRun: (action: () => Promise<unknown>, message: string) => Promise<boolean>;
}) {
  const keyRef = useRef<string | null>(null);
  return <section className={styles.panel} aria-label="实际行动">
    <h2>记录实际投入</h2>
    <p>真实投入不会被拒绝；超支会标记需要重新规划，历史记录保留。</p>
    <form className={styles.form} onSubmit={(event) => {
      event.preventDefault();
      const values = new FormData(event.currentTarget);
      keyRef.current ??= crypto.randomUUID();
      const requestKey = keyRef.current;
      void onRun(() => logPlanProgress(plan.id, {
        plan_id: plan.id, revision: plan.revision, request_key: requestKey,
        action_id: String(values.get("action")),
        occurred_on: String(values.get("date")),
        actual_minutes: String(values.get("minutes")) === ""
          ? null : Number(values.get("minutes")),
        outcome: String(values.get("outcome") ?? ""),
        completed: values.get("completed") === "on",
        revisions: revisions(plan, goals, ledger),
      }).then(() => {
        keyRef.current = null;
      }), "实际投入已保存。");
    }}>
      <label>行动<select name="action" required>{plan.actions.map((action) =>
        <option key={action.id} value={action.id}>{action.title}</option>)}</select></label>
      <label>日期<input name="date" type="date" required defaultValue={localDay()} /></label>
      <label>实际分钟（留空表示未知）<input name="minutes" type="number" min={0} max={60000} /></label>
      <label>结果备注<textarea name="outcome" rows={2} maxLength={2000} /></label>
      <label><input name="completed" type="checkbox" /> 标记完成</label>
      <button type="submit">保存投入</button>
    </form>
  </section>;
}
