"use client";

import {
  SESSION_CHANGE,
  authorizePersonalModel,
  personalModelCapability,
  previewPersonalModel,
  revokePersonalModel,
  runPersonalModel,
  type PersonalModelPreview,
  type PersonalModelSelection,
} from "@/lib/api";
import { useEffect, useRef, useState, type ReactNode } from "react";
import styles from "@/app/records/records.module.css";

export function usePersonalModelCapability() {
  const [available, setAvailable] = useState(false);
  useEffect(() => {
    let controller: AbortController | null = null;
    function load() {
      controller?.abort();
      setAvailable(false);
      const current = new AbortController();
      controller = current;
      void personalModelCapability(current.signal).then((data) => {
        if (!current.signal.aborted) setAvailable(data.available);
      }).catch(() => undefined);
    }
    load();
    window.addEventListener(SESSION_CHANGE, load);
    return () => {
      controller?.abort();
      window.removeEventListener(SESSION_CHANGE, load);
    };
  }, []);
  return available;
}

export function PersonalModelTask<T>({ label, selection, render }: {
  label: string;
  selection: PersonalModelSelection | null;
  render: (task: string, result: T, finish: () => void) => ReactNode;
}) {
  const [preview, setPreview] = useState<PersonalModelPreview | null>(null);
  const [task, setTask] = useState<string | null>(null);
  const [result, setResult] = useState<{ value: T } | null>(null);
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState("");
  const [error, setError] = useState("");
  const [pending, setPending] = useState<string | null>(null);
  const active = useRef<AbortController | null>(null);

  function clear() {
    setTask(null);
    setResult(null);
    setPreview(null);
    setPending(null);
  }

  useEffect(() => {
    function reset() {
      active.current?.abort();
      active.current = null;
      clear();
      setError("");
      setMessage("");
      setBusy(false);
    }
    window.addEventListener(SESSION_CHANGE, reset);
    return () => {
      active.current?.abort();
      window.removeEventListener(SESSION_CHANGE, reset);
    };
  }, []);

  async function request(action: (signal: AbortSignal) => Promise<void>) {
    if (active.current) return;
    const controller = new AbortController();
    active.current = controller;
    setBusy(true);
    setError("");
    setMessage("");
    try {
      await action(controller.signal);
    } catch (cause) {
      if (!controller.signal.aborted) {
        setError(cause instanceof Error ? cause.message : "模型操作未完成。");
      }
    } finally {
      if (active.current === controller) {
        active.current = null;
        setBusy(false);
      }
    }
  }

  function showPreview() {
    if (!selection) return;
    void request(async (signal) => {
      const data = await previewPersonalModel(selection, signal);
      if (!signal.aborted) setPreview(data);
    });
  }

  function send() {
    if (!preview || !selection) return;
    const key = pending ?? crypto.randomUUID();
    setPending(key);
    void request(async (signal) => {
      const grant = await authorizePersonalModel(selection, preview.fingerprint, key, signal);
      if (signal.aborted) return;
      setTask(grant.id);
      setPreview(null);
      const output = await runPersonalModel<T>(grant.id, signal);
      if (!signal.aborted) setResult({ value: output.result });
    });
  }

  async function revoke() {
    const target = task;
    if (!target) return;
    active.current?.abort();
    active.current = null;
    setResult(null);
    await request(async (signal) => {
      await revokePersonalModel(target);
      if (!signal.aborted) {
        clear();
        setMessage("已撤回授权。接收方可能保留已经收到的内容。");
      }
    });
  }

  return <div className={styles.extra}>
    {message && <p role="status">{message}</p>}
    {error && <p role="alert" className={styles.error}>{error}</p>}
    {preview ? <>
      <h3>{preview.purpose} · 发送预览</h3>
      <p>{preview.target.provider} · {preview.target.model}</p>
      <p className={styles.content}>{preview.target.endpoint}</p>
      <p>授权五分钟内可用一次。输入上限 {preview.target.max_input_bytes} 字节，
        输出上限 {preview.target.max_output_tokens} token。接收方可能保留收到的内容。</p>
      <pre className={styles.content}>{JSON.stringify(preview.inputs, null, 2)}</pre>
      <div className={styles.actions}>
        <button type="button" disabled={busy} onClick={send}>确认并发送一次</button>
        <button type="button" className="secondary" disabled={busy}
          onClick={clear}>取消预览</button>
      </div>
    </> : task ? <>
      {busy && <p role="status">正在生成候选…</p>}
      {result && render(task, result.value, clear)}
      <button type="button" className="secondary" onClick={() => void revoke()}>撤回本次模型授权</button>
    </> : <button type="button" className="secondary" disabled={!selection || busy}
      onClick={showPreview}>{label}</button>}
  </div>;
}
