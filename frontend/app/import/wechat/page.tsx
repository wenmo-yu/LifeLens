"use client";

import { useEffect, useRef, useState, type FormEvent } from "react";
import Link from "next/link";
import { SiteHeader } from "@/components/site-chrome";
import { usePersonalSessionRevision } from "@/lib/use-personal-session";
import { mediaCapabilities, ocrPreview, personalApiTarget } from "@/lib/api";
import {
  cancelImportJob, commitImportJob, conversationLabels, describe, discardScan, formatChatTime,
  listImportJobs, listScanned, listStagedMessages, localZone, messageLabels, previewArchive,
  previewImportJob, saveArchive, scanFiles, createImportJob,
  type ArchiveBatch, type ArchiveSelection, type ImportJob, type ImportPreview,
  type ImportSelection, type ImportJobPreview, type Scan, type ScannedSession,
} from "@/lib/chat-archive";
import styles from "../../records/records.module.css";

const PAGE = 20;

export default function WechatPage() {
  const revision = usePersonalSessionRevision();
  return <main className="site-page">
    <SiteHeader active="import" />
    <div className={styles.workspace}>
      <header className={styles.title}>
        <div>
          <h1>导入微信聊天</h1>
          <p>在本地解析你选择的聊天导出文件，先预览与确认，再写入会话归档。</p>
        </div>
      </header>
      <Wizard key={revision} />
    </div>
  </main>;
}

function Wizard() {
  const [job, setJob] = useState<ImportJob>();
  const [scan, setScan] = useState<Scan>();
  const [saved, setSaved] = useState<ArchiveBatch>();
  const [committed, setCommitted] = useState<string>();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [dropped, setDropped] = useState<File[]>([]);
  const [mode, setMode] = useState<"files" | "paste" | "screenshot">("files");
  const [ocr, setOcr] = useState<Awaited<ReturnType<typeof mediaCapabilities>> | null>(null);
  const [ocrText, setOcrText] = useState("");
  const [ocrWarnings, setOcrWarnings] = useState<string[]>([]);
  const target = personalApiTarget();

  useEffect(() => {
    const controller = new AbortController();
    void mediaCapabilities(controller.signal).then(setOcr, () => setOcr(null));
    return () => controller.abort();
  }, []);

  async function readScreenshot(file: File | undefined) {
    if (!file) return;
    setError("");
    setOcrText("");
    setOcrWarnings([]);
    try {
      const result = await ocrPreview(file);
      setOcrText(result.text);
      setOcrWarnings(result.warnings);
    } catch (failure) {
      setError(describe(failure));
    }
  }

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
    data.set("request_key", crypto.randomUUID());
    setBusy(true);
    setError("");
    try {
      const created = await createImportJob(data);
      if (created.status === "ready_for_review") setJob(created);
      else setScan(await scanFiles(data));
    } catch (failure) {
      setError(describe(failure));
    } finally {
      setBusy(false);
    }
  }

  if (committed) return <section className={styles.panel} aria-label="导入结果">
    <h2>聊天资料已归档</h2>
    <p>批次 {committed}。刷新页面后可继续查看来源或安排分析。</p>
    <div className={styles.actions}>
      <Link href="/conversations">浏览会话和安排分析</Link>
      <button type="button" className="secondary" onClick={() => {
        setCommitted(undefined); setJob(undefined); setDropped([]);
      }}>继续导入</button>
    </div>
  </section>;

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
    <p>直接连接微信和读取官方备份暂未开放。存档覆盖范围取决于你提供的资料；联系人和日期选择只来自你导入的这份资料，不代表微信完整账号。</p>
    <ol className={styles.steps}>
      <li>选择可读存档、手动复制的文字，或稍后启用的截图入口。</li>
      <li>核对本人标识、群聊与时间范围；未确认身份只归档，不参与分析。</li>
      <li>预览本次范围后确认归档，再选择会话安排分析。</li>
    </ol>
    {target.remote && <p role="alert" className={styles.error}>
      当前工作区为远程地址（{target.label}）。开始扫描即表示你确认把所选文件上传到该服务器；如需全程本机处理，请切换到本地桌面工作区。
    </p>}
    <p><a href="/samples/synthetic-chat.csv" download>下载示例 CSV</a> · 示例文件仅用于体验导入流程，建议在独立工作区试用。</p>
    <div className={styles.actions}><Link href="/conversations">会话与来源管理</Link>
      <Link href="/import">ChatGPT 与其他资料</Link></div>
    {job ? <JobScope job={job} onCommitted={setCommitted} onReset={() => setJob(undefined)} /> :
      scan ? <SelectScope scan={scan} onSaved={setSaved} onReset={() => {
      void discardScan(scan.id).catch((failure) => setError(describe(failure)));
      setScan(undefined);
      setDropped([]);
    }} /> : <section className={styles.panel}>
      <h2>选择来源</h2>
      <form className={styles.form} onSubmit={(event) => void start(event)}>
        <label>导入方式<select value={mode} onChange={(event) => {
          setMode(event.target.value === "screenshot" ? "screenshot"
            : event.target.value === "paste" ? "paste" : "files");
        }}><option value="files">有聊天存档</option><option value="paste">从微信主动复制</option>
          <option value="screenshot" disabled={!ocr?.ocr.available}>
            聊天截图{ocr?.ocr.available ? "（本地 OCR）" : "（本地 OCR 不可用）"}
          </option></select></label>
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
        </> : mode === "paste" ? <>
          <label>会话名称<input name="title" maxLength={200} placeholder="例如，与学习伙伴的对话" /></label>
          <label>粘贴聊天文字<textarea name="pasted" rows={9} required maxLength={65_000} /></label>
          <p>复制内容如缺少时间或稳定发送者标识，可归档为待核对对话；下一步可把显示名标注为本人。不会监听剪贴板。</p>
        </> : ocr?.ocr.available ? <>
          <label>会话名称<input name="title" maxLength={200} placeholder="例如，与学习伙伴的对话" /></label>
          <label>选择本地截图<input type="file" accept=".png,.jpg,.jpeg,.webp,.bmp"
            onChange={(event) => void readScreenshot(event.target.files?.[0])} /></label>
          <label>校对识别文字<textarea name="pasted" rows={9} required maxLength={65_000}
            value={ocrText} onChange={(event) => setOcrText(event.target.value)} /></label>
          {!!ocrWarnings.length && <div role="status" className={styles.extra}>
            {ocrWarnings.map((item) => <p key={item}>{item}</p>)}
          </div>}
          <p>截图只在本机识别，确认归档前不会保存图片或识别副本；发送者与日期必须人工校对。</p>
        </> : <>
          <p role="status">本地 OCR 依赖未就绪（{ocr?.ocr.missing_dependencies.join("、") || "检测中"}）。图片不会外发；请使用文件或主动复制入口。</p>
        </>}
        <button type="submit" disabled={busy || (mode === "screenshot" && (!ocr?.ocr.available || !ocrText.trim()))}>
          {busy ? "正在扫描…" : "扫描所选资料"}
        </button>
      </form>
      {error && <p role="alert" className={styles.error}>{error}</p>}
    </section>}
    <ImportJobPanel />
  </>;
}

