"use client";

import Link from "next/link";
import { useEffect, useRef, useState, type FormEvent } from "react";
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

const PAGE_SIZE = 10;
type SourceType = PersonalSourceCandidate["source_type"];
type ChosenSource = { type: SourceType; id: string; label: string };
type SourcePage = { query: string; offset: number; total: number; items: PersonalSourceCandidate[] };
const sourceKey = (type: SourceType, id: string) => type + ":" + id;
const sourceLabels: Record<SourceType, string> = {
  record: "记录", claim: "陈述", goal: "目标", decision: "决策", career: "职业条目",
};

function BriefingForm({ recovery, available, ranking }: AssistantSettings) {
  const [weekDay, setWeekDay] = useState("");
  const calendar = usePersonalCalendar(weekDay || undefined);
  const [records, setRecords] = useState<PersonalRecord[]>([]);
  const [goals, setGoals] = useState<PersonalGoal[]>([]);
  const [sourcePage, setSourcePage] = useState<SourcePage | null>(null);
  const [sourceQuery, setSourceQuery] = useState("");
  const [searching, setSearching] = useState(false);
  const [sourceError, setSourceError] = useState("");
  const sourceRequest = useRef<AbortController | null>(null);
  const [chosen, setChosen] = useState(() => new Map<string, ChosenSource>());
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

  useEffect(() => () => sourceRequest.current?.abort(), []);

  async function findSources(query: string, offset: number) {
    sourceRequest.current?.abort();
    const controller = new AbortController();
    sourceRequest.current = controller;
    setSearching(true);
    setSourceError("");
    try {
      const result = await searchPersonalSources(query, offset, PAGE_SIZE, controller.signal);
      if (!controller.signal.aborted) setSourcePage({ ...result, query });
    } catch (cause) {
      if (!controller.signal.aborted) {
        setSourceError(cause instanceof Error ? cause.message : "本地检索失败。");
      }
    } finally {
      if (sourceRequest.current === controller && !controller.signal.aborted) {
        sourceRequest.current = null;
        setSearching(false);
      }
    }
  }

  function choose(type: SourceType, id: string, label: string, checked: boolean) {
    setChosen((current) => {
      const next = new Map(current);
      const key = sourceKey(type, id);
      if (checked) next.set(key, { type, id, label });
      else next.delete(key);
      return next;
    });
    setError("");
    setSelection(null);
    setRankSelection(null);
  }

  function select(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = new FormData(event.currentTarget);
    const ids = (type: SourceType) => Array.from(chosen.values())
      .filter((item) => item.type === type).map((item) => item.id);
    const recordIds = ids("record");
    const goalIds = ids("goal");
    const claimIds = ids("claim");
    const decisionIds = ids("decision");
    const careerIds = ids("career");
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
    if (claimIds.length > 5 || decisionIds.length > 5 || careerIds.length > 5) {
      setError("陈述、决策和职业条目每类最多选择 5 条。");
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
        onKeyDown={(event) => {
          if (event.key === "Enter" && !event.nativeEvent.isComposing) {
            event.preventDefault();
            void findSources(sourceQuery.trim(), 0);
          }
        }}
        placeholder="记录、陈述、目标或决策中的词" maxLength={200} /></label>
      <div className={styles.actions}>
        <button type="button" className="secondary"
          onClick={() => void findSources(sourceQuery.trim(), 0)}>搜索我的资料</button>
        {sourcePage && sourcePage.offset > 0 && <button type="button" className="secondary" disabled={searching}
          onClick={() => void findSources(sourcePage.query, Math.max(0, sourcePage.offset - PAGE_SIZE))}>上一页</button>}
        {sourcePage && sourcePage.offset + PAGE_SIZE < sourcePage.total &&
          <button type="button" className="secondary" disabled={searching}
            onClick={() => void findSources(sourcePage.query, sourcePage.offset + PAGE_SIZE)}>下一页</button>}
      </div>
      {searching && <p role="status">正在检索资料…</p>}
      {sourceError && <p role="alert" className={styles.error}>{sourceError}</p>}
      {sourcePage && <fieldset aria-busy={searching}>
        <legend>检索结果（{sourcePage.total}）</legend>
        {sourcePage.items.length === 0 && <p>这一页没有匹配的资料。</p>}
        {sourcePage.items.map((item) => {
          const label = item.source_excerpt ? item.label + " · " + item.source_excerpt.slice(0, 80) : item.label;
          return <div className={styles.choice} key={sourceKey(item.source_type, item.id)}>
            <input type="checkbox" id={`source-${item.source_type}-${item.id}`}
              checked={chosen.has(sourceKey(item.source_type, item.id))}
              onChange={(event) => choose(item.source_type, item.id, label, event.currentTarget.checked)} />
            <label htmlFor={`source-${item.source_type}-${item.id}`}>{label}</label>
          </div>;
        })}
      </fieldset>}
      {records.length > 0 && <fieldset>
        <legend>最近记录</legend>
        {records.map((item) => <div className={styles.choice} key={item.id}>
          <input type="checkbox" id={`brief-record-${item.id}`}
            checked={chosen.has(sourceKey("record", item.id))}
            onChange={(event) => choose("record", item.id, item.body.slice(0, 100), event.currentTarget.checked)} />
          <label htmlFor={`brief-record-${item.id}`}>{item.body.slice(0, 100)}</label>
        </div>)}
      </fieldset>}
      {available && goals.length > 0 && <fieldset>
        <legend>我的目标</legend>
        {goals.map((item) => <div className={styles.choice} key={item.id}>
          <input type="checkbox" id={`brief-goal-${item.id}`}
            checked={chosen.has(sourceKey("goal", item.id))}
            onChange={(event) => choose("goal", item.id, item.title, event.currentTarget.checked)} />
          <label htmlFor={`brief-goal-${item.id}`}>{item.title}</label>
        </div>)}
      </fieldset>}
      {chosen.size > 0 && <fieldset>
        <legend>已选资料（{chosen.size}）</legend>
        <ul className={styles.list}>{Array.from(chosen.values(), ({ type, id, label }) =>
          <li key={sourceKey(type, id)}>
            {sourceLabels[type]} · {label}{" "}
            <button type="button" className="secondary"
              aria-label={`移除已选${sourceLabels[type]}：${label}`}
              onClick={() => choose(type, id, label, false)}>移除</button>
          </li>
        )}</ul>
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
      selection={selection} requireCurrentSelection label="预览个人助理资料" render={(task, result, finish, confirmed) => <>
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
