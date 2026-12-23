"use client";

import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { Suspense, useEffect, useState, type FormEvent } from "react";
import { SiteHeader } from "@/components/site-chrome";
import { usePersonalSessionRevision } from "@/lib/use-personal-session";
import {
  archiveImpact, changeAnalysisJob, conversationLabels, describe, forgetArchiveMessage, formatChatTime,
  listAnalysisJobs, listArchiveBatches, listArchiveMessages, listConversations, localZone, messageLabels,
  previewAnalysis, previewAnalysisJob, readArchiveMessage, startAnalysis, startAnalysisJob,
  type AnalysisJob, type AnalysisJobSelection, type AnalysisPreview, type AnalysisSelection,
  type ArchiveBatch, type ArchiveMessage, type Conversation,
} from "@/lib/chat-archive";
import styles from "../records/records.module.css";

export default function ConversationsPage() {
  const revision = usePersonalSessionRevision();
  return <main className="site-page">
    <SiteHeader active="import" />
    <div className={styles.workspace}>
      <header className={styles.title}>
        <div>
          <h1>会话与聊天来源</h1>
          <p>按来源与会话查看已归档记录，选择消息生成本地分析，或核对历史导入影响。</p>
        </div>
        <div className={styles.actions}>
          <Link href="/import/wechat">导入微信聊天</Link>
          <Link href="/insights/analysis">分析任务</Link>
          <Link href="/insights">个人认知</Link>
        </div>
      </header>
      <Suspense fallback={<p role="status">正在读取会话…</p>}><ConversationRoute key={revision} /></Suspense>
    </div>
  </main>;
}

function ConversationRoute() {
  const params = useSearchParams();
  const session = params.get("session");
  const message = params.get("message");
  return <Browser key={session + ":" + message} initialId={session} initialMessage={message} />;
}

function Browser({ initialId, initialMessage }: { initialId: string | null; initialMessage: string | null }) {
  const [sessions, setSessions] = useState<Conversation[]>([]);
  const [query, setQuery] = useState("");
  const [offset, setOffset] = useState(0);
  const [selected, setSelected] = useState(initialId);
  const [error, setError] = useState("");
  const [refresh, setRefresh] = useState(0);
  const current = sessions.find((item) => item.id === selected);

  useEffect(() => {
    const controller = new AbortController();
    void listConversations(query, offset, controller.signal).then((result) => {
      if (!controller.signal.aborted) { setSessions(result); setError(""); }
    }, (failure) => { if (!controller.signal.aborted) setError(describe(failure)); });
    return () => controller.abort();
  }, [query, offset, refresh]);

  return <>
    <div className={styles.columns}>
      <section className={styles.panel} aria-label="会话">
        <h2>会话</h2>
        <label>搜索会话<input value={query} onChange={(event) => { setQuery(event.target.value); setOffset(0); }} /></label>
        {error && <p role="alert" className={styles.error}>{error}</p>}
        <ul className={styles.list}>{sessions.map((item) => <li key={item.id}>
          <button type="button" className="secondary" aria-pressed={selected === item.id}
            onClick={() => setSelected(item.id)}>{item.title}
            <small>{conversationLabels[item.kind]} · {item.account}</small>
          </button>
        </li>)}</ul>
        {!sessions.length && !error && <p className={styles.emptyNote}>这一页没有会话，可先导入聊天来源。</p>}
        <div className={styles.actions}>
          <button type="button" className="secondary" disabled={!offset} onClick={() => setOffset(offset - 25)}>上一页</button>
          <button type="button" className="secondary" disabled={sessions.length < 25}
            onClick={() => setOffset(offset + 25)}>下一页</button>
        </div>
      </section>
      {selected && <Messages key={selected} session={selected} conversation={current}
        initialMessage={selected === initialId ? initialMessage : null} refresh={refresh} />}
    </div>
    <MultiSessionAnalysis sessions={sessions} />
    <Sources onChanged={() => setRefresh((value) => value + 1)} />
  </>;
}

