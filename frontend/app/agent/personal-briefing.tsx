"use client";

import Link from "next/link";
import { useEffect, useState, type FormEvent } from "react";
import { PersonalModelTask, usePersonalModelCapabilities } from "@/components/personal-model-task";
import { PlanningClaims } from "@/components/planning-claims";
import { usePersonalSessionRevision } from "@/lib/use-personal-session";
import { usePersonalCalendar } from "@/lib/personal-calendar";
import {
  adoptModelPlan, listGoals, listPersonalRecords, searchPersonalSources,
  type PersonalBrief, type PersonalGoal, type PersonalModelSelection, type PersonalRankingOperation,
  type PersonalRecord, type PersonalSourceCandidate, type PlanningOptions,
} from "@/lib/api";
import { desktopServer } from "@/lib/desktop";
import styles from "../records/records.module.css";

export function PersonalBriefing({ userId }: { userId: string }) {
  const { available, ranking } = usePersonalModelCapabilities();
  const revision = usePersonalSessionRevision();
  const recovery = JSON.stringify(["lifelens-personal-assistant", desktopServer(), userId]);
  return <BriefingLoader key={`${recovery}:${revision}`}
    recovery={recovery} available={available} ranking={ranking} />;
}

type AssistantSettings = { recovery: string; available: boolean; ranking: PersonalRankingOperation[] };

function BriefingLoader(settings: AssistantSettings) {
  const [open, setOpen] = useState(false);
  return <details className={styles.panel} id="personal-assistant" open={open}
    onToggle={(event) => setOpen(event.currentTarget.open)}>
    <summary>个人助手</summary>
    {open && (settings.available || settings.ranking.length
      ? <BriefingForm {...settings} />
      : <div className={styles.extra}>
        <p>模型尚未配置，不会自动发送资料。你仍可先导入记录、核对个人档案和手工安排计划。</p>
        <div className={styles.actions}>
          <Link href="/import">导入资料</Link>
          <Link href="/profile">查看个人档案</Link>
          <Link href="/planning">手工计划</Link>
          <Link href="/settings">模型设置</Link>
        </div>
      </div>)}
  </details>;
}

