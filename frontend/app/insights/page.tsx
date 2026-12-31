"use client";

import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { Suspense, useEffect, useRef, useState } from "react";
import { Brain } from "lucide-react";
import { SiteHeader } from "@/components/site-chrome";
import { EmptyState } from "@/components/ui/empty-state";
import { ApiError } from "@/lib/api";
import {
  createImmutablePreview, isFreshResponse, isPreviewUsable,
  type ImmutablePreview,
} from "@/lib/authorization-preview";
import { usePersonalSessionRevision } from "@/lib/use-personal-session";
import {
  decideInsight, describe, formatChatTime, listInsights, listRelatedInsights,
  localZone, projectInsight, readInsightEvidence,
  type Citation, type Insight,
} from "@/lib/chat-archive";
import {
  authorizeJob, controlJob, createSynthesis, decideFinding, listCapabilities, prepareSynthesis,
  listChanges, listFindings, listInterviewQuestions, listJobs, listM2Synthesis,
  listTopics, previewJob, previewReauthorizeJob, readJobUnits, reauthorizeJob, sha256, topicTimeline,
  type Capability, type Finding, type Job, type JobInput, type JobPreview, type JobUnit, type SourceRef,
} from "@/lib/intelligence";
import { listPersonalRecords, type PersonalRecord } from "@/lib/api";
import styles from "../records/records.module.css";

const kinds: Record<string, string> = {
  experience: "经历", preference: "偏好", interest: "兴趣", goal: "目标意向",
  learning: "学习", constraint: "约束", observation: "待核实观察",
};

export default function InsightsPage() {
  const session = usePersonalSessionRevision();
  return <main className="site-page">
    <SiteHeader active="profile" />
    <div className={styles.workspace}>
      <header className={styles.title}>
        <div>
          <h1>个人认知中心</h1>
          <p>汇总聊天分析、统一发现与个人认知主题，每条洞察都可以回到原始记录。</p>
        </div>
      </header>
      <Suspense fallback={<p role="status">正在读取定位参数…</p>}>
        <InsightsWorkspace session={session} />
      </Suspense>
    </div>
  </main>;
}

function InsightsWorkspace({ session }: { session: number }) {
  const highlightIds = useSearchParams().getAll("finding");
  return <>
    <InsightsStart key={`start-${session}`} />
    <AnalysisTaskPanel key={`jobs-${session}`} />
    <UnifiedFindingPanel key={`finding-${session}-${highlightIds.join(",")}`}
      highlightIds={highlightIds} />
    <M2TopicsPanel key={`topics-${session}`} />
    <ChangesPanel key={`changes-${session}`} />
    <M2SynthesisPanel key={`synthesis-${session}`} />
    <InterviewQuestionsPanel key={`questions-${session}`} />
    <Review key={session} />
  </>;
}

function InsightsStart() {
  const [show, setShow] = useState(false);
  useEffect(() => {
    const controller = new AbortController();
    void Promise.allSettled([
      listFindings("needs_review", controller.signal),
      listTopics(controller.signal),
      listJobs(controller.signal),
    ]).then(([findings, topics, jobs]) => {
      if (controller.signal.aborted) return;
      if (findings.status === "fulfilled" && topics.status === "fulfilled" && jobs.status === "fulfilled"
        && findings.value.length === 0 && topics.value.length === 0 && jobs.value.length === 0) {
        setShow(true);
      }
    });
    return () => controller.abort();
  }, []);
  if (!show) return null;
  return (
    <EmptyState
      icon={Brain}
      title="还没有个人认知"
      description="认知来自你保存的记录：先选一段记录，预览外发范围并授权分析，再逐条确认候选。系统不会凭空替你下结论。"
      steps={[
        "在个人记录写一条经历，或导入一份对话存档",
        "在下方「分析任务」里选择这条记录，预览后授权分析",
        "对生成的候选逐条确认、修订或拒绝；确认后才会写入档案",
      ]}
      action={<Link href="/records" className="inline-flex h-9 items-center rounded-lg bg-primary px-4 text-[13px] font-semibold text-primary-foreground">去写记录</Link>}
      secondaryAction={<Link href="/import" className="inline-flex h-9 items-center rounded-lg border border-border bg-secondary px-4 text-[13px] font-semibold text-ink-2">导入聊天记录</Link>}
    />
  );
}

