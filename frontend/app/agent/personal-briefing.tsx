"use client";

import Link from "next/link";
import { useEffect, useMemo, useRef, useState, type FormEvent } from "react";
import { PersonalModelTask, usePersonalModelCapabilities } from "@/components/personal-model-task";
import { PlanningClaims } from "@/components/planning-claims";
import {
  briefingLimits, claimVersions, PersonalSourcePicker, SourceCheckbox, sourceIds, type SourceChoice,
} from "@/components/personal-source-picker";
import { usePersonalSessionRevision } from "@/lib/use-personal-session";
import { usePersonalCalendar } from "@/lib/personal-calendar";
import {
  adoptModelPlan, listGoals, listPendingSources, listPersonalRecords, recommendAgentSources,
  type AssistantCandidate, type PersonalBrief, type PersonalGoal, type PersonalModelSelection,
  type PersonalRankingOperation, type PersonalRecord, type PlanningOptions,
  type RecallSearchScope,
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
  const [open, setOpen] = useState(true);
  return <details className={styles.panel} id="personal-assistant" open={open}
    onToggle={(event) => setOpen(event.currentTarget.open)}>
    <summary>个人助手</summary>
    {open && !settings.available && !settings.ranking.length && <div className={styles.extra}>
        <p>模型尚未配置，不会自动发送资料。你仍可先导入记录、核对个人档案和手工安排计划。</p>
        <div className={styles.actions}>
          <Link href="/import">导入资料</Link>
          <Link href="/profile">查看个人档案</Link>
          <Link href="/planning">手工计划</Link>
          <Link href="/settings">模型设置</Link>
        </div>
      </div>}
    {open && <BriefingForm {...settings} />}
  </details>;
}

