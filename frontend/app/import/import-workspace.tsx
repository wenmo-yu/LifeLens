"use client";

import Link from "next/link";
import { SiteHeader } from "@/components/site-chrome";
import {
  commitPersonalImport, deletePersonalImport, listPersonalImports,
  previewPersonalImport, type ImportBatch, type ImportPreview,
} from "@/lib/api";
import { previewSummary } from "@/lib/profile-s2";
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
  const [filename, setFilename] = useState("");
  const [content, setContent] = useState("");
  const [encoding, setEncoding] = useState<"text" | "base64">("text");
  const [preview, setPreview] = useState<ImportPreview | null>(null);
  const [batches, setBatches] = useState<ImportBatch[]>([]);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");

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
            </div>
          ))}
        </section>
      </div>
    </main>
  );
}
