"use client";

import { useEffect, useRef, useState, type FormEvent } from "react";
import Link from "next/link";
import { SiteHeader } from "@/components/site-chrome";
import { usePersonalSessionRevision } from "@/lib/use-personal-session";
import {
  conversationLabels, describe, discardScan, formatChatTime, listScanned, localZone, messageLabels,
  previewArchive, saveArchive, scanFiles, type ArchiveBatch, type ArchiveSelection, type ImportPreview,
  type Scan, type ScannedSession,
} from "@/lib/chat-archive";
import styles from "../../records/records.module.css";

const PAGE = 20;

export default function WechatPage() {
  const revision = usePersonalSessionRevision();
  return <main className="site-page">
    <SiteHeader active="import" />
    <div className={styles.workspace}><h1>导入微信聊天</h1><Wizard key={revision} /></div>
  </main>;
}

function Wizard() {
  const [scan, setScan] = useState<Scan>();
  const [saved, setSaved] = useState<ArchiveBatch>();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [dropped, setDropped] = useState<File[]>([]);
  const [mode, setMode] = useState<"files" | "paste">("files");

  async function start(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (busy) return;
    const data = new FormData(event.currentTarget);
    for (const filename of ["files", "directory"]) {
      const entries = data.getAll(filename).filter((item) => item instanceof File && item.size > 0);
      data.delete(filename);
      entries.forEach((item) => data.append("files", item));
    }
    if (mode === "files") dropped.forEach((file) => data.append("files", file));
    setBusy(true);
    setError("");
    try {
      setScan(await scanFiles(data));
    } catch (failure) {
      setError(describe(failure));
    } finally {
      setBusy(false);
    }
  }

  if (saved) return <section className={styles.panel} aria-label="导入结果">
    <h2>聊天资料已归档</h2>
    <p>新增 {saved.summary.new} 条 · 已有 {saved.summary.duplicate} 条 · 冲突 {saved.summary.conflict} 条
      · 已删除保护 {saved.summary.blocked} 条</p>
    {!!scan?.warnings.length && <p>{scan.warnings.length} 个文件未纳入归档。</p>}
    <div className={styles.actions}>
      <Link href="/conversations">浏览会话和安排分析</Link>
      <button type="button" className="secondary" onClick={() => {
        setScan(undefined); setSaved(undefined); setDropped([]);
      }}>继续导入</button>
    </div>
  </section>;

  return <>
    <p>选择你有权整理的可读存档，或从微信手动复制一段文字。所选内容会发到当前 LifeLens 工作区解析。</p>
    <p>直接连接微信和读取官方备份暂未开放。存档覆盖范围取决于你提供的资料。</p>
    <div className={styles.actions}><Link href="/conversations">会话与来源管理</Link>
      <Link href="/import">ChatGPT 与其他资料</Link></div>
    {scan ? <SelectScope scan={scan} onSaved={setSaved} onReset={() => {
      void discardScan(scan.id).catch(() => {});
      setScan(undefined);
      setDropped([]);
    }} /> : <section className={styles.panel}>
      <h2>选择来源</h2>
      <form className={styles.form} onSubmit={(event) => void start(event)}>
        <label>导入方式<select value={mode} onChange={(event) => {
          setMode(event.target.value === "paste" ? "paste" : "files");
        }}><option value="files">可读聊天存档</option><option value="paste">手动粘贴聊天</option></select></label>
        <label>本地账号标签<input name="account" required maxLength={120} placeholder="例如，常用微信" /></label>
        <label>来源时区<input name="time_zone" required maxLength={128} defaultValue={localZone()} /></label>
        {mode === "files" ? <>
          <label>选择聊天文件<input name="files" type="file" accept=".json,.jsonl,.csv,.txt,.md,.zip" multiple /></label>
          <label>选择存档文件夹<input name="directory" type="file" multiple ref={(node) => {
            node?.setAttribute("webkitdirectory", "");
          }} /></label>
          <div className={styles.extra} onDragOver={(event) => event.preventDefault()} onDrop={(event) => {
            event.preventDefault();
            setDropped(Array.from(event.dataTransfer.files));
          }}>
            <p>也可以拖入文件。支持 ChatLab JSON/JSONL、CSV、UTF-8 文本和受限 ZIP。</p>
            {!!dropped.length && <p>{dropped.length} 个拖入文件待扫描。</p>}
          </div>
        </> : <>
          <label>会话名称<input name="title" maxLength={200} placeholder="例如，与学习伙伴的对话" /></label>
          <label>粘贴聊天文字<textarea name="pasted" rows={9} required maxLength={65_000} /></label>
          <p>复制内容如缺少时间或稳定发送者标识，可归档为待核对对话。</p>
        </>}
        <button type="submit" disabled={busy}>{busy ? "正在扫描…" : "扫描所选资料"}</button>
      </form>
      {error && <p role="alert" className={styles.error}>{error}</p>}
    </section>}
  </>;
}