function Review() {
  const [status, setStatus] = useState("needs_review");
  const [items, setItems] = useState<Insight[]>([]);
  const [offset, setOffset] = useState(0);
  const [refresh, setRefresh] = useState(0);
  const [error, setError] = useState("");
  useEffect(() => {
    const controller = new AbortController();
    void listInsights(status, offset, controller.signal).then((value) => {
      if (!controller.signal.aborted) { setItems(value); setError(""); }
    }, (failure) => { if (!controller.signal.aborted) setError(describe(failure)); });
    return () => controller.abort();
  }, [status, offset, refresh]);
  return <>
    <div className={styles.actions}><Link href="/conversations">会话与来源</Link>
      <Link href="/insights/analysis">后台任务</Link><Link href="/profile">个人档案</Link></div>
    <label>审核状态<select value={status} onChange={(event) => { setStatus(event.target.value); setOffset(0); }}>
      <option value="needs_review">待确认</option><option value="needs_revalidation">待重新核对</option>
      <option value="confirmed">已确认</option><option value="rejected">已拒绝</option>
      <option value="withdrawn">已撤回</option>
    </select></label>
    {error && <p role="alert" className={styles.error}>{error}</p>}
    {!items.length && !error && <p>该状态下暂无认知条目。</p>}
    <ul className={styles.list}>{items.map((item) => <li key={item.id + ":" + item.revision}>
      <Candidate item={item} onDecision={() => setRefresh((value) => value + 1)} />
    </li>)}</ul>
    <div className={styles.actions}>
      <button type="button" className="secondary" disabled={!offset} onClick={() => setOffset(offset - 20)}>上一页</button>
      <button type="button" className="secondary" disabled={items.length < 20} onClick={() => setOffset(offset + 20)}>下一页</button>
    </div>
  </>;
}

const unknownLabels: Record<string, string> = {
  no_precise_source: "无精确来源",
  time_unknown: "时间未知",
  superseded_by_newer_statement: "已被新陈述取代",
  current_applicability_unknown: "当前是否仍适用待核对",
};

type M2Entry = Awaited<ReturnType<typeof topicTimeline>>["topics"][number]["entries"][number];

function M2TimelineCard({ entry }: { entry: M2Entry }) {
  return <li>
    <p className={styles.content}>{entry.statement}</p>
    <p>{entry.state === "confirmed" ? "当前有效（待核对）" : "历史或待核对"} ·
      适用范围：{entry.scope.valid_from || "时间未知"}
      {entry.scope.valid_to ? ` 至 ${entry.scope.valid_to}` : ""}</p>
    {!!entry.support.length && <p>支持来源：{entry.support.join("、")}</p>}
    {!!entry.counter.length && <div aria-label="反例或变化">
      <p>相反/变化的旧陈述：</p>
      <ul>{entry.counter.map((item) => <li key={item.claim_id + item.revision}>
        <blockquote className={styles.content}>{item.statement}</blockquote>
      </li>)}</ul>
    </div>}
    {!!entry.unknowns.length && <p>未知项：{entry.unknowns.map(
      (key) => unknownLabels[key] || key,
    ).join("、")}</p>}
  </li>;
}

function M2TopicsPanel() {
  const [topics, setTopics] = useState<Awaited<ReturnType<typeof listTopics>>>([]);
  const [selected, setSelected] = useState("");
  const [timeline, setTimeline] = useState<Awaited<ReturnType<typeof topicTimeline>> | null>(null);
  const [error, setError] = useState("");
  useEffect(() => {
    const controller = new AbortController();
    void listTopics(controller.signal).then((rows) => {
      if (controller.signal.aborted) return;
      setTopics(rows);
      setSelected((current) => current || rows[0]?.topic_id || "");
    }, (failure) => { if (!controller.signal.aborted) setError(describe(failure)); });
    return () => controller.abort();
  }, []);
  useEffect(() => {
    if (!selected) return;
    const controller = new AbortController();
    void topicTimeline(selected, controller.signal).then((value) => {
      if (!controller.signal.aborted) { setTimeline(value); setError(""); }
    }, (failure) => { if (!controller.signal.aborted) setError(describe(failure)); });
    return () => controller.abort();
  }, [selected]);
  return <section className={styles.panel} aria-label="主题时间线">
    <h2>主题时间线</h2>
    <p>按主题组织 Finding 的版本、支持与反例，显示范围与未知项。
      这是基于证据的本地聚合，不是语义综合结论。</p>
    {error && <p role="alert" className={styles.error}>{error}</p>}
    {!topics.length && !error && <p>还没有可组织成时间线的统一认知。</p>}
    {!!topics.length && <label>主题
      <select value={selected} onChange={(event) => setSelected(event.target.value)}>
        {topics.map((topic) => <option key={topic.topic_id} value={topic.topic_id}>
          {topic.label}（{topic.revision} 版）
        </option>)}
      </select>
    </label>}
    {timeline?.topics.map((topic) => <article key={topic.topic_key}>
      <h3>{topic.topic_key}（{topic.entry_count} 个版本）</h3>
      <ul className={styles.list}>{topic.entries.map((entry) => (
        <M2TimelineCard key={`${entry.finding_id}-${entry.revision}`} entry={entry} />
      ))}</ul>
    </article>)}
  </section>;
}