function MultiSessionAnalysis({ sessions }: { sessions: Conversation[] }) {
  const [chosen, setChosen] = useState<string[]>([]);
  const [mode, setMode] = useState<AnalysisJobSelection["mode"]>("quick");
  const [prepared, setPrepared] = useState<{
    selection: AnalysisJobSelection; fingerprint: string; key: string; selected: number;
    reserve: number; parts: { title: string; selected: number; covered: number }[];
  }>();
  const [jobs, setJobs] = useState<AnalysisJob[]>([]);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  useEffect(() => {
    const controller = new AbortController();
    void listAnalysisJobs(0, controller.signal).then((rows) => {
      if (!controller.signal.aborted) setJobs(rows);
    }, (failure) => { if (!controller.signal.aborted) setError(describe(failure)); });
    return () => controller.abort();
  }, []);
  async function prepare(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = new FormData(event.currentTarget);
    const selection: AnalysisJobSelection = {
      session_ids: chosen, time_zone: localZone(), budget: Number(form.get("budget")),
      mode, strategy: "time", since: String(form.get("since") || "") || null,
      until: String(form.get("until") || "") || null,
      include_undated: form.has("include_undated"),
    };
    setBusy(true); setError(""); setPrepared(undefined);
    try {
      const preview = await previewAnalysisJob(selection);
      setPrepared({
        selection, fingerprint: preview.fingerprint, key: crypto.randomUUID(),
        selected: preview.selected, reserve: preview.estimated_reserve,
        parts: preview.sessions.map((item) => ({
          title: item.title, selected: item.selected, covered: item.covered,
        })),
      });
    } catch (failure) { setError(describe(failure)); }
    finally { setBusy(false); }
  }
  return <section className={styles.panel} aria-label="多会话分析">
    <h2>一次授权分析多个会话</h2>
    <p>所选会话共享同一个预算和授权；快速整理只处理未覆盖消息，全面综合可重新分析。</p>
    <form className={styles.form} onSubmit={(event) => void prepare(event)}
      onChange={() => setPrepared(undefined)}>
      <fieldset disabled={busy}>
        <legend>会话（已选 {chosen.length}）</legend>
        {sessions.filter((item) => item.self_confirmed).map((item) => <label className={styles.choice} key={item.id}>
          <input type="checkbox" checked={chosen.includes(item.id)} onChange={(event) => setChosen((current) =>
            event.target.checked ? [...current, item.id] : current.filter((value) => value !== item.id))} />
          {item.title} · {item.account}
        </label>)}
      </fieldset>
      <label>分析模式<select value={mode} onChange={(event) => setMode(event.target.value as AnalysisJobSelection["mode"])}>
        <option value="quick">快速整理（跳过已分析）</option>
        <option value="incremental">增量补充</option>
        <option value="full">全面综合（会重复处理）</option>
      </select></label>
      <label>开始日期<input type="date" name="since" /></label>
      <label>结束日期<input type="date" name="until" /></label>
      <label className={styles.choice}><input type="checkbox" name="include_undated" />包含日期未知</label>
      <label>总预算<input type="number" name="budget" min={2000} max={5_000_000} defaultValue={20_000} required /></label>
      <button type="submit" disabled={busy || !chosen.length}>预览父任务</button>
    </form>
    {error && <p role="alert" className={styles.error}>{error}</p>}
    {prepared && <section className={styles.extra} aria-label="父任务预览">
      <p>将处理 {prepared.selected} 条 · 保守预留 {prepared.reserve} 令牌 · 实际费用未知。</p>
      <ul>{prepared.parts.map((item, index) => <li key={index}>
        {item.title} · 将处理 {item.selected} 条 · 已覆盖 {item.covered} 条
      </li>)}</ul>
      <button type="button" disabled={busy || !prepared.selected} onClick={() => {
        setBusy(true); setError("");
        void startAnalysisJob(prepared.selection, prepared.fingerprint, prepared.key)
          .then((job) => { setJobs((current) => [job, ...current]); setPrepared(undefined); },
            (failure) => setError(describe(failure)))
          .finally(() => setBusy(false));
      }}>确认一次授权</button>
    </section>}
    {!!jobs.length && <ul className={styles.list}>{jobs.map((job) => <li key={job.id}>
      {job.status} · 预算 {job.budget} · 已用 {job.charged} · {job.sessions} 个会话
      {job.status !== "completed" && job.status !== "cancelled" &&
        <button type="button" className="secondary" onClick={() => {
          void changeAnalysisJob(job.id, job.status === "paused" ? "resume" : "pause")
            .then((updated) => setJobs((current) => current.map((item) => item.id === updated.id ? updated : item)),
              (failure) => setError(describe(failure)));
        }}>{job.status === "paused" ? "继续" : "暂停"}</button>}
    </li>)}</ul>}
  </section>;
}