function SelectScope({ scan, onSaved, onReset }: {
  scan: Scan; onSaved: (batch: ArchiveBatch) => void; onReset: () => void;
}) {
  const [rows, setRows] = useState<ScannedSession[]>([]);
  const [choices, setChoices] = useState<ScannedSession[]>([]);
  const [selves, setSelves] = useState<Record<string, string>>({});
  const [query, setQuery] = useState("");
  const [kind, setKind] = useState("");
  const [offset, setOffset] = useState(0);
  const [total, setTotal] = useState(0);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [prepared, setPrepared] = useState<{ preview: ImportPreview; selection: ArchiveSelection; key: string }>();
  const filterForm = useRef<HTMLFormElement>(null);
  useEffect(() => {
    const controller = new AbortController();
    const params = new URLSearchParams({ q: query, kind, offset: String(offset), limit: String(PAGE) });
    void listScanned(scan.id, params, controller.signal).then((page) => {
      if (!controller.signal.aborted) { setRows(page.items); setTotal(page.total); }
    }, (failure) => { if (!controller.signal.aborted) setError(describe(failure)); });
    return () => controller.abort();
  }, [scan.id, query, kind, offset]);

  async function prepare(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = new FormData(event.currentTarget);
    const selection = {
      scan_id: scan.id, sessions: choices.map((item) => item.key),
      selves: Object.fromEntries(choices.flatMap((item) => selves[item.key] ? [[item.key, selves[item.key]]] : [])),
      since: String(form.get("since") || "") || null, until: String(form.get("until") || "") || null,
      include_undated: form.has("unknown"), kinds: form.getAll("message_kind").map(String),
      include_groups: form.has("groups"),
    };
    setBusy(true);
    setError("");
    setPrepared(undefined);
    try {
      setPrepared({ preview: await previewArchive(selection), selection, key: crypto.randomUUID() });
    } catch (failure) {
      setError(describe(failure));
    } finally {
      setBusy(false);
    }
  }

  async function save() {
    if (!prepared || busy) return;
    setBusy(true);
    setError("");
    try {
      onSaved(await saveArchive(prepared.selection, prepared.preview.fingerprint, prepared.key));
    } catch (failure) {
      setError(describe(failure));
    } finally {
      setBusy(false);
    }
  }

  return <section className={styles.panel} aria-label="会话与导入范围">
    <h2>核对会话与身份</h2>
    {scan.warnings.map((item) => <p key={item.file} role="status">{item.file} · {item.reason}</p>)}
    <p>已扫描 {scan.session_count} 个会话。本人标识以你确认的发送者 ID 为准。</p>
    <div className={styles.actions}>
      <label>搜索会话<input value={query} onChange={(event) => { setQuery(event.target.value); setOffset(0); }} /></label>
      <label>会话类型<select value={kind} onChange={(event) => { setKind(event.target.value); setOffset(0); }}>
        <option value="">全部</option><option value="direct">单聊</option><option value="group">群聊</option>
        <option value="unknown">类型未知</option></select></label>
    </div>
    <fieldset disabled={busy}>
      <legend>会话（已选 {choices.length}）</legend>
      {rows.map((item) => <label className={styles.choice} key={item.key}>
        <input type="checkbox" checked={choices.some((choice) => choice.key === item.key)}
          onChange={(event) => {
            setPrepared(undefined);
            setChoices((current) => event.target.checked ? [...current, item]
              : current.filter((choice) => choice.key !== item.key));
          }} />
        {item.title} · {conversationLabels[item.kind]} · {item.count} 条
      </label>)}
    </fieldset>
    <div className={styles.actions}>
      <button className="secondary" type="button" disabled={!offset} onClick={() => setOffset(offset - PAGE)}>上一页</button>
      <button className="secondary" type="button" disabled={offset + PAGE >= total}
        onClick={() => setOffset(offset + PAGE)}>下一页</button>
    </div>
    <form ref={filterForm} className={styles.form} onChange={() => setPrepared(undefined)}
      onSubmit={(event) => void prepare(event)}>
      <fieldset disabled={busy}>
        <legend>本人身份与时间范围</legend>
        {choices.map((item) => <label key={item.key}>{item.title} 的本人发送者
          <select value={selves[item.key] || ""} onChange={(event) =>
            setSelves((current) => ({ ...current, [item.key]: event.target.value }))}>
            <option value="">仅归档 · 身份待核对</option>
            {item.participants.map(({ id, name }) => <option value={id} key={id}>{name} · {id}</option>)}
          </select>
        </label>)}
        <label>开始日期<input type="date" name="since" /></label>
        <label>结束日期<input type="date" name="until" /></label>
        <label className={styles.choice}><input type="checkbox" name="unknown" defaultChecked />包含日期未知的消息</label>
        {choices.some((item) => item.kind === "group") &&
          <label className={styles.choice}><input type="checkbox" name="groups" required />确认归档选中的群聊</label>}
        <label>消息类型（空选表示全部）
          <select name="message_kind" multiple>{Object.entries(messageLabels).map(([key, label]) =>
            <option key={key} value={key}>{label}</option>)}</select>
        </label>
      </fieldset>
      <button type="submit" disabled={busy || !choices.length}>预览所选范围</button>
    </form>
    {error && <p role="alert" className={styles.error}>{error}</p>}
    {prepared && <section className={styles.extra} aria-label="导入预览">
      <h3>导入预览</h3>
      <p>{prepared.preview.time_zone} · 选中 {prepared.preview.selected} 条 · 新增 {prepared.preview.new} 条
        · 已有 {prepared.preview.duplicate} 条 · 冲突 {prepared.preview.conflict} 条
        · 删除保护 {prepared.preview.blocked} 条</p>
      <p>日期未知 {prepared.preview.undated} 条，发送者身份不明 {prepared.preview.unknown_sender} 条，
        缺稳定消息 ID {prepared.preview.without_stable_id} 条。</p>
      <ul className={styles.list}>{prepared.preview.samples.map((item, index) => <li key={index}>
        <small>{item.conversation} · {item.sender ?? "发送者未知"} · {formatChatTime(item.occurred_at, prepared.preview.time_zone)}</small>
        <p className={styles.content}>{item.text || messageLabels[item.kind]}</p>
      </li>)}</ul>
      <button type="button" disabled={busy || !(prepared.preview.new + prepared.preview.duplicate)}
        onClick={() => void save()}>确认归档</button>
    </section>}
    <div className={styles.actions}><button type="button" disabled={busy} className="secondary" onClick={onReset}>更换来源</button></div>
  </section>;
}