function ChangesPanel() {
  const [feed, setFeed] = useState<Awaited<ReturnType<typeof listChanges>> | null>(null);
  const [error, setError] = useState("");
  useEffect(() => {
    const controller = new AbortController();
    void listChanges(controller.signal).then((value) => {
      if (!controller.signal.aborted) { setFeed(value); setError(""); }
    }, (failure) => { if (!controller.signal.aborted) setError(describe(failure)); });
    return () => controller.abort();
  }, []);
  return <section className={styles.panel} aria-label="认知变化">
    <h2>认知变化</h2>
    <p>本轮新发现、修订、待核对与失效来自 Finding 版本，不以模型摘要替代。</p>
    {error && <p role="alert" className={styles.error}>{error}</p>}
    {feed && <p className={styles.muted}>
      覆盖成功 {feed.coverage.success} · 失效 {feed.coverage.stale} · 写入回执 {feed.coverage.effects}
    </p>}
    <ul className={styles.list}>{feed?.items.map((item) => <li key={`${item.finding_id}-${item.revision}`}>
      {item.kind} · {item.statement.slice(0, 120)}
    </li>)}</ul>
  </section>;
}

function M2SynthesisPanel() {
  const [topics, setTopics] = useState<Awaited<ReturnType<typeof listTopics>>>([]);
  const [topicId, setTopicId] = useState("");
  const [level, setLevel] = useState<"local" | "L3">("local");
  const [caps, setCaps] = useState<Capability[]>([]);
  const [rows, setRows] = useState<Awaited<ReturnType<typeof listM2Synthesis>>["items"]>([]);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [busy, setBusy] = useState(false);
  type SynthesisPlan = Awaited<ReturnType<typeof prepareSynthesis>>;
  const [planSession, setPlanSession] = useState<ImmutablePreview<
    { topic_id: string; level: "L3"; refs: never[]; purpose: "self"; mode: "synthesis"; budget: number; topicId: string },
    SynthesisPlan
  > | null>(null);
  const planSeq = useRef(0);
  const planScope = (id: string, budget: number) => ({
    topic_id: id, level: "L3" as const, refs: [] as never[],
    purpose: "self" as const, mode: "synthesis" as const, budget, topicId: id,
  });
  const cancelPlan = () => {
    planSeq.current += 1;
    setPlanSession(null);
    setNotice("已取消，没有资料外发。");
  };
  const authorizePlan = () => {
    if (!planSession) return;
    setBusy(true); setError(""); setNotice("");
    void createSynthesis(topicId, "L3", {
      fingerprint: planSession.fingerprint, requestKey: planSession.requestKey,
    }).then((result) => {
      cancelPlan();
      setNotice(result.job_id ? "已创建授权综合任务，等待统一执行器处理。" : "该观察已存在。");
      refresh();
    }, (failure) => {
      if (failure instanceof ApiError && failure.status === 409) {
        cancelPlan();
        setError("资料在预览后发生变化，请重新预览并确认。");
      } else setError(describe(failure));
    }).finally(() => setBusy(false));
  };
  const refresh = (signal?: AbortSignal) => {
    void listM2Synthesis(signal).then((value) => {
      if (!signal?.aborted) setRows(value.items);
    }, () => {});
  };
  useEffect(() => {
    const controller = new AbortController();
    const signal = controller.signal;
    void listTopics(signal).then((value) => {
      if (!signal.aborted) { setTopics(value); setTopicId((current) => current || value[0]?.topic_id || ""); }
    }, () => {});
    void listCapabilities(signal).then((value) => {
      if (!signal.aborted) setCaps(value);
    }, () => {});
    refresh(signal);
    return () => controller.abort();
  }, []);
  const l3 = caps.find((item) => item.level === "L3");
  return <section className={styles.panel} aria-label="多证据汇总">
    <h2>多证据汇总</h2>
    <p>至少需要两处独立本人原文；本地汇总不是语义综合，L3 需通过的专用评测报告。</p>
    {l3 && !l3.available && <p role="status" className={styles.muted}>L3 不可用：{l3.reason_code}</p>}
    <form className={styles.form} onSubmit={(event) => {
      event.preventDefault(); setError(""); setNotice("");
      if (level === "L3") {
        // D1/R02: freeze the manifest, recipient, budget and request key in one
        // session; a late response or later scope change can never be submitted.
        const seq = ++planSeq.current;
        void prepareSynthesis(topicId).then((plan) => {
          if (!isFreshResponse(seq, planSeq.current)) return;
          setPlanSession(createImmutablePreview(
            planScope(topicId, plan.budget ?? 0), plan, crypto.randomUUID(), `l3-${seq}`,
            Date.now(), { fingerprint: plan.fingerprint, recipient: plan.recipient },
          ));
        }, (failure) => setError(describe(failure)));
        return;
      }
      void createSynthesis(topicId, "local").then((result) => {
        setNotice(result.status === "created" ? "已生成待确认观察。" : "该观察已存在，复用原候选。");
        refresh();
      }, (failure) => setError(describe(failure)));
    }}>
      <label>主题<select value={topicId} onChange={(event) => {
        setTopicId(event.target.value);
        planSeq.current += 1; setPlanSession(null);
      }} required>
        {topics.map((topic) => <option key={topic.topic_id} value={topic.topic_id}>{topic.label}</option>)}
      </select></label>
      <label>方式<select value={level} onChange={(event) => {
        setLevel(event.target.value as "local" | "L3");
        planSeq.current += 1; setPlanSession(null);
      }}>
        <option value="local">本地证据分组</option>
        <option value="L3" disabled={!l3?.available}>L3 语义综合</option>
      </select></label>
      <button type="submit" disabled={!topicId}>生成待确认观察</button>
    </form>
    {planSession && <div className={styles.extra} aria-label="L3 授权确认">
      <p>
        即将把下列冻结证据交给 <strong>{planSession.preview.recipient}</strong>：
        预算上界 {planSession.preview.reserve_upper_bound ?? planSession.preview.budget} tokens
        （输入 {(planSession.preview.input_upper_bound ?? 0)} + 输出 {(planSession.preview.output_upper_bound ?? 0)}），
        支持 {planSession.preview.support_count} 条 / 反例 {planSession.preview.counter_count} 条
        {(planSession.preview.expires_in_seconds ?? 0) > 0
          ? `，授权 ${planSession.preview.expires_in_seconds}s 内有效` : ""}。
      </p>
      <ul className={styles.list}>
        {(planSession.preview.evidence ?? []).map((item, index) => (
          <li key={item.input_id ?? index}>
            <span className={styles.muted}>{item.role ?? "support"}</span>
            {" "}{item.text}
          </li>
        ))}
        {!planSession.preview.evidence?.length && <li className={styles.muted}>
          未返回可核对的遮盖正文，请升级后重新预览；未预览不发送。
        </li>}
      </ul>
      <div className={styles.actions}>
        <button type="button" disabled={busy || !planSession.preview.evidence?.length ||
          !isPreviewUsable(planSession, planScope(topicId, planSession.preview.budget ?? 0))}
          onClick={authorizePlan}>确认授权并创建任务</button>
        <button type="button" className="secondary" onClick={cancelPlan}>取消</button>
      </div>
    </div>}
    {notice && <p role="status">{notice}</p>}
    {error && <p role="alert" className={styles.error}>{error}</p>}
    <ul className={styles.list}>{rows.map((row) => <li key={row.id}>
      {row.is_semantic_synthesis ? "L3" : "本地"} · {row.status} · {row.statement.slice(0, 120)}
    </li>)}</ul>
  </section>;
}