function BriefingForm({ recovery, available, ranking }: AssistantSettings) {
  const [weekDay, setWeekDay] = useState("");
  const [question, setQuestion] = useState("");
  const [lookup, setLookup] = useState<"idle" | "loading" | "done">("idle");
  const lookupController = useRef<AbortController | null>(null);
  useEffect(() => () => lookupController.current?.abort(), []);
  const calendar = usePersonalCalendar(weekDay || undefined);
  const [records, setRecords] = useState<PersonalRecord[]>([]);
  const [goals, setGoals] = useState<PersonalGoal[]>([]);
  const [selected, setSelected] = useState<SourceChoice[]>([]);
  const [recommendation, setRecommendation] = useState<AssistantCandidate[]>([]);
  const [recommendScope, setRecommendScope] = useState<RecallSearchScope | null>(null);
  const [error, setError] = useState("");
  const [followup, setFollowup] = useState<PersonalModelSelection | null>(null);
  const week = calendar?.data?.window.week_start;
  const selection = useMemo<PersonalModelSelection | null>(() => available && week && lookup !== "loading" ? {
    operation: "personal_briefing", week, question: question.trim() || undefined,
    record_ids: sourceIds(selected, "record"), goal_ids: sourceIds(selected, "goal"),
    claim_ids: sourceIds(selected, "claim"), claim_versions: claimVersions(selected),
    decision_ids: sourceIds(selected, "decision"), career_entry_ids: sourceIds(selected, "career"),
  } : null, [available, week, question, selected, lookup]);
  const [planning, setPlanning] = useState<Extract<PersonalModelSelection, { operation: "plan_options" }> | null>(null);
  const [planningClaims, setPlanningClaims] = useState<SourceChoice[]>([]);
  const [rankSelection, setRankSelection] = useState<PersonalModelSelection | null>(null);
  useEffect(() => {
    const controller = new AbortController();
    void Promise.all([
      listPersonalRecords(0, 20, controller.signal), listGoals(controller.signal),
      listPendingSources(controller.signal),
    ]).then(([recent, targets, pending]) => {
      if (controller.signal.aborted) return;
      const blocked = new Set(pending.map((item) => item.id));
      setRecords(recent.filter((item) => !blocked.has(item.id)));
      setGoals(targets.filter((item) => !blocked.has(item.id)));
    }).catch((cause) => {
      if (!controller.signal.aborted) {
        setError(cause instanceof Error ? cause.message : "读取可选资料失败。");
      }
    });
    return () => controller.abort();
  }, []);

  function changeSources(items: SourceChoice[]) {
    setSelected(items);
    setFollowup(null);
    setRankSelection(null);
  }

  function fromCandidate(item: AssistantCandidate): SourceChoice {
    return {
      kind: item.source_type, id: item.id, text: item.statement,
      revision: item.source_type === "claim" && item.version ? Number(item.version) : undefined,
      period: item.counter_evidence ? "含反例或时间限制" : undefined,
    };
  }

  async function findContext(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const value = question.trim();
    if (!value) return;
    lookupController.current?.abort();
    const controller = new AbortController();
    lookupController.current = controller;
    setLookup("loading");
    setError("");
    setFollowup(null);
    setRankSelection(null);
    try {
      const result = await recommendAgentSources(value, controller.signal);
      if (controller.signal.aborted) return;
      const limits = briefingLimits;
      const suggestions: SourceChoice[] = [];
      result.candidates.forEach((item) => {
        if (suggestions.length < 12
          && sourceIds(suggestions, item.source_type).length < (limits[item.source_type] ?? 0)) {
          suggestions.push(fromCandidate(item));
        }
      });
      setRecommendation(result.candidates);
      setRecommendScope(result.search_scope);
      changeSources(suggestions);
      setLookup("done");
    } catch (cause) {
      if (controller.signal.aborted) return;
      setLookup("idle");
      setRecommendScope(null);
      setError(cause instanceof Error ? cause.message : "本地候选推荐失败。");
    }
  }

  function select(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const recordIds = sourceIds(selected, "record");
    const prompt = question.trim();
    const sender = (event.nativeEvent as SubmitEvent).submitter;
    const mode = sender instanceof HTMLButtonElement ? sender.value : "";
    if (mode !== "personal_embedding" && mode !== "personal_rerank") return;
    if (!prompt || recordIds.length < 2 || recordIds.length > 5) {
      setError("语义排序需要一个查询和 2 至 5 条记录。");
      return;
    }
    setError("");
    setRankSelection({ operation: mode, query: prompt, record_ids: recordIds });
  }

  return <div className={styles.extra}>
    <form className={styles.form} onSubmit={(event) => { void findContext(event); }}>
      <label>想讨论的问题<textarea name="question" rows={3} maxLength={700} value={question}
        onChange={(event) => {
          lookupController.current?.abort();
          setQuestion(event.target.value);
          setLookup("idle");
          setRecommendScope(null);
          setFollowup(null);
          setRankSelection(null);
        }} /></label>
      <button type="submit" disabled={!question.trim() || lookup === "loading"}>
        {lookup === "loading" ? "正在查找…" : "在我的资料中查找背景"}
      </button>
    </form>
    {lookup === "done" && <p role="status">{selected.length
      ? `已选 ${selected.length} 条本地资料，你可以调整选择。`
      : "没有找到匹配的本地资料。可以手工选材，或直接预览问题。"} </p>}
    {lookup === "done" && recommendScope && <p role="note">
      召回范围：本地关键词匹配（非语义搜索），仅扫描当前可用且有权使用的来源
      {recommendScope.scanned}/{recommendScope.available_total} 条，共 {recommendScope.pages_scanned} 页
      （单页 {recommendScope.page_size}，扫描上限 {recommendScope.max_pool} 条）；保留 {recommendScope.returned} 条候选，
      去重 {recommendScope.deduplicated} 条。不包含待核对或已撤回来源。
      {recommendScope.truncated && " 已达到本次扫描上限，可能仍有未纳入的来源；可缩小问题或手工选材。"}
    </p>}
    {!!recommendation.length && <ul className={styles.list} aria-label="本地候选理由">
      {recommendation.map((item) => <li key={`${item.source_type}:${item.id}`}>
        <strong>{item.source_type}</strong> · {item.why.join("、")}
        {item.counter_evidence && " · 含反例或时间限制"}
        {(item.valid_from || item.valid_to) && ` · 作用域有效期 ${item.valid_from ?? "未注起始"} 至 ${item.valid_to ?? "未注结束"}`}
        {item.duplicate_group && item.duplicate_group.length > 1
          && ` · 同内容其他来源 ${item.duplicate_group.length - 1} 条`}
      </li>)}
    </ul>}
    <PersonalSourcePicker purpose="self" limits={briefingLimits}
      selected={selected} onChange={changeSources} />
    <form className={styles.form} onSubmit={(event) => { void select(event); }} onChange={() => {
      setFollowup(null);
      setRankSelection(null);
    }}>
      {available && <label>周窗口<input type="date" name="week" required
        value={weekDay || calendar?.data?.window.week_start || ""}
        onChange={(event) => setWeekDay(event.target.value)} /></label>}
      {available && calendar?.error && <p role="alert">{calendar.error}</p>}
      <details>
        <summary>手工选择最近记录与目标</summary>
      {records.length > 0 && <fieldset>
        <legend>最近记录</legend>
        {records.map((item) => <SourceCheckbox key={item.id}
          item={{ kind: "record", id: item.id, text: item.body.slice(0, 100) }}
          selected={selected} limits={briefingLimits} onChange={changeSources} />)}
      </fieldset>}
      {goals.length > 0 && <fieldset>
        <legend>我的目标</legend>
        {goals.map((item) => <SourceCheckbox key={item.id}
          item={{ kind: "goal", id: item.id, text: item.title }}
          selected={selected} limits={briefingLimits} onChange={changeSources} />)}
      </fieldset>}
      </details>
      {ranking.length > 0 && <div className={styles.actions}>
        {ranking.map((operation) => <button className="secondary" key={operation} type="submit" value={operation}>
          {operation === "personal_embedding" ? "按语义距离排序" : "按相关性重排"}
        </button>)}
      </div>}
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
      selection={followup ?? selection} requireCurrentSelection label="预览个人助理资料" render={(task, result, finish, confirmed) => <>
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
              ? `/planning?week=${confirmed.week}` : "/planning"}>本周时间安排</Link>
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
            setFollowup({ ...confirmed, question, history_ids: [...(confirmed.history_ids ?? []), task] });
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
              setFollowup(null);
              finish();
            }}>开启新对话</button>
          </div>
        </>}
      </>} />}
    {planning && <PlanningClaims selected={planningClaims} onChange={setPlanningClaims} />}
    {available && <PersonalModelTask<PlanningOptions> recoveryKey={`${recovery}:plan`}
      key={JSON.stringify([planning, claimVersions(planningClaims)])}
      selection={planning && { ...planning, claim_ids: sourceIds(planningClaims, "claim"),
        claim_versions: claimVersions(planningClaims) }}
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
    <p>确认后保存为草稿。可以在计划页面查看行动和本周可用时间，再决定是否激活。</p>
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
