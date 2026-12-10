"use client";

import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { Suspense, useEffect, useRef, useState } from "react";
import { SiteHeader } from "@/components/site-chrome";
import { usePersonalSessionRevision } from "@/lib/use-personal-session";
import {
  decideInsight, describe, formatChatTime, listInsights, listRelatedInsights, listSynthesis,
  listTopicTimeline, localZone, projectInsight, readInsightEvidence, synthesizeTopic,
  type Citation, type Insight, type TimelineEntry,
} from "@/lib/chat-archive";
import {
  authorizeJob, controlJob, decideFinding, listCapabilities, listFindings, listJobs,
  previewJob, readJobUnits, reauthorizeJob, sha256,
  type Capability, type Finding, type Job, type JobInput, type JobUnit, type SourceRef,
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
    <div className={styles.workspace}><h1>个人认知中心</h1>
      <Suspense fallback={<p>正在读取定位参数…</p>}>
        <InsightsWorkspace session={session} />
      </Suspense>
    </div>
  </main>;
}

function InsightsWorkspace({ session }: { session: number }) {
  const highlightIds = useSearchParams().getAll("finding");
  return <>
    <AnalysisTaskPanel key={`jobs-${session}`} />
    <UnifiedFindingPanel key={`finding-${session}-${highlightIds.join(",")}`}
      highlightIds={highlightIds} />
    <Review key={session} />
  </>;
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
      <option value="needs_review">待审核</option><option value="needs_revalidation">待重新核对</option>
      <option value="confirmed">已确认</option><option value="rejected">已拒绝</option>
      <option value="withdrawn">已撤回</option>
    </select></label>
    {error && <p role="alert" className={styles.error}>{error}</p>}
    {!items.length && !error && <p>该状态下暂无认知条目。</p>}
    <ul className={styles.list}>{items.map((item) => <li key={item.id + ":" + item.revision}>
      <Candidate item={item} onDecision={() => setRefresh((value) => value + 1)} />
    </li>)}</ul>
    <TopicTimelinePanel />
    <SynthesisPanel />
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

function TimelineCard({ entry }: { entry: TimelineEntry }) {
  return <li>
    <p className={styles.content}>{entry.statement || "已撤回内容"}</p>
    <p>{entry.state === "active" ? "当前有效（待核对）" : "历史陈述"} ·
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

function TopicTimelinePanel() {
  const [topics, setTopics] = useState<Awaited<ReturnType<typeof listTopicTimeline>>["topics"]>([]);
  const [isSemantic, setIsSemantic] = useState(false);
  const [offset, setOffset] = useState(0);
  const [nextOffset, setNextOffset] = useState<number | null>(null);
  const [error, setError] = useState("");
  useEffect(() => {
    const controller = new AbortController();
    void listTopicTimeline(offset, controller.signal).then((value) => {
      if (!controller.signal.aborted) {
        setTopics(value.topics);
        setNextOffset(value.next_offset);
        setIsSemantic(value.is_semantic_synthesis);
        setError("");
      }
    }, (failure) => { if (!controller.signal.aborted) setError(describe(failure)); });
    return () => controller.abort();
  }, [offset]);
  return <section className={styles.panel} aria-label="主题时间线">
    <h2>主题时间线</h2>
    <p>把已确认的自述按主题、按时间组织，显示支持来源、相反陈述、适用范围与未知项。
      这是基于证据的本地聚合，不是语义综合结论。</p>
    {isSemantic && <p role="alert" className={styles.error}>
      数据声明了语义综合，请核对来源后再使用。
    </p>}
    {error && <p role="alert" className={styles.error}>{error}</p>}
    {!topics.length && !error && <p>还没有已确认的自述可组织成时间线。</p>}
    {topics.map((topic) => <article key={topic.topic_key}>
      <h3>{topic.topic_key}（{topic.entry_count} 个版本）</h3>
      <ul className={styles.list}>{topic.entries.map((entry) => (
        <TimelineCard key={entry.claim_id + entry.revision} entry={entry} />
      ))}</ul>
    </article>)}
    <div className={styles.actions}>
      <button type="button" className="secondary" disabled={!offset}
        onClick={() => setOffset(Math.max(0, offset - 20))}>上一页</button>
      <button type="button" className="secondary" disabled={nextOffset === null}
        onClick={() => setOffset(nextOffset ?? offset)}>下一页</button>
    </div>
  </section>;
}

function SynthesisPanel() {
  const [topic, setTopic] = useState("");
  const [rows, setRows] = useState<Awaited<ReturnType<typeof listSynthesis>>["items"]>([]);
  const [error, setError] = useState("");
  useEffect(() => {
    const controller = new AbortController();
    void listSynthesis(0, controller.signal).then((value) => {
      if (!controller.signal.aborted) setRows(value.items);
    }, (failure) => { if (!controller.signal.aborted) setError(describe(failure)); });
    return () => controller.abort();
  }, []);
  return <section className={styles.panel} aria-label="多证据汇总">
    <h2>多证据汇总</h2>
    <p>同一主题至少需要两条独立本人原文；汇总只作为待审核观察，不自动写入档案。</p>
    <form className={styles.form} onSubmit={(event) => {
      event.preventDefault(); setError("");
      void synthesizeTopic(topic).then(() => listSynthesis(0)).then((value) => setRows(value.items),
        (failure) => setError(describe(failure)));
    }}>
      <label>主题标识<input name="topic" value={topic} maxLength={64} required
        onChange={(event) => setTopic(event.target.value)} placeholder="从认知条目中复制主题" /></label>
      <button type="submit" disabled={!topic}>生成待审核观察</button>
    </form>
    {error && <p role="alert" className={styles.error}>{error}</p>}
    {!!rows.length && <ul className={styles.list}>{rows.map((row) => <li key={row.id}>
      {row.status} · {row.statement.slice(0, 120)}
    </li>)}</ul>}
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
  const [input, setInput] = useState<JobInput | null>(null);
  const [jobs, setJobs] = useState<Job[]>([]);
  const [units, setUnits] = useState<Record<string, JobUnit[]>>({});
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  const refresh = () => {
    void listJobs().then((rows) => {
      setJobs(rows);
      for (const job of rows) {
        void readJobUnits(job.id).then((items) =>
          setUnits((previous) => ({ ...previous, [job.id]: items }))
        , () => {});
      }
    }, () => {});
  };

  useEffect(() => {
    void listPersonalRecords(0, 20).then((rows) => {
      setRecords(rows);
      if (rows.length) setSelected(rows[0].id);
    }, (failure) => setError(describe(failure)));
    refresh();
  }, []);

  const buildInput = async (): Promise<JobInput> => {
    const record = records.find((item) => item.id === selected);
    if (!record) throw new Error("请选择一条个人记录");
    const end = record.body.length;
    const ref: SourceRef = {
      kind: "record", source_id: record.id, source_version: String(record.revision),
      span_start: 0, span_end: end, span_hash: await sha256(record.body),
      subject: "self", role: "support",
    };
    return { refs: [ref], level: "L1", purpose: "self", budget: 4000 };
  };

  const preview = async () => {
    setBusy(true); setError("");
    try {
      setInput(await buildInput());
    } catch (failure) { setError(describe(failure)); }
    finally { setBusy(false); }
  };

  const submit = async () => {
    if (!input) return;
    setBusy(true); setError("");
    try {
      const frozen = await previewJob(input);
      await authorizeJob({ ...input, request_key: crypto.randomUUID(), fingerprint: frozen.fingerprint });
      setInput(null);
      refresh();
    } catch (failure) { setError(describe(failure)); }
    finally { setBusy(false); }
  };

  const reauthorize = async (job: Job) => {
    setBusy(true); setError("");
    try {
      const current = await buildInput();
      const frozen = await previewJob(current);
      await reauthorizeJob(job.id, {
        ...current, request_key: crypto.randomUUID(), fingerprint: frozen.fingerprint,
      });
      refresh();
    } catch (failure) { setError(describe(failure)); }
    finally { setBusy(false); }
  };

  const act = async (job: Job, action: "pause" | "resume" | "cancel") => {
    setBusy(true); setError("");
    try { await controlJob(job.id, action); refresh(); }
    catch (failure) { setError(describe(failure)); }
    finally { setBusy(false); }
  };

  return <section className={styles.panel} aria-label="分析任务">
    <h2>分析任务（预览 → 授权 → 执行）</h2>
    <p className={styles.muted}>仅处理你明确选择的原文片段；L1 只保存本人原句。</p>
    <label>选择个人记录
      <select value={selected} onChange={(event) => setSelected(event.target.value)}>
        {records.map((record) => (
          <option key={record.id} value={record.id}>
            {record.body.slice(0, 40)}{record.body.length > 40 ? "…" : ""}
          </option>
        ))}
      </select>
    </label>
    <div className={styles.actions}>
      <button type="button" disabled={busy || !selected} onClick={() => void preview()}>预览外发内容</button>
      <button type="button" disabled={busy || !input} onClick={() => void submit()}>确认授权并提交</button>
      <button type="button" className="secondary" onClick={refresh}>刷新任务</button>
    </div>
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
          <button type="button" className="secondary" disabled={busy} onClick={() => void act(job, "cancel")}>取消</button>
        </div>
      </li>
    ))}</ul>
  </section>;
}