function InterviewQuestionsPanel() {
  const [items, setItems] = useState<Awaited<ReturnType<typeof listInterviewQuestions>>["candidates"]>([]);
  const [error, setError] = useState("");
  useEffect(() => {
    const controller = new AbortController();
    void listInterviewQuestions(controller.signal).then((value) => {
      if (!controller.signal.aborted) { setItems(value.candidates); setError(""); }
    }, (failure) => { if (!controller.signal.aborted) setError(describe(failure)); });
    return () => controller.abort();
  }, []);
  return <section className={styles.panel} aria-label="待核对问题">
    <h2>下一步该核对什么</h2>
    <p>问题来自 Finding 的冲突、时效、时间未知与证据不足；跳过不等于否认。</p>
    {error && <p role="alert" className={styles.error}>{error}</p>}
    {!items.length && !error && <p>当前没有由认知驱动的追问。</p>}
    <ul className={styles.list}>{items.slice(0, 5).map((item) => <li key={item.question_id}>
      <strong>{item.topic_label}</strong> · {item.prompt}
      {!!item.evidence_refs.length && <small>（依据：{item.evidence_refs.slice(0, 2).join("、")}）</small>}
    </li>)}</ul>
    <Link href="/interview">去个人访谈核对 ↗</Link>
  </section>;
}