function JobScope({ job, onCommitted, onReset }: {
  job: ImportJob; onCommitted: (batch: string) => void; onReset: () => void;
}) {
  const [items, setItems] = useState<Awaited<ReturnType<typeof listStagedMessages>>>();
  const [selection, setSelection] = useState<ImportSelection>({
    sessions: [], selves: {}, kinds: [], include_groups: false,
    include_undated: false, since: "", until: "",
  });
  const [preview, setPreview] = useState<ImportJobPreview>();
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    const controller = new AbortController();
    // Pull every page so sessions beyond the first page are selectable.
    (async () => {
      const first = await listStagedMessages(job.id, 0, controller.signal);
      const collected = [...first.items];
      let offset = first.next_offset;
      while (offset !== null && !controller.signal.aborted) {
        const page = await listStagedMessages(job.id, offset, controller.signal);
        collected.push(...page.items);
        offset = page.next_offset;
      }
      if (!controller.signal.aborted) {
        setItems({ total: collected.length, next_offset: null, items: collected });
        setSelection((current) => ({ ...current, sessions: [] }));
      }
    })().catch((failure) => setError(describe(failure)));
    return () => controller.abort();
  }, [job.id]);

  // Any scope change invalidates the previously calculated preview, so the
  // fingerprint used to commit always matches what the user actually sees.
  function updateScope(change: Partial<ImportSelection>) {
    setPreview(undefined);
    setSelection((current) => ({ ...current, ...change }));
  }

  async function prepare() {
    setBusy(true); setError("");
    const payload: ImportSelection = {
      ...selection,
      since: selection.since || null,
      until: selection.until || null,
    };
    try { setPreview(await previewImportJob(job.id, payload)); }
    catch (failure) { setError(describe(failure)); }
    finally { setBusy(false); }
  }

  async function publish() {
    if (!preview) return;
    setBusy(true); setError("");
    try {
      const result = await commitImportJob(job.id, preview.fingerprint, crypto.randomUUID());
      onCommitted(result.batch_id);
    } catch (failure) { setError(describe(failure)); }
    finally { setBusy(false); }
  }

  const sessions = Array.from(new Set(items?.items.map((item) => item.session_key) || []));
  const sendersFor = (key: string) =>
    Array.from(new Set(items?.items.filter((item) => item.session_key === key)
      .map((item) => item.sender || "").filter(Boolean) || []));
  const kinds = Array.from(new Set(items?.items.map((item) => item.message_type) || []));
  const hasGroup = items?.items.some((item) => item.kind === "group") ?? false;

  return <section className={styles.panel} aria-label="持久导入任务">
    <h2>导入任务 {job.id.slice(0, 8)}</h2>
    <p>状态：{job.status} · 暂存 {job.message_count} 条（{items?.total ?? 0} 条已加载）。刷新后可在下方“导入任务”中继续。</p>
    <p>请逐个会话核对本人标识；未标注的显示名只归档，不参与本人认知分析。</p>
    {sessions.map((key) => {
      const first = items?.items.find((item) => item.session_key === key);
      const title = first?.title || "未命名会话";
      const group = first?.kind === "group";
      return <div key={key} className={styles.choice}>
        <label><input type="checkbox" checked={selection.sessions.includes(key)}
          onChange={(event) => updateScope({
            sessions: event.target.checked
              ? [...selection.sessions, key]
              : selection.sessions.filter((item) => item !== key),
          })} /> {title}{group ? "（群聊）" : ""}</label>
        <label>{title} 的本人发送者<select value={selection.selves[key] || ""}
          onChange={(event) => updateScope({
            selves: event.target.value
              ? { ...selection.selves, [key]: event.target.value }
              : Object.fromEntries(Object.entries(selection.selves).filter(([item]) => item !== key)),
          })}><option value="">未确认</option>
            {sendersFor(key).map((sender) => <option key={sender} value={sender}>{sender}</option>)}
          </select></label>
      </div>;
    })}
    {hasGroup && <label className={styles.choice}><input type="checkbox" checked={!!selection.include_groups}
      onChange={(event) => updateScope({ include_groups: event.target.checked })} />包含群聊消息（默认不含）</label>}
    <fieldset className={styles.choice}>
      <legend>消息类型（不选则全部）</legend>
      {kinds.map((kind) => <label key={kind} className={styles.choice}>
        <input type="checkbox" checked={(selection.kinds || []).includes(kind)}
          onChange={(event) => updateScope({
            kinds: event.target.checked
              ? [...(selection.kinds || []), kind]
              : (selection.kinds || []).filter((item) => item !== kind),
          })} /> {messageLabels[kind] || kind}
      </label>)}
    </fieldset>
    <label>开始日期<input type="date" value={selection.since || ""}
      onChange={(event) => updateScope({ since: event.target.value })} /></label>
    <label>结束日期<input type="date" value={selection.until || ""}
      onChange={(event) => updateScope({ until: event.target.value })} /></label>
    <label className={styles.choice}><input type="checkbox" checked={!!selection.include_undated}
      onChange={(event) => updateScope({ include_undated: event.target.checked })} />包含日期未知的消息</label>
    <div className={styles.actions}>
      <button type="button" disabled={busy} onClick={() => void prepare()}>预览所选范围</button>
      <button type="button" className="secondary" disabled={busy || !preview} onClick={() => void publish()}>确认归档</button>
      <button type="button" className="secondary" onClick={onReset}>放弃本次暂存</button>
    </div>
    {preview && <div role="region" aria-label="导入预览">
      <p role="status">选中 {preview.selected} 条；日期未知 {preview.unknown_date} 条；冲突 {preview.conflicts} 条。</p>
    </div>}
    {error && <p role="alert" className={styles.error}>{error}</p>}
  </section>;
}