function BriefingForm({ recovery, available, ranking }: AssistantSettings) {
  const [weekDay, setWeekDay] = useState("");
  const calendar = usePersonalCalendar(weekDay || undefined);
  const [records, setRecords] = useState<PersonalRecord[]>([]);
  const [goals, setGoals] = useState<PersonalGoal[]>([]);
  const [sources, setSources] = useState<PersonalSourceCandidate[]>([]);
  const [sourceTotal, setSourceTotal] = useState(0);
  const [sourceOffset, setSourceOffset] = useState(0);
  const [sourceQuery, setSourceQuery] = useState("");
  const [error, setError] = useState("");
  const [selection, setSelection] = useState<PersonalModelSelection | null>(null);
  const [planning, setPlanning] = useState<Extract<PersonalModelSelection, { operation: "plan_options" }> | null>(null);
  const [planningClaims, setPlanningClaims] = useState<string[]>([]);
  const [rankSelection, setRankSelection] = useState<PersonalModelSelection | null>(null);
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

  function findSources() {
    const controller = new AbortController();
    void searchPersonalSources(sourceQuery.trim(), sourceOffset, 10, controller.signal).then((result) => {
      setSources(result.items);
      setSourceTotal(result.total);
      setError("");
    }).catch((cause) => {
      setError(cause instanceof Error ? cause.message : "本地检索失败。");
    });
  }

  function select(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = new FormData(event.currentTarget);
    const recordIds = [...new Set(form.getAll("records").map(String))];
    const goalIds = [...new Set(form.getAll("goals").map(String))];
    const claimIds = [...new Set(form.getAll("claims").map(String))];
    const decisionIds = [...new Set(form.getAll("decisions").map(String))];
    const careerIds = [...new Set(form.getAll("career").map(String))];
    const question = String(form.get("question")).trim();
    const sender = (event.nativeEvent as SubmitEvent).submitter;
    const mode = sender instanceof HTMLButtonElement ? sender.value : "";
    if (mode === "personal_embedding" || mode === "personal_rerank") {
      if (!question || recordIds.length < 2 || recordIds.length > 5) {
        setError("语义排序需要一个查询和 2 至 5 条记录。");
        return;
      }
      setError("");
      setRankSelection({ operation: mode, query: question, record_ids: recordIds });
      return;
    }
    if (recordIds.length > 5 || goalIds.length > 6) {
      setError("最多选择 5 条记录和 6 个目标。");
      return;
    }
    if (!calendar?.data) return;
    setError("");
    setSelection({
      operation: "personal_briefing", week: calendar.data.window.week_start,
      record_ids: recordIds, goal_ids: goalIds,
      claim_ids: claimIds, decision_ids: decisionIds, career_entry_ids: careerIds,
      question: question || undefined,
    });
  }

  return <div className={styles.extra}>
      {available && <p>先本地检索，再选择要放入对话的资料。发送前会预览来源、目标、周账本和要续用的对话。</p>}
    <form className={styles.form} onSubmit={(event) => { void select(event); }} onChange={() => {
      setSelection(null);
      setRankSelection(null);
    }}>
      {available && <label>周窗口<input type="date" name="week" required
        value={weekDay || calendar?.data?.window.week_start || ""}
        onChange={(event) => setWeekDay(event.target.value)} /></label>}
      {available && calendar?.error && <p role="alert">{calendar.error}</p>}
      <label>本地检索<input value={sourceQuery} onChange={(event) => setSourceQuery(event.target.value)}
        placeholder="记录、陈述、目标或决策中的词" maxLength={200} /></label>
      <div className={styles.actions}>
        <button type="button" className="secondary" onClick={findSources}>搜索我的资料</button>
        {sourceOffset > 0 && <button type="button" className="secondary"
          onClick={() => setSourceOffset(Math.max(0, sourceOffset - 10))}>上一页</button>}
        {sourceOffset + sources.length < sourceTotal && <button type="button" className="secondary"
          onClick={() => setSourceOffset(sourceOffset + 10)}>下一页</button>}
      </div>
      {sources.length > 0 && <fieldset>
        <legend>检索结果（{sourceTotal}）</legend>
        {sources.map((item) => <div className={styles.choice} key={`${item.source_type}-${item.id}`}>
          <input type="checkbox" id={`source-${item.source_type}-${item.id}`}
            name={item.source_type === "career" ? "career" : `${item.source_type}s`}
            value={item.id} />
          <label htmlFor={`source-${item.source_type}-${item.id}`}>
            {item.label} · {item.source_excerpt.slice(0, 80)}
          </label>
        </div>)}
      </fieldset>}
      {records.length > 0 && <fieldset>
        <legend>最近记录</legend>
        {records.map((item) => <div className={styles.choice} key={item.id}>
          <input type="checkbox" id={`brief-record-${item.id}`} name="records" value={item.id} />
          <label htmlFor={`brief-record-${item.id}`}>{item.body.slice(0, 100)}</label>
        </div>)}
      </fieldset>}
      {available && goals.length > 0 && <fieldset>
        <legend>我的目标</legend>
        {goals.map((item) => <div className={styles.choice} key={item.id}>
          <input type="checkbox" id={`brief-goal-${item.id}`} name="goals" value={item.id} />
          <label htmlFor={`brief-goal-${item.id}`}>{item.title}</label>
        </div>)}
      </fieldset>}
      <label>{available ? "想讨论的问题（选填）" : "检索查询"}<textarea name="question" rows={2} maxLength={700} /></label>
      <div className={styles.actions}>
        {available && <button type="submit" disabled={!calendar?.data}>确认资料选择</button>}
        {ranking.map((operation) => <button className="secondary" key={operation} type="submit" value={operation}>
          {operation === "personal_embedding" ? "按语义距离排序" : "按相关性重排"}
        </button>)}
      </div>
    </form>
    {error && <p role="alert" className={styles.error}>{error}</p>}
    {rankSelection && <PersonalModelTask<{ record_ids: string[] }> key={JSON.stringify(rankSelection)}
      selection={rankSelection} label="预览排序资料" render={(_task, result) => <>
        <h3>所选记录的排序</h3>
        <ol className={styles.list}>{result.record_ids.map((id) => <li key={id}>
          <Link href={`/records?record=${id}`}>{records.find((record) => record.id === id)?.body.slice(0, 100) ?? "查看原记录"}</Link>
        </li>)}</ol>
      </>} />}
    {available && <PersonalModelTask<PersonalBrief> recoveryKey={`${recovery}:brief`}
      selection={selection} label="预览个人助理资料" render={(task, result, finish, confirmed) => <>
        <h3>个人助理简报</h3>
        {!!result.history?.length && <details className={styles.extra}>
          <summary>之前的对话（{result.history.length} 轮）</summary>
          <ol className={styles.list}>{result.history.map((turn, index) => <li key={index}>
            <strong>{turn.question ?? "结合所选资料生成简报"}</strong>
            <ul>{[...turn.answer.observations.map((item) => item.text), ...turn.answer.next_steps]
              .map((item, position) => <li key={position}>{item}</li>)}</ul>
          </li>)}</ol>
        </details>}
        {confirmed?.operation === "personal_briefing" && confirmed.question && <p>{confirmed.question}</p>}
        {!result.observations.length && <p>所选资料不足以形成观察。</p>}
        <ul>{result.observations.map((item, index) => <li key={index}>
          {item.text}
          <ul>{item.source_ids.map((id) => <li key={id}>
            {id === "ledger" ? <Link href={confirmed?.operation === "personal_briefing"
              ? `/planning?week=${confirmed.week}` : "/planning"}>周资源账本</Link>
              : confirmed?.operation === "personal_briefing" && confirmed.record_ids.includes(id)
                ? <Link href={`/records?record=${id}`}>查看原记录</Link>
                : confirmed?.operation === "personal_briefing" && confirmed.claim_ids?.includes(id)
                  ? <Link href={`/profile?claim=${id}`}>查看个人陈述</Link>
                  : confirmed?.operation === "personal_briefing" && confirmed.decision_ids?.includes(id)
                    ? <Link href={`/planning#decision-${id}`}>查看原决策</Link>
                    : confirmed?.operation === "personal_briefing" && confirmed.career_entry_ids?.includes(id)
                      ? <Link href="/workspace">查看职业条目</Link>
                      : <Link href={`/planning#goal-${id}`}>查看原目标</Link>}
          </li>)}</ul>
        </li>)}</ul>
        {!!result.next_steps.length && <>
          <h4>可考虑的下一步</h4>
          <ul>{result.next_steps.map((step, index) => <li key={index}>{step}</li>)}</ul>
        </>}
        {confirmed?.operation === "personal_briefing" && <>
          {(confirmed.history_ids?.length ?? 0) < 4 ? <form className={styles.form} onSubmit={(event) => {
            event.preventDefault();
            const question = String(new FormData(event.currentTarget).get("followup")).trim();
            if (!question) return;
            setSelection({ ...confirmed, question, history_ids: [...(confirmed.history_ids ?? []), task] });
            finish();
          }}>
            <label>继续追问<textarea name="followup" maxLength={700} rows={2} required /></label>
            <button type="submit">确认本轮追问</button>
          </form> : <p>本次对话已达到五轮。可以用当前资料开启新对话。</p>}
          <div className={styles.actions}>
            {confirmed.goal_ids.length > 0 && <button type="button" className="secondary" onClick={() => {
              setPlanningClaims([]);
              setPlanning({
                operation: "plan_options", week: confirmed.week, goal_ids: confirmed.goal_ids,
                decision_ids: confirmed.decision_ids,
                career_entry_ids: confirmed.career_entry_ids,
              });
            }}>用所选目标比较方案</button>}
            <button type="button" className="secondary" onClick={() => {
              setSelection(null);
              finish();
            }}>开启新对话</button>
          </div>
        </>}
      </>} />}
    {planning && <PlanningClaims selected={planningClaims} onChange={setPlanningClaims} />}
    {available && <PersonalModelTask<PlanningOptions> recoveryKey={`${recovery}:plan`}
      selection={planning && { ...planning, claim_ids: planningClaims }}
      label="预览助理规划资料" render={(task, result) =>
        <AgentPlanApproval task={task} result={result} />} />}
  </div>;
}