function Candidate({ item, onDecision }: { item: Insight; onDecision: () => void }) {
  const [quotes, setQuotes] = useState<Citation[]>();
  const [related, setRelated] = useState<Awaited<ReturnType<typeof listRelatedInsights>>>([]);
  const [offset, setOffset] = useState(0);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [open, setOpen] = useState(false);

  useEffect(() => {
    if (!open) return;
    const controller = new AbortController();
    void readInsightEvidence(item.id, offset, controller.signal).then((rows) => {
      if (!controller.signal.aborted) setQuotes(rows);
    }, (failure) => { if (!controller.signal.aborted) setError(describe(failure)); });
    void listRelatedInsights(item.id, controller.signal).then((rows) => {
      if (!controller.signal.aborted) setRelated(rows);
    }, (failure) => { if (!controller.signal.aborted) setError(describe(failure)); });
    return () => controller.abort();
  }, [item.id, offset, open]);

  async function decide(status: "confirmed" | "rejected" | "withdrawn", form?: FormData) {
    setBusy(true); setError("");
    try {
      await decideInsight(item.id, {
        revision: item.revision, status,
        ...(form ? { statement: String(form.get("statement")), purposes: form.getAll("purpose").map(String) } : {}),
      });
      onDecision();
    } catch (failure) { setError(describe(failure)); }
    finally { setBusy(false); }
  }

  return <article className={styles.panel}>
    <h2>{kinds[item.kind] ?? "认知"} · 第 {item.revision} 版
      {item.level === "observation" && " · 多证据观察"}
      {item.level === "hypothesis" && " · 假设"}</h2>
    <p className={styles.content}>{item.statement || "已撤回内容"}</p>
    {item.status === "needs_revalidation" && <p role="status" className={styles.error}>
      部分原文证据已失效，旧结论暂不可用于档案、助手或导出；请核对剩余证据后重新确认。
    </p>}
    {item.statement && <p>{item.limitation}</p>}
    {item.temporal_scope && <p>适用范围：{item.temporal_scope}</p>}
    {item.evidence_count > 0 && <details onToggle={(event) => setOpen(event.currentTarget.open)}>
      <summary>核对 {item.evidence_count} 条原文</summary>
      {!quotes && !error && <p role="status">正在读取原文引用…</p>}
      <ul>{quotes?.map((citation) => <li key={citation.message_id}>
        <blockquote className={styles.content}>{citation.quote}</blockquote>
        <Link href={`/conversations?session=${citation.session_id}&message=${citation.message_id}`}>
          {formatChatTime(citation.occurred_at, localZone())} · 打开原消息
        </Link>
      </li>)}</ul>
      {related.length > 0 && <section aria-label="可能的冲突或变化">
        <h3>同一主题的相反表述</h3>
        <p>请核对情境和时间，再判断偏好是否变化。</p>
        <ul>{related.map((entry) => <li key={entry.id}>
          <small>{formatChatTime(entry.occurred_at, localZone())}</small>
          <p className={styles.content}>{entry.statement}</p>
        </li>)}</ul>
      </section>}
      <div className={styles.actions}>
        <button type="button" className="secondary" disabled={!offset} onClick={() => setOffset(offset - 25)}>上一页</button>
        <button type="button" className="secondary" disabled={offset + 25 >= item.evidence_count}
          onClick={() => setOffset(offset + 25)}>下一页</button>
      </div>
    </details>}
    {!!item.history.length && <details><summary>审核版本</summary>
      <ul>{item.history.map((version) => <li key={version.revision}>第 {version.revision} 版 ·
        {formatChatTime(version.known_at, localZone())} · {version.statement}</li>)}</ul>
    </details>}
    {(item.status === "needs_review" || item.status === "needs_revalidation") && <form className={styles.form} onSubmit={(event) => {
      event.preventDefault(); void decide("confirmed", new FormData(event.currentTarget));
    }}>
      <label>要保留的个人陈述<textarea name="statement" maxLength={700} required defaultValue={item.statement} /></label>
      <fieldset><legend>允许的用途（可留空）</legend>
        <label className={styles.choice}><input type="checkbox" name="purpose" value="self" />个人助手</label>
        <label className={styles.choice}><input type="checkbox" name="purpose" value="planning" />规划与决策</label>
        <label className={styles.choice}><input type="checkbox" name="purpose" value="export" />选择性导出</label>
      </fieldset>
      <div className={styles.actions}>
        <button type="submit" disabled={busy || !item.evidence_count}>确认并写入档案</button>
        <button type="button" className="secondary" disabled={busy} onClick={() => void decide("rejected")}>拒绝候选</button>
      </div>
    </form>}
    {item.claim_id && <div className={styles.actions}>
      <Link href={`/profile?claim=${item.claim_id}#claim-${item.claim_id}`}>打开已确认陈述</Link>
      <button type="button" className="secondary" disabled={busy} onClick={() => {
        if (window.confirm("撤回认知及关联的档案陈述？")) void decide("withdrawn");
      }}>撤回认知</button>
    </div>}
    {item.targets.map((target) => <p key={target.id}>
      <Link href={target.kind === "goal" ? `/planning#goal-${target.id}` : `/workspace#dossier-entry-${target.id}`}>
        {target.kind === "goal" ? "打开目标草稿" : "打开职业项目条目"}
      </Link>
    </p>)}
    {item.status === "confirmed" && ["goal", "experience", "learning"].includes(item.kind) && !item.targets.length &&
      <ProjectionForm item={item} onSaved={onDecision} />}
    {error && <p role="alert" className={styles.error}>{error}</p>}
  </article>;
}


