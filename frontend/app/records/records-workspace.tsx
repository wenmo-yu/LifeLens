"use client";

import { useSearchParams } from "next/navigation";
import { SiteHeader } from "@/components/site-chrome";
import { ExtractionCandidates, ExtractionReceipts } from "@/components/model-extraction";
import { PersonalModelTask, usePersonalModelCapability } from "@/components/personal-model-task";
import { SourceReview, usePendingSources } from "@/components/source-review";
import {
  ApiError, createPersonalRecord, deletePersonalRecord, downloadPersonalRecords,
  editPersonalRecord, listPersonalRecords, readPersonalRecord, personalSourceScope,
  type ModelExtraction, type PersonalRecord,
} from "@/lib/api";
import { useEffect, useRef, useState, type FormEvent } from "react";
import { usePersonalSessionRevision } from "@/lib/use-personal-session";
import styles from "./records.module.css";

const pageSize = 20;
const timestamp = new Intl.DateTimeFormat("zh-CN", { dateStyle: "medium", timeStyle: "short" });

type Draft = { id?: string; revision?: number; body: string; date: string; correction: boolean };
type RecordChange = { deletedId?: string };
const emptyDraft: Draft = { body: "", date: "", correction: false };

function message(error: unknown) {
  return error instanceof Error ? error.message : "操作失败，请重试。";
}

export function RecordsWorkspace() {
  const params = useSearchParams();
  const session = usePersonalSessionRevision();
  const source = params.get("record");
  const revision = Number(params.get("revision"));
  return <RecordsBody key={`${session}:${source ?? ""}:${revision || 0}`} source={source}
    revision={Number.isInteger(revision) && revision > 0 ? revision : undefined} />;
}