function Messages({ session, conversation, initialMessage, refresh }: {
  session: string; conversation?: Conversation; initialMessage: string | null; refresh: number;
}) {
  const [selected, setSelected] = useState(initialMessage);
  const [detail, setDetail] = useState<Awaited<ReturnType<typeof readArchiveMessage>>>();
  const [zone, setZone] = useState(localZone);
  const [items, setItems] = useState<ArchiveMessage[]>([]);
  const [params, setParams] = useState("");
  const [cursors, setCursors] = useState<string[]>([]);
  const cursor = cursors.at(-1);
  const [next, setNext] = useState<string | null>(null);
  const [updated, setUpdated] = useState(0);
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    const controller = new AbortController();
    const filters = new URLSearchParams(params);
    if (cursor) filters.set("cursor", cursor);
    void listArchiveMessages(session, filters, controller.signal).then((result) => {
      if (!controller.signal.aborted) { setItems(result.items); setNext(result.next_cursor); setLoading(false); }
    }, (failure) => {
      if (!controller.signal.aborted) { setError(describe(failure)); setLoading(false); }
    });
    return () => controller.abort();
  }, [session, params, cursor, updated, refresh]);
  useEffect(() => {
    if (!selected) return;
    const controller = new AbortController();
    void readArchiveMessage(session, selected, controller.signal).then((value) => {
      if (!controller.signal.aborted) setDetail(value);
    }, (failure) => {
      if (!controller.signal.aborted) { setDetail(undefined); setError(describe(failure)); }
    });
    return () => controller.abort();
  }, [session, selected, updated, refresh]);

  return <section className={styles.panel} aria-label="会话消息">
    <h2>{conversation?.title ?? "会话消息"}</h2>
    <form className={styles.form} onSubmit={(event) => {
      event.preventDefault();
      const data = new FormData(event.currentTarget);
      const nextParams = new URLSearchParams();
      for (const [key, value] of data) if (typeof value === "string" && value) nextParams.set(key, value);
      nextParams.set("include_undated", String(data.has("include_undated")));
      nextParams.set("only_self", String(data.has("only_self")));
      setZone(String(data.get("time_zone")));
      setLoading(true); setError(""); setCursors([]); setParams(nextParams.toString());
    }}>
      <label>关键词<input name="q" maxLength={150} /></label>
      <label>开始日期<input name="since" type="date" /></label>
      <label>结束日期<input name="until" type="date" /></label>
      <label>显示时区<input name="time_zone" defaultValue={zone} required /></label>
      <label>消息类型<select name="kind"><option value="">全部</option>{Object.entries(messageLabels)
        .map(([id, name]) => <option value={id} key={id}>{name}</option>)}</select></label>
      <label className={styles.choice}><input type="checkbox" name="only_self" />只看已确认本人消息</label>
      <label className={styles.choice}><input type="checkbox" name="include_undated" defaultChecked />包含日期未知</label>
      <button type="submit">筛选消息</button>
    </form>
    {error && <p role="alert" className={styles.error}>{error}</p>}
    {loading && <p role="status">正在读取消息…</p>}
    {detail && <section className={styles.extra} aria-label="原始消息">
      <h3>原始消息</h3>
      <p>{formatChatTime(detail.occurred_at, zone)} · {detail.sender ?? "发送者未知"}</p>
      <p className={styles.content}>{detail.text || messageLabels[detail.kind]}</p>
      <ul>{detail.sources.map((source) => <li key={source.batch_id}>{source.locator}</li>)}</ul>
      <button className="secondary" type="button" onClick={() => {
        if (!window.confirm("彻底删除这条消息及所有来源引用？相关认知会随之撤回。")) return;
        void forgetArchiveMessage(session, detail.id).then(() => {
          setDetail(undefined); setSelected(null); setUpdated((value) => value + 1);
        }, (failure) => setError(describe(failure)));
      }}>彻底删除消息</button>
    </section>}
    <ul className={styles.list}>{items.map((item) => <li key={item.id}>
      <button type="button" className="secondary" onClick={() => { setDetail(undefined); setSelected(item.id); }}>
        <small>{formatChatTime(item.occurred_at, zone)} · {item.self ? "本人" : item.sender ?? "发送者未知"}</small>
        <span className={styles.content}>{item.text.slice(0, 280) || messageLabels[item.kind]}</span>
      </button>
    </li>)}</ul>
    {!loading && !items.length && <p>所选范围没有消息。</p>}
    <div className={styles.actions}>
      <button type="button" className="secondary" disabled={!cursors.length} onClick={() => setCursors(cursors.slice(0, -1))}>上一页</button>
      <button type="button" className="secondary" disabled={next === null}
        onClick={() => { if (next) setCursors([...cursors, next]); }}>下一页</button>
    </div>
    <AnalysisForm session={session} timeZone={zone} ready={conversation?.self_confirmed !== false} />
  </section>;
}