function ProjectionForm({ item, onSaved }: { item: Insight; onSaved: () => void }) {
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const kind = item.kind === "goal" ? "goal" : "career";
  return <details className={styles.extra}>
    <summary>{kind === "goal" ? "创建目标草稿" : "记入职业项目"}</summary>
    <p>需要此陈述的规划用途授权。删除聊天来源并失去原文依据时，关联条目会撤回。</p>
    <form className={styles.form} onSubmit={(event) => {
      event.preventDefault();
      const form = new FormData(event.currentTarget);
      setBusy(true); setError("");
      void projectInsight(item.id, { revision: item.revision, kind, title: String(form.get("title")),
        target_date: String(form.get("target") || "") || null })
        .then(onSaved, (failure) => setError(describe(failure))).finally(() => setBusy(false));
    }}>
      <label>{kind === "goal" ? "目标标题" : "项目名称"}
        <input name="title" maxLength={160} required defaultValue={item.statement.slice(0, 160)} />
      </label>
      {kind === "goal" && <label>目标日期<input name="target" type="date" /></label>}
      <button type="submit" disabled={busy}>{kind === "goal" ? "保存目标草稿" : "确认保存项目"}</button>
    </form>
    {error && <p role="alert" className={styles.error}>{error}</p>}
  </details>;
}

function UnifiedFindingPanel({ highlightIds }: { highlightIds: string[] }) {
  const [items, setItems] = useState<Finding[]>([]);
  const [caps, setCaps] = useState<Capability[]>([]);
  const [error, setError] = useState("");
  const [refresh, setRefresh] = useState(0);
  const [notice, setNotice] = useState("");
  const [claimLink, setClaimLink] = useState<string | null>(null);
  useEffect(() => {
    const controller = new AbortController();
    void listFindings("needs_review", controller.signal).then((value) => {
      if (!controller.signal.aborted) { setItems(value); setError(""); }
    }, (failure) => { if (!controller.signal.aborted) setError(describe(failure)); });
    void listCapabilities(controller.signal).then((value) => {
      if (!controller.signal.aborted) setCaps(value);
    }, () => {});
    return () => controller.abort();
  }, [refresh]);
  const decided = (message: string, claimId: string | null) => {
    setNotice(message);
    if (claimId) setClaimLink(claimId);
    setRefresh((value) => value + 1);
  };
  return <section className={styles.panel} aria-label="统一认知候选">
    <h2>统一认知候选（精确证据）</h2>
    <p className={styles.muted}>能力等级：{caps.map((c) => `${c.level}${c.available ? "✓" : "✗"}`).join(" / ") || "读取中"}</p>
    {notice && <p role="status">{notice}</p>}
    {claimLink && <p><Link href={`/profile?claim=${encodeURIComponent(claimLink)}#claim-${claimLink}`}>
      打开刚确认的正式档案陈述 ↗
    </Link></p>}
    {error && <p role="alert" className={styles.error}>{error}</p>}
    {!items.length && !error && <p>暂无待核对的统一认知候选。</p>}
    <ul className={styles.list}>{items.map((item) => (
      <FindingCandidate key={item.id + ":" + item.revision} item={item}
        highlighted={highlightIds.includes(item.id)} onDecision={decided} />
    ))}</ul>
  </section>;
}

function FindingCandidate({ item, onDecision, highlighted }: {
  item: Finding; onDecision: (message: string, claimId: string | null) => void; highlighted: boolean;
}) {
  const anchor = useRef<HTMLElement>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [statement, setStatement] = useState(item.statement);
  useEffect(() => {
    if (highlighted) anchor.current?.scrollIntoView({ block: "center" });
  }, [highlighted]);
  const decide = async (decision: "confirm" | "reject") => {
    setBusy(true); setError("");
    try {
      const result = await decideFinding(item.id, {
        request_key: crypto.randomUUID(),
        expected_finding_revision: item.revision,
        expected_statement_hash: item.statement_hash,
        decision,
        approved_statement: statement,
        applicability: "unknown",
        purposes: decision === "confirm" ? ["self"] : [],
      });
      onDecision(decision === "confirm" ? "已确认认知并写入个人档案。" : "已拒绝候选。", result.claim_id);
    } catch (failure) { setError(describe(failure)); }
    finally { setBusy(false); }
  };
  return <article ref={anchor} data-finding-id={item.id}
    className={highlighted ? styles.highlighted : undefined}
    aria-label={highlighted ? "本次导入生成的认知候选" : undefined}>
    <p><strong>{item.statement}</strong></p>
    <p className={styles.muted}>
      类别 {item.category} · 模态 {item.modality} · {item.quality_state}
      {item.scene_scope ? ` · 场景 ${item.scene_scope}` : ""}
    </p>
    <ul>{item.citations.map((cite) => (
      <li key={cite.source_id + cite.span_start}>
        {cite.source_kind} · {cite.role} · [{cite.span_start},{cite.span_end})
      </li>
    ))}</ul>
    <label>核对后的陈述<input value={statement} maxLength={2000}
      onChange={(event) => setStatement(event.target.value)} /></label>
    <div className={styles.actions}>
      <button type="button" disabled={busy} onClick={() => void decide("confirm")}>确认并写入档案</button>
      <button type="button" className="secondary" disabled={busy} onClick={() => void decide("reject")}>拒绝</button>
    </div>
    {error && <p role="alert" className={styles.error}>{error}</p>}
  </article>;
}