function RecordsBody({ source, revision }: { source: string | null; revision?: number }) {
  const modelAvailable = usePersonalModelCapability();
  const [items, setItems] = useState<PersonalRecord[]>([]);
  const [loading, setLoading] = useState(true);
  const [listError, setListError] = useState("");
  const [offset, setOffset] = useState(0);
  const [refresh, setRefresh] = useState(0);
  const sourceReview = usePendingSources(refresh);
  const [draft, setDraft] = useState<Draft>(emptyDraft);
  const [opened, setOpened] = useState<PersonalRecord | null>(null);
  const [history, setHistory] = useState<PersonalRecord | null>(null);
  const [selection, setSelection] = useState<PersonalRecord | null>(null);
  const [confirmDelete, setConfirmDelete] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [status, setStatus] = useState("");
  const lastCreate = useRef<{ key: string; input: string } | null>(null);
  const channel = useRef<BroadcastChannel | null>(null);
  const detailRequest = useRef<AbortController | null>(null);

  useEffect(() => {
    if (!source) return;
    const controller = new AbortController();
    detailRequest.current = controller;
    void readPersonalRecord(source, revision, controller.signal).then((record) => {
      if (controller.signal.aborted) return;
      setOpened(record);
      setDraft({ id: record.id, revision: record.revision, body: record.body,
        date: record.event_date ?? "", correction: false });
    }, (failure) => {
      if (!controller.signal.aborted) setError(message(failure));
    });
    return () => controller.abort();
  }, [source, revision]);

  useEffect(() => {
    const controller = new AbortController();
    void listPersonalRecords(offset, pageSize + 1, controller.signal).then((next) => {
      if (!controller.signal.aborted) {
        setItems(next);
        setListError("");
        setLoading(false);
      }
    }, (failure) => {
      if (!controller.signal.aborted) {
        setItems([]);
        setListError(message(failure));
        setLoading(false);
      }
    });
    return () => controller.abort();
  }, [offset, refresh]);

  useEffect(() => {
    const bus = new BroadcastChannel("lifelens-personal-records");
    channel.current = bus;
    bus.onmessage = ({ data }: MessageEvent<RecordChange>) => {
      if (data.deletedId) {
        const removed = data.deletedId;
        detailRequest.current?.abort();
        setItems((current) => current.filter((item) => item.id !== removed));
        setOpened((current) => current?.id === removed ? null : current);
        setDraft((current) => current.id === removed ? emptyDraft : current);
        setHistory((current) => current?.id === removed ? null : current);
        setSelection((current) => current?.id === removed ? null : current);
        setConfirmDelete(false);
      }
      setRefresh((value) => value + 1);
    };
    const onFocus = () => setRefresh((value) => value + 1);
    window.addEventListener("focus", onFocus);
    return () => {
      channel.current = null;
      bus.close();
      window.removeEventListener("focus", onFocus);
      detailRequest.current?.abort();
    };
  }, []);

  function resetDetails() {
    detailRequest.current?.abort();
    setHistory(null);
    setSelection(null);
    setConfirmDelete(false);
  }

  function startNew() {
    resetDetails();
    setOpened(null);
    setDraft(emptyDraft);
    setError("");
    setStatus("");
    lastCreate.current = null;
  }

  async function open(item: PersonalRecord) {
    resetDetails();
    setBusy(true);
    setError("");
    setStatus("");
    const controller = new AbortController();
    detailRequest.current = controller;
    try {
      const record = await readPersonalRecord(item.id, undefined, controller.signal);
      if (!controller.signal.aborted) {
        setOpened(record);
        setDraft({ id: record.id, revision: record.revision, body: record.body,
          date: record.event_date ?? "", correction: false });
      }
    } catch (failure) {
      if (!controller.signal.aborted) setError(message(failure));
    } finally {
      setBusy(false);
    }
  }

  async function save(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!draft.body.trim()) {
      setError("请输入记录正文。");
      return;
    }
    setError("");
    setStatus("");
    setBusy(true);
    const input = { body: draft.body, event_date: draft.date || null };
    try {
      if (draft.id && draft.revision !== undefined) {
        const record = await editPersonalRecord(draft.id, {
          ...input, revision: draft.revision, correction: draft.correction,
        });
        setOpened(record);
        setDraft({ id: record.id, revision: record.revision, body: record.body,
          date: record.event_date ?? "", correction: false });
        resetDetails();
      } else {
        const serialized = JSON.stringify(input);
        if (lastCreate.current?.input !== serialized) {
          lastCreate.current = { key: crypto.randomUUID(), input: serialized };
        }
        await createPersonalRecord(input, lastCreate.current.key);
        setDraft(emptyDraft);
        lastCreate.current = null;
        setOffset(0);
      }
      setStatus("记录已保存。");
      setRefresh((value) => value + 1);
      channel.current?.postMessage({});
    } catch (failure) {
      setError(message(failure));
    } finally {
      setBusy(false);
    }
  }

  async function forget() {
    if (!opened) return;
    setBusy(true);
    setError("");
    const id = opened.id;
    try {
      await deletePersonalRecord(id, opened.revision);
      startNew();
      setStatus("记录和历史版本已删除。");
      setItems((current) => current.filter((item) => item.id !== id));
      setRefresh((value) => value + 1);
      channel.current?.postMessage({ deletedId: id });
    } catch (failure) {
      setError(message(failure));
    } finally {
      setBusy(false);
    }
  }

  async function peekHistory(revision: number) {
    if (!opened) return;
    if (revision >= opened.revision) {
      setHistory(null);
      return;
    }
    detailRequest.current?.abort();
    const controller = new AbortController();
    detailRequest.current = controller;
    setHistory(null);
    setError("");
    try {
      const record = await readPersonalRecord(opened.id, revision, controller.signal);
      if (!controller.signal.aborted) setHistory(record);
    } catch (failure) {
      if (!controller.signal.aborted) setError(message(failure));
    }
  }

  async function download(format: "json" | "md") {
    if (!selection) return;
    setBusy(true);
    setError("");
    try {
      const blob = await downloadPersonalRecords([{ id: selection.id, revision: selection.revision }], format);
      const url = URL.createObjectURL(blob);
      const anchor = document.createElement("a");
      anchor.href = url;
      anchor.download = "lifelens-records." + format;
      anchor.click();
      window.setTimeout(() => URL.revokeObjectURL(url), 1000);
      setSelection(null);
      setStatus("已交给系统下载。");
    } catch (failure) {
      setSelection(null);
      setError(failure instanceof ApiError && failure.status === 409
        ? "记录已有更新。请重新打开记录后预览。" : message(failure));
    } finally {
      setBusy(false);
    }
  }

  return <main className="site-page">
    <SiteHeader active="records" />
    <div className={styles.workspace}>
      <header className={styles.title}>
        <div>
          <h1>个人记录</h1>
            <p>记录保存在当前工作区。发生日期可以留空。</p>
        </div>
        <button type="button" className="secondary" onClick={startNew} disabled={busy}>新建记录</button>
      </header>
      <div className={styles.columns}>
        <section className={styles.panel} aria-label="记录列表">
          <div className={styles.actions}>
            <h2>已保存记录</h2>
            <button type="button" className="secondary" onClick={() => {
              setLoading(true);
              setRefresh((value) => value + 1);
            }}>刷新</button>
          </div>
          {loading ? <p>正在读取…</p> : listError ? <p role="alert">{listError}</p> : <>
            {items.length === 0 && <p>{offset === 0 ? "还没有个人记录。" : "这一页没有记录。"}</p>}
            <ul className={styles.list}>
              {items.slice(0, pageSize).map((item) => <li key={item.id}>
                <button type="button" className="secondary" onClick={() => { void open(item); }}
                  aria-pressed={opened?.id === item.id} disabled={busy}>
                  <strong>{item.body}</strong>
                  <small>{item.event_date ?? "发生日期未填写"} · 录入 {timestamp.format(new Date(item.recorded_at))}</small>
                </button>
              </li>)}
            </ul>
            {(offset > 0 || items.length > pageSize) && <div className={styles.actions}>
              <button type="button" className="secondary" disabled={busy || offset === 0}
                onClick={() => { setLoading(true); setOffset(offset - pageSize); }}>上一页</button>
              <button type="button" className="secondary" disabled={busy || items.length <= pageSize}
                onClick={() => { setLoading(true); setOffset(offset + pageSize); }}>下一页</button>
            </div>}
          </>}
        </section>
        <section className={styles.panel} aria-label="记录编辑">
          <h2>{opened ? "编辑记录" : "新建记录"}</h2>
          {!loading && !listError && <form className={styles.form} onSubmit={save}>
            <label>记录正文<textarea autoComplete="off" rows={9} value={draft.body} maxLength={65536}
              onChange={(event) => setDraft({ ...draft, body: event.target.value })} required disabled={busy} /></label>
            <label>发生日期<input type="date" value={draft.date}
              onChange={(event) => setDraft({ ...draft, date: event.target.value })} disabled={busy} /></label>
            {!!opened && <label><input type="checkbox" checked={draft.correction} disabled={busy}
              onChange={(event) => setDraft({ ...draft, correction: event.target.checked })} />
              这是对既有事实的纠正（旧版本保留，派生陈述与模型结果转待复核）</label>}
            <div className={styles.actions}>
              <button type="submit" disabled={busy}>{opened ? "保存修改" : "保存记录"}</button>
              {opened && <>
                <button type="button" className="secondary" disabled={busy}
                  onClick={() => setSelection(opened)}>预览导出</button>
                <button type="button" className="secondary" disabled={busy}
                  onClick={() => setConfirmDelete(true)}>删除记录</button>
              </>}
            </div>
          </form>}
          {error && <p role="alert" className={styles.error}>{error}</p>}
          {status && <p role="status">{status}</p>}
          {opened && <SourceReview source={sourceReview.find("record", opened.id)}
            revision={opened.revision} disabled={busy} onConfirmed={sourceReview.clear} />}
          {opened && modelAvailable && !revision && <details className={styles.extra}
            key={opened.id + ":" + opened.revision}>
            <summary>从这条记录整理档案或目标</summary>
            <p>预览后可单次授权分析。逐条核对引文，编辑并确认需要保留的候选。</p>
            <PersonalModelTask<ModelExtraction>
              recoveryKey={`lifelens:model:${personalSourceScope()}:record:${opened.id}:${opened.revision}`}
              selection={{ operation: "record_extract", source_id: opened.id, revision: opened.revision }}
              label="预览记录提取资料"
              render={(task, extraction, finish, _selection, receipts) =>
                <ExtractionCandidates task={task} extraction={extraction} receipts={receipts} finish={finish} />}
              renderReceipts={(receipts) => <ExtractionReceipts saved={receipts} />} />
          </details>}
          {opened && opened.revision > 1 && <details className={styles.extra}>
            <summary>历史版本</summary>
            <label>查看第几版<input type="number" min={1} max={opened.revision - 1}
              onChange={(event) => { if (event.target.validity.valid && event.target.valueAsNumber >= 1) {
                void peekHistory(event.target.valueAsNumber);
              } else setHistory(null); }} /></label>
            {history && <div><p>版本 {history.revision} · {history.event_date ?? "发生日期未填写"}</p>
              <p className={styles.content}>{history.body}</p></div>}
          </details>}
          {selection && <section className={styles.extra} aria-label="导出预览">
            <h3>导出预览</h3>
            <p>版本 {selection.revision} · {selection.event_date ?? "发生日期未填写"}</p>
            <p className={styles.content}>{selection.body}</p>
            <div className={styles.actions}>
              <button type="button" disabled={busy} onClick={() => { void download("md"); }}>下载 Markdown</button>
              <button type="button" disabled={busy} onClick={() => { void download("json"); }}>下载 JSON</button>
              <button type="button" className="secondary" disabled={busy} onClick={() => setSelection(null)}>取消</button>
            </div>
          </section>}
          {confirmDelete && <section className={styles.extra} aria-label="确认删除">
            <p>永久删除这条记录及其历史版本？已下载的副本仍需自行处理。</p>
            <div className={styles.actions}>
              <button type="button" disabled={busy} onClick={() => { void forget(); }}>确认删除</button>
              <button type="button" className="secondary" disabled={busy} onClick={() => setConfirmDelete(false)}>取消</button>
            </div>
          </section>}
        </section>
      </div>
    </div>
  </main>;
}
