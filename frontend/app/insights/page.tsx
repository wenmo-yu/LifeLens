"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import { SiteHeader } from "@/components/site-chrome";
import { usePersonalSessionRevision } from "@/lib/use-personal-session";
import {
  decideInsight, describe, formatChatTime, listInsights, listRelatedInsights, listSynthesis,
  localZone, projectInsight, readInsightEvidence, synthesizeTopic,
  type Citation, type Insight,
} from "@/lib/chat-archive";
import styles from "../records/records.module.css";

const kinds: Record<string, string> = {
  experience: "经历", preference: "偏好", interest: "兴趣", goal: "目标意向",
  learning: "学习", constraint: "约束", observation: "待核实观察",
};

export default function InsightsPage() {
  const session = usePersonalSessionRevision();
  return <main className="site-page">
    <SiteHeader active="profile" />
    <div className={styles.workspace}><h1>个人认知中心</h1><Review key={session} /></div>
  </main>;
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
    <SynthesisPanel />
    <div className={styles.actions}>
      <button type="button" className="secondary" disabled={!offset} onClick={() => setOffset(offset - 20)}>上一页</button>
      <button type="button" className="secondary" disabled={items.length < 20} onClick={() => setOffset(offset + 20)}>下一页</button>
    </div>
  </>;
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