function AnalysisTaskPanel() {
  const [records, setRecords] = useState<PersonalRecord[]>([]);
  const [selected, setSelected] = useState("");
  const [session, setSession] = useState<ImmutablePreview<JobInput, JobPreview> | null>(null);
  const previewSeq = useRef(0);
  const invalidate = () => { previewSeq.current += 1; setSession(null); };
  const [mode, setMode] = useState<JobInput["mode"]>("incremental");
  const [jobs, setJobs] = useState<Job[]>([]);
  const [units, setUnits] = useState<Record<string, JobUnit[]>>({});
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  const refresh = (signal?: AbortSignal) => {
    void listJobs(signal).then((rows) => {
      if (signal?.aborted) return;
      setJobs(rows);
      for (const job of rows) {
        void readJobUnits(job.id, signal).then((items) => {
          if (!signal?.aborted) setUnits((previous) => ({ ...previous, [job.id]: items }));
        }, () => {});
      }
    }, () => {});
  };

  useEffect(() => {
    const controller = new AbortController();
    const signal = controller.signal;
    void listPersonalRecords(0, 20, signal).then((rows) => {
      if (signal.aborted) return;
      setRecords(rows);
      if (rows.length) setSelected(rows[0].id);
    }, (failure) => {
      if (!signal.aborted) setError(describe(failure));
    });
    refresh(signal);
    return () => controller.abort();
  }, []);

  const buildInput = async (): Promise<JobInput> => {
    const record = records.find((item) => item.id === selected);
    if (!record) throw new Error("请选择一条个人记录");
    // Backend spans are Python code-point offsets; JS .length counts UTF-16
    // units and overstates emoji/astral characters.
    const end = Array.from(record.body).length;
    const ref: SourceRef = {
      kind: "record", source_id: record.id, source_version: String(record.revision),
      span_start: 0, span_end: end, span_hash: await sha256(record.body),
      subject: "self", role: "support",
    };
    return { refs: [ref], level: "L1", purpose: "self", mode, budget: 4000 };
  };

  const preview = async () => {
    setBusy(true); setError("");
    const seq = ++previewSeq.current;
    try {
      const built = await buildInput();
      const requestKey = crypto.randomUUID();
      const frozen = await previewJob(built);
      if (!isFreshResponse(seq, previewSeq.current)) return;
      setSession(createImmutablePreview(
        built, frozen, requestKey, `preview-${seq}`, Date.now(),
        { fingerprint: frozen.fingerprint, recipient: frozen.recipient },
      ));
    } catch (failure) { setError(describe(failure)); }
    finally { setBusy(false); }
  };

  const submit = async () => {
    if (!session) return;
    if (!isPreviewUsable(session, session.input)) {
      invalidate(); setError("预览已失效，请重新预览后再确认。"); return;
    }
    setBusy(true); setError("");
    try {
      // Never recompute here: submit exactly what the user saw, and reuse the
      // same request key so a network retry cannot create a second authority.
      const authority = {
        ...session.input,
        request_key: session.requestKey,
        fingerprint: session.fingerprint,
      };
      if (session.jobId) await reauthorizeJob(session.jobId, authority);
      else await authorizeJob(authority);
      invalidate(); refresh();
    } catch (failure) {
      if (failure instanceof ApiError && failure.status === 409) {
        invalidate();
        setError("资料在预览后发生变化，请重新预览并确认。");
      } else setError(describe(failure));
    } finally { setBusy(false); }
  };

  const reauthorize = async (job: Job) => {
    setBusy(true); setError("");
    const seq = ++previewSeq.current;
    try {
      // The server rebuilds the preview from this job's frozen scope and its
      // remaining budget; the global selection is never silently substituted.
      const frozen = await previewReauthorizeJob(job.id);
      if (!isFreshResponse(seq, previewSeq.current)) return;
      const built = frozen.scope;
      setSession(createImmutablePreview(
        built, frozen, crypto.randomUUID(), `reauth-${seq}`, Date.now(),
        { fingerprint: frozen.fingerprint, recipient: frozen.recipient, jobId: job.id, revision: frozen.revision },
      ));
    } catch (failure) { setError(describe(failure)); }
    finally { setBusy(false); }
  };

  const act = async (job: Job, action: "pause" | "resume" | "cancel" | "retry") => {
    setBusy(true); setError("");
    try { await controlJob(job.id, action); refresh(); }
    catch (failure) { setError(describe(failure)); }
    finally { setBusy(false); }
  };

  return <section className={styles.panel} aria-label="分析任务">
    <h2>分析任务（预览 → 授权 → 执行）</h2>
    <p className={styles.muted}>仅处理你明确选择的原文片段；L1 只保存本人原句。</p>
    <label>选择个人记录
      <select value={selected} onChange={(event) => { setSelected(event.target.value); invalidate(); }}>
        {records.map((record) => (
          <option key={record.id} value={record.id}>
            {record.body.slice(0, 40)}{record.body.length > 40 ? "…" : ""}
          </option>
        ))}
      </select>
    </label>
    <label>分析模式
      <select value={mode} onChange={(event) => {
        setMode(event.target.value as JobInput["mode"]);
        invalidate();
      }}>
        <option value="incremental">增量（跳过已成功覆盖）</option>
        <option value="quick">快速（各来源均衡取样）</option>
        <option value="full">全面（预算内重扫全部）</option>
      </select>
    </label>
    <div className={styles.actions}>
      <button type="button" disabled={busy || !selected} onClick={() => void preview()}>预览外发内容</button>
      <button type="button" disabled={busy || !isPreviewUsable(session, session?.input ?? {
        refs: [], level: "L1", purpose: "self", mode, budget: 4000,
      })} onClick={() => void submit()}>确认授权并提交</button>
      <button type="button" className="secondary" onClick={() => refresh()}>刷新任务</button>
    </div>
    {session && <div className={styles.extra}>
      <p className={styles.muted}>
        {session.jobId ? `重新授权任务 ${session.jobId}` : "新授权"} · 接收方 {session.preview.recipient ?? "未配置"} · 预算上界
        {" "}{session.preview.reserve_upper_bound}/{session.preview.budget} tokens · 授权
        {" "}{session.preview.expires_in_seconds}s 内有效
      </p>
      <ul className={styles.list} aria-label="外发内容预览">
        {session.preview.segments.map((segment, index) => (
          <li key={segment.coverage_key ?? index}>
            <strong>
              {segment.status === "selected" ? "将发送"
                : segment.status === "covered" ? "已覆盖，跳过" : "本次不发送"}
            </strong>
            {segment.status !== "selected" && segment.reason
              ? `（${segment.reason === "budget_exhausted"
                ? "预算不足" : segment.reason === "output_ceiling_too_small"
                  ? "输出空间不足" : segment.reason}）`
              : ""}
            <ul>
              {segment.shown.map((item) => (
                <li key={item.input_id}>{item.text}</li>
              ))}
            </ul>
            <span className={styles.muted}>
              证据摘要 {(segment.evidence_digest ?? "").slice(0, 12)} · 外发上界
              {" "}{segment.reserve_upper_bound} tokens
            </span>
          </li>
        ))}
      </ul>
    </div>}
    {error && <p role="alert" className={styles.error}>{error}</p>}
    <ul className={styles.list}>{jobs.map((job) => (
      <li key={job.id}>
        <strong>{job.level}</strong> · {job.execution_state} · 预算 {job.budget}
        {" · 片段 "}{(units[job.id] || []).map((unit) => unit.status).join("/")}
        <div className={styles.actions}>
          {(job.execution_state === "queued" || job.execution_state === "running") &&
            <button type="button" disabled={busy} onClick={() => void act(job, "pause")}>暂停</button>}
          {job.execution_state === "paused" &&
            <button type="button" disabled={busy} onClick={() => void act(job, "resume")}>继续</button>}
          {(job.execution_state === "expired" || job.execution_state === "needs_reauthorize") &&
            <button type="button" disabled={busy} onClick={() => void reauthorize(job)}>重新授权</button>}
          {(job.execution_state === "completed_with_exceptions" || job.execution_state === "partial_failed") &&
            <button type="button" disabled={busy} onClick={() => void act(job, "retry")}>重试失败片段</button>}
          <button type="button" className="secondary" disabled={busy} onClick={() => void act(job, "cancel")}>取消</button>
        </div>
      </li>
    ))}</ul>
  </section>;
}
