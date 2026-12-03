"use client";

import Link from "next/link";
import { ExtractionCandidates } from "@/components/model-extraction";
import { PersonalModelTask, usePersonalModelCapability } from "@/components/personal-model-task";
import { SiteHeader } from "@/components/site-chrome";
import {
  commitPersonalImport, deletePersonalImport, listModelImportMessages, listPersonalImports,
  previewPersonalImport, type ImportBatch, type ImportPreview, type ModelExtraction,
} from "@/lib/api";
import { previewSummary } from "@/lib/profile-s2";
import { usePersonalSessionRevision } from "@/lib/use-personal-session";
import { useEffect, useState } from "react";
import styles from "../profile/s2.module.css";

const timestamp = new Intl.DateTimeFormat("zh-CN", { dateStyle: "medium", timeStyle: "short" });

function message(error: unknown) {
  return error instanceof Error ? error.message : "操作失败，请重试。";
}

async function readFile(file: File): Promise<{ content: string; encoding: "text" | "base64" }> {
  if (file.name.toLowerCase().endsWith(".zip")) {
    const bytes = new Uint8Array(await file.arrayBuffer());
    let binary = "";
    for (const byte of bytes) binary += String.fromCharCode(byte);
    return { content: btoa(binary), encoding: "base64" };
  }
  return { content: await file.text(), encoding: "text" };
}

export function ImportWorkspace() {
  return <ImportBody key={usePersonalSessionRevision()} />;
}

function ImportBody() {
  const modelAvailable = usePersonalModelCapability();
  const [filename, setFilename] = useState("");
  const [content, setContent] = useState("");
  const [encoding, setEncoding] = useState<"text" | "base64">("text");
  const [preview, setPreview] = useState<ImportPreview | null>(null);
  const [batches, setBatches] = useState<ImportBatch[]>([]);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [modelBatch, setModelBatch] = useState<string | null>(null);

  async function loadBatches() {
    setBatches(await listPersonalImports());
  }

  useEffect(() => {
    let active = true;
    void listPersonalImports().then((next) => {
      if (!active) return;
      setBatches(next);
      setError("");
    }, (failure) => {
      if (active) setError(message(failure));
    });
    return () => { active = false; };
  }, []);

  async function chooseFile(file: File | undefined) {
    if (!file) return;
    setError("");
    setNotice("");
    setBusy(true);
    try {
      const input = await readFile(file);
      setFilename(file.name);
      setContent(input.content);
      setEncoding(input.encoding);
      setPreview(null);
    } catch (failure) {
      setError(message(failure));
    } finally {
      setBusy(false);
    }
  }

  async function run(action: () => Promise<void | string>, ok: string) {
    setBusy(true);
    setError("");
    setNotice("");
    try {
      const detail = await action();
      await loadBatches();
      setNotice(detail ?? ok);
    } catch (failure) {
      setError(message(failure));
    } finally {
      setBusy(false);
    }
  }

  return (
    <main className="site-page">
      <SiteHeader active="import" />
      <div className={styles.workspace}>
        <div className={styles.heading}>
          <h1>资料导入</h1>
          <span className={styles.muted}>在当前工作区解析 · 原文可撤回</span>
        </div>
        {error && <p role="alert" className={styles.error}>{error}</p>}
        {notice && <p role="status" className={styles.notice}>{notice}</p>}

        <section className={styles.card}>
          <h2>选择资料</h2>
          <div className={styles.form}>
            <input type="file" disabled={busy} accept=".json,.md,.markdown,.zip,text/plain"
              onChange={(event) => void chooseFile(event.target.files?.[0])} />
            <label>
              文件名
              <input className={styles.input} value={filename} disabled={busy} onChange={(event) => {
                setFilename(event.target.value);
                setPreview(null);
              }} />
            </label>
            <label>
              文件内容（ZIP 使用 Base64）
              <textarea className={styles.textarea} value={content} disabled={busy} onChange={(event) => {
                setContent(event.target.value);
                setPreview(null);
              }} />
            </label>
            <div className={styles.actions}>
              <button className={styles.button} disabled={busy || !filename || !content}
                onClick={() => void run(async () => {
                  setPreview(await previewPersonalImport({ filename, content, encoding }));
                }, "预览已生成。")}>
                预览
              </button>
              <button className={`${styles.button} ${styles.buttonSecondary}`} disabled={busy || !preview}
                onClick={() => void run(async () => {
                  const result = await commitPersonalImport(
                    { filename, content, encoding }, crypto.randomUUID(),
                  );
                  setPreview(null);
                  return `资料已保存。新增 ${result.saved_messages} 条消息，生成 ${result.proposals_created} 条候选。`;
                }, "资料已保存。")}>
                保存并生成候选
              </button>
              {modelAvailable && <button type="button" className="secondary" disabled={busy || !preview}
                onClick={() => void run(async () => {
                  await commitPersonalImport({ filename, content, encoding, create_proposals: false },
                    crypto.randomUUID());
                  setPreview(null);
                }, "原文已保存，可从已保存批次选择 AI 提取。")}>
                仅保存原文
              </button>}
            </div>
            <Link href="/profile">去个人档案审核候选 ↗</Link>
          </div>
        </section>

        {preview && <section className={styles.card}>
          <h2>预览：{preview.filename}</h2>
          <p className={styles.muted}>{previewSummary(preview)}</p>
          {preview.unsupported.map((item) => <p className={styles.muted} key={item}>{item}</p>)}
          {preview.messages.slice(0, 20).map((item, index) => (
            <div className={styles.item} key={`${item.message_id ?? index}`}>
              <p className={styles.itemText}>{item.excerpt}</p>
              <div className={styles.meta}>
                <span>{item.role}</span><span>{item.branch}</span>
                {item.occurred_at && <span>{timestamp.format(new Date(item.occurred_at))}</span>}
              </div>
            </div>
          ))}
        </section>}

        <section className={styles.card}>
          <h2>已保存批次</h2>
          {batches.length === 0 && <p className={styles.muted}>还没有导入资料。</p>}
          {batches.map((batch) => (
            <div className={styles.item} key={batch.id}>
              <p className={styles.itemText}>{batch.filename}</p>
              <div className={styles.meta}>
                <span>{batch.source_format}</span>
                <span>{String(batch.summary.message_count ?? 0)} 条消息</span>
                <span>{timestamp.format(new Date(batch.created_at))}</span>
              </div>
              <button className={`${styles.button} ${styles.buttonSecondary}`} disabled={busy}
                onClick={() => void run(() => deletePersonalImport(batch.id), "批次及衍生候选已撤回。")}>
                撤回资料
              </button>
              {modelAvailable && <button type="button" className="secondary" disabled={busy}
                aria-expanded={modelBatch === batch.id}
                onClick={() => setModelBatch((current) => current === batch.id ? null : batch.id)}>
                选取消息进行 AI 提取
              </button>}
              {modelAvailable && modelBatch === batch.id && <ImportModel key={batch.id} id={batch.id} />}
            </div>
          ))}
        </section>
      </div>
    </main>
  );
}