function AnalysisForm({ session, timeZone, ready }: { session: string; timeZone: string; ready: boolean }) {
  const [prepared, setPrepared] = useState<{ selection: AnalysisSelection; preview: AnalysisPreview; key: string }>();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [saved, setSaved] = useState(false);
  async function preview(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = new FormData(event.currentTarget);
    const selection = {
      session_id: session, time_zone: timeZone, budget: Number(form.get("budget")),
      since: String(form.get("since") || "") || null, until: String(form.get("until") || "") || null,
      include_undated: form.has("include_undated"),
    };
    setError(""); setBusy(true); setSaved(false);
    try {
      setPrepared({ selection, preview: await previewAnalysis(selection), key: crypto.randomUUID() });
    } catch (failure) { setError(describe(failure)); }
    finally { setBusy(false); }
  }

  return <details className={styles.extra}>
    <summary>安排后台分析</summary>
    <p>分析范围仅含已核对的本人文字。链接、邮箱和可能的电话号码会遮盖。</p>
    {!ready && <p>先核对本人发送者，才可分析这个会话。</p>}
    <form className={styles.form} onSubmit={(event) => void preview(event)} onChange={() => setPrepared(undefined)}>
      <label>分析开始日期<input type="date" name="since" /></label>
      <label>分析结束日期<input type="date" name="until" /></label>
      <label className={styles.choice}><input type="checkbox" name="include_undated" />包含日期未知</label>
      <label>令牌预算上限<input type="number" name="budget" min={2000} max={5_000_000} defaultValue={20_000} required /></label>
      <button type="submit" disabled={!ready || busy}>预览分析授权</button>
    </form>
    {error && <p role="alert" className={styles.error}>{error}</p>}
    {saved && <p role="status">分析已排队。 <Link href="/insights/analysis">查看任务进度</Link></p>}
    {prepared && <section className={styles.extra} aria-label="模型发送预览">
      <h3>模型发送预览</h3>
      <p>{prepared.preview.target.model} · {prepared.preview.target.endpoint}</p>
      <p>{prepared.preview.selected}/{prepared.preview.eligible} 条本人消息 · {prepared.preview.shards} 个片段 ·
        保守预留 {prepared.preview.estimated_reserve} 令牌。实际费用未知。</p>
      <ul>{prepared.preview.samples.map((item) => <li className={styles.content} key={item.message_id}>{item.text}</li>)}</ul>
      <button type="button" disabled={busy || !prepared.preview.shards} onClick={() => {
        setBusy(true); setError("");
        void startAnalysis(prepared.selection, prepared.preview.fingerprint, prepared.key)
          .then(() => { setSaved(true); setPrepared(undefined); }, (failure) => setError(describe(failure)))
          .finally(() => setBusy(false));
      }}>确认授权并开始分析</button>
    </section>}
  </details>;
}

function Sources({ onChanged }: { onChanged: () => void }) {
  const [rows, setRows] = useState<ArchiveBatch[]>([]);
  const [offset, setOffset] = useState(0);
  const [refresh, setRefresh] = useState(0);
  const [impact, setImpact] = useState<{ id: string; lost: number; retained: number }>();
  const [error, setError] = useState("");
  useEffect(() => {
    const controller = new AbortController();
    void listArchiveBatches(offset, controller.signal).then((value) => {
      if (!controller.signal.aborted) setRows(value);
    }, (failure) => { if (!controller.signal.aborted) setError(describe(failure)); });
    return () => controller.abort();
  }, [offset, refresh]);

  return <section className={styles.panel} aria-label="导入来源">
    <h2>导入来源</h2>
    {error && <p role="alert" className={styles.error}>{error}</p>}
    <ul className={styles.list}>{rows.map((row) => <li key={row.id}>
      <p>{row.files.join("、")} · {row.account}</p>
      <button type="button" className="secondary" onClick={() => void archiveImpact(row.id)
        .then((value) => setImpact({ id: row.id, ...value }), (failure) => setError(describe(failure)))}>
        查看撤回影响
      </button>
      {impact?.id === row.id && <>
        <p>将移除 {impact.lost} 条仅由该来源支持的消息，保留其余 {impact.retained} 条。</p>
        <button type="button" className="secondary" onClick={() => void archiveImpact(row.id, true)
          .then(() => { setImpact(undefined); setRefresh((value) => value + 1); onChanged(); },
            (failure) => setError(describe(failure)))}>确认撤回此来源</button>
      </>}
    </li>)}</ul>
    {!rows.length && <p>此页暂无来源。</p>}
    <div className={styles.actions}>
      <button type="button" className="secondary" disabled={!offset} onClick={() => setOffset(offset - 20)}>上一页</button>
      <button type="button" className="secondary" disabled={rows.length < 20} onClick={() => setOffset(offset + 20)}>下一页</button>
    </div>
  </section>;
}
