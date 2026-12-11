"use client";

import { useState, type FormEvent } from "react";
import Link from "next/link";
import { SiteHeader } from "@/components/site-chrome";
import { createPersonalRecord, personalApiTarget } from "@/lib/api";
import { usePersonalSessionRevision } from "@/lib/use-personal-session";
import styles from "../records/records.module.css";

export default function CapturePage() {
  const revision = usePersonalSessionRevision();
  return <CaptureForm key={revision} />;
}

function CaptureForm() {
  const [body, setBody] = useState("");
  const [date, setDate] = useState("");
  const [source, setSource] = useState("");
  const [error, setError] = useState("");
  const [saved, setSaved] = useState(false);
  const target = personalApiTarget();
  async function save(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setError("");
    try {
      await createPersonalRecord(
        { body, event_date: date || null, source_note: source.trim() || null },
        crypto.randomUUID(),
      );
      setSaved(true);
      setBody("");
    } catch (failure) {
      setError(failure instanceof Error ? failure.message : "保存失败，请重试。");
    }
  }
  return <main className="site-page">
    <SiteHeader active="import" />
    <div className={styles.workspace}>
      <h1>快速采集</h1>
      <p>只记录你本次主动粘贴的聊天片段、个人记录或想法。不会监听剪贴板，也不会扫描其他应用。</p>
      {target.remote && <p role="alert" className={styles.error}>
        当前工作区是远程地址（{target.label}）。保存会把内容发送到该服务器。
      </p>}
      <section className={styles.panel}>
        <h2>本次采集</h2>
        <form className={styles.form} onSubmit={(event) => void save(event)}>
          <label>来源说明<input value={source} maxLength={120} required
            onChange={(event) => setSource(event.target.value)} placeholder="例如，与朋友的对话" /></label>
          <label>发生日期<input type="date" value={date} onChange={(event) => setDate(event.target.value)} /></label>
          <label>正文<textarea value={body} rows={10} maxLength={12_000} required
            onChange={(event) => setBody(event.target.value)} /></label>
          <button type="submit" disabled={!body.trim()}>保存为个人记录</button>
        </form>
        {saved && <p role="status">已保存为个人记录。可在 <Link href="/records">记录时间线</Link> 查看。</p>}
        {error && <p role="alert" className={styles.error}>{error}</p>}
      </section>
      <p>桌面端托盘「快速采集」会打开此页；全局快捷键尚未启用，若托盘不可用，请使用主导航或普通导入入口。</p>
    </div>
  </main>;
}