function AgentPlanApproval({ task, result }: { task: string; result: PlanningOptions }) {
  const [busy, setBusy] = useState(false);
  const [savedId, setSavedId] = useState("");
  const [error, setError] = useState("");
  async function approve(option: number) {
    setBusy(true);
    setError("");
    try {
      setSavedId((await adoptModelPlan(task, result, option)).id);
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "保存方案失败。");
    } finally {
      setBusy(false);
    }
  }
  if (savedId) return <p role="status">方案已保存为草稿。 <Link href={`/planning?week=${result.week}#plan-${savedId}`}>
    查看并激活草稿
  </Link></p>;
  return <>
    <h3>待审批的计划方案</h3>
    <p>确认后保存为草稿。可以在计划页面查看行动和周容量，再决定是否激活。</p>
    <ol className={styles.list}>{result.options.map((option, index) => <li key={index}>
      <strong>{option.title} · {option.total_minutes} 分钟</strong>
      <p>{option.tradeoff}</p>
      {option.assumptions.map((note) => <p key={note}>假设 · {note}</p>)}
      <ul>{option.actions.map((action, position) => <li key={position}>
        {action.title} · {action.minutes} 分钟
      </li>)}</ul>
      {option.conflicts.map((conflict) => <p key={conflict}>{conflict}</p>)}
      <button type="button" className="secondary" disabled={busy || option.feasibility !== "feasible"}
        onClick={() => void approve(index)}>批准并保存为草稿</button>
    </li>)}</ol>
    {error && <p role="alert" className={styles.error}>{error}</p>}
  </>;
}