function ImportJobPanel() {
  const [jobs, setJobs] = useState<ImportJob[]>([]);
  const [error, setError] = useState("");
  useEffect(() => {
    const controller = new AbortController();
    void listImportJobs(0, controller.signal).then((rows) => {
      if (!controller.signal.aborted) setJobs(rows);
    }, (failure) => { if (!controller.signal.aborted) setError(describe(failure)); });
    return () => controller.abort();
  }, []);
  if (!jobs.length && !error) return null;
  return <section className={styles.panel} aria-label="持久化导入任务">
    <h2>导入任务</h2>
    {error && <p role="alert" className={styles.error}>{error}</p>}
    <ul className={styles.list}>{jobs.map((job) => <li key={job.id}>
      {job.account} · {job.status} · {job.message_count} 条 · {job.filenames.join("、")}
      {!["completed", "cancelled", "expired"].includes(job.status) &&
        <button type="button" className="secondary" onClick={() => {
          void cancelImportJob(job.id, job.revision).then((updated) => {
            setJobs((current) => current.map((item) => item.id === updated.id ? updated : item));
          }).catch((failure) => setError(describe(failure)));
        }}>取消</button>}
    </li>)}</ul>
  </section>;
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
  const [since, setSince] = useState("");
  const [until, setUntil] = useState("");
  const [includeUndated, setIncludeUndated] = useState(true);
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
      since: since || null, until: until || null,
      include_undated: includeUndated, kinds: form.getAll("message_kind").map(String),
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
        <label>开始日期<input type="date" name="since" value={since}
          onChange={(event) => { setSince(event.target.value); setIncludeUndated(false); }} /></label>
        <label>结束日期<input type="date" name="until" value={until}
          onChange={(event) => { setUntil(event.target.value); setIncludeUndated(false); }} /></label>
        <label className={styles.choice}><input type="checkbox" name="unknown" checked={includeUndated}
          onChange={(event) => setIncludeUndated(event.target.checked)} />包含日期未知的消息（指定日期后默认排除）</label>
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