function ImportModel({ id }: { id: string }) {
  const [page, setPage] = useState<Awaited<ReturnType<typeof listModelImportMessages>> | null>(null);
  const [offset, setOffset] = useState(0);
  const [selected, setSelected] = useState<string[]>([]);
  const [error, setError] = useState("");
  useEffect(() => {
    const controller = new AbortController();
    void listModelImportMessages(id, offset, controller.signal).then((items) => {
      if (!controller.signal.aborted) setPage(items);
    }).catch((cause) => {
      if (!controller.signal.aborted) setError(message(cause));
    });
    return () => controller.abort();
  }, [id, offset]);
  function turnPage(next: number) {
    setSelected([]);
    setPage(null);
    setError("");
    setOffset(next);
  }
  if (error) return <p role="alert">{error}</p>;
  if (!page) return <p role="status">正在读取本批次消息…</p>;
  return <section className={styles.form} aria-label="选择要发送给模型的聊天消息">
    {page.items.length ? <fieldset>
      <legend>选择最多 8 条本人主分支消息</legend>
      {page.items.map((item) => <div className={styles.item} key={item.id}>
        <label>
          <input type="checkbox" checked={selected.includes(item.id)}
            disabled={selected.length >= 8 && !selected.includes(item.id)} onChange={(event) => {
              setSelected((current) => event.target.checked
                ? [...current, item.id] : current.filter((key) => key !== item.id));
            }} />
          {" "}{item.content}
        </label>
      </div>)}
    </fieldset> : <p>本批次没有可选的本人主分支消息。</p>}
    <div className={styles.actions}>
      {offset > 0 && <button type="button" className="secondary"
        onClick={() => turnPage(Math.max(0, offset - 20))}>上一批消息</button>}
      {page.next_offset !== null && <button type="button" className="secondary"
        onClick={() => turnPage(page.next_offset!)}>下一批消息</button>}
    </div>
    <PersonalModelTask<ModelExtraction> key={selected.join(",")} label="预览本次 AI 提取资料"
      selection={selected.length ? { operation: "import_extract", source_id: id, message_ids: selected } : null}
      render={(task, output) => <ExtractionCandidates task={task} extraction={output} />}
    />
  </section>;
}
