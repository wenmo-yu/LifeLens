"use client";

import {
  ApiError,
  SESSION_CHANGE,
  authorizePersonalModel,
  personalModelCapability,
  previewPersonalModel,
  recoverPersonalModel,
  revokePersonalModel,
  runPersonalModel,
  streamPersonalModel,
  type AdoptedExtractionCandidate,
  type PersonalModelPreview,
  type PersonalModelSelection,
  type PersonalRankingOperation,
} from "@/lib/api";
import Link from "next/link";
import { useEffect, useRef, useState, type ReactNode } from "react";
import styles from "@/app/records/records.module.css";

export function usePersonalModelCapabilities() {
  const [capabilities, setCapabilities] = useState<{ available: boolean; ranking: PersonalRankingOperation[] }>(
    { available: false, ranking: [] },
  );
  useEffect(() => {
    let controller: AbortController | null = null;
    function load() {
      controller?.abort();
      setCapabilities({ available: false, ranking: [] });
      const current = new AbortController();
      controller = current;
      void personalModelCapability(current.signal).then((data) => {
        if (!current.signal.aborted) setCapabilities({ ...data, ranking: data.ranking ?? [] });
      }).catch(() => undefined);
    }
    load();
    window.addEventListener(SESSION_CHANGE, load);
    return () => {
      controller?.abort();
      window.removeEventListener(SESSION_CHANGE, load);
    };
  }, []);
  return capabilities;
}

export function usePersonalModelCapability() {
  return usePersonalModelCapabilities().available;
}

const running = (status: string) => status === "running" || status === "admitted";

export function PersonalModelTask<T>({ label, selection, recoveryKey, render, renderReceipts, requireCurrentSelection }: {
  label: string;
  selection: PersonalModelSelection | null;
  recoveryKey?: string;
  requireCurrentSelection?: boolean;
  render: (task: string, result: T, finish: () => void, selection: PersonalModelSelection | undefined,
    receipts: AdoptedExtractionCandidate[]) => ReactNode;
  renderReceipts?: (receipts: AdoptedExtractionCandidate[]) => ReactNode;
}) {
  const [preparedPreview, setPreview] = useState<{
    data: PersonalModelPreview; selection: PersonalModelSelection;
  } | null>(null);
  // Editable selections must not retain a send button for a superseded preview.
  const preview = !requireCurrentSelection || preparedPreview?.selection === selection ? preparedPreview : null;
  const [task, setTask] = useState<string | null>(null);
  const [result, setResult] = useState<{ value: T; selection?: PersonalModelSelection } | null>(null);
  const [status, setStatus] = useState("");
  const [savedPlan, setSavedPlan] = useState<{ id: string; week?: string }>();
  const [receipts, setReceipts] = useState<AdoptedExtractionCandidate[]>([]);
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState("");
  const [error, setError] = useState("");
  const [pending, setPending] = useState<{ key: string; fingerprint: string } | null>(null);
  const active = useRef<AbortController | null>(null);

  function clear() {
    setTask(null);
    setResult(null);
    setPreview(null);
    setPending(null);
    setSavedPlan(undefined);
    setReceipts([]);
    setStatus("");
    if (recoveryKey) window.sessionStorage.removeItem(recoveryKey);
  }

  useEffect(() => {
    function reset() {
      active.current?.abort();
      active.current = null;
      setTask(null);
      setResult(null);
      setPreview(null);
      setPending(null);
      setSavedPlan(undefined);
      setReceipts([]);
      setStatus("");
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

  useEffect(() => {
    if (!recoveryKey) return;
    const id = window.sessionStorage.getItem(recoveryKey);
    if (!id) return;
    const controller = new AbortController();
    const { signal } = controller;
    active.current = controller;
    queueMicrotask(() => {
      if (!signal.aborted) {
        setTask(id);
        setBusy(true);
      }
    });
    void recoverPersonalModel<T>(id, signal).then(async (state) => {
      if (signal.aborted) return;
      setStatus(state.status);
      if (running(state.status)) {
        await streamPersonalModel(id, signal, setStatus);
        state = await recoverPersonalModel<T>(id, signal);
      }
      if (signal.aborted) return;
      setStatus(state.status);
      setReceipts(state.adopted_candidates ?? []);
      if (state.plan_id) setSavedPlan({ id: state.plan_id, week: state.plan_week });
      if (state.result !== undefined) setResult({ value: state.result, selection: state.selection });
    }).catch((cause: unknown) => {
      if (signal.aborted) return;
      if (cause instanceof ApiError && cause.status === 404) {
        window.sessionStorage.removeItem(recoveryKey);
        setTask(null);
      } else setError(cause instanceof Error ? cause.message : "恢复模型任务失败。");
    }).finally(() => {
      if (active.current === controller) {
        active.current = null;
        setBusy(false);
      }
    });
    return () => controller.abort();
  }, [recoveryKey]);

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
      if (!signal.aborted) setPreview({ data, selection });
    });
  }

  function send() {
    if (!preview) return;
    const fingerprint = preview.data.fingerprint;
    const key = pending?.fingerprint === fingerprint ? pending.key : crypto.randomUUID();
    setPending({ key, fingerprint });
    void request(async (signal) => {
      if (recoveryKey) window.sessionStorage.setItem(recoveryKey, key);
      const grant = await authorizePersonalModel(preview.selection, preview.data.fingerprint, key, signal);
      if (signal.aborted) return;
      setTask(grant.id);
      setPreview(null);
      await run(grant.id, signal, preview.selection);
    });
  }

  async function run(id: string, signal: AbortSignal, confirmed?: PersonalModelSelection) {
    setStatus("running");
    const progress = new AbortController();
    if (recoveryKey) {
      void streamPersonalModel(id, AbortSignal.any([signal, progress.signal]), (next) => {
        if (!signal.aborted && !progress.signal.aborted) setStatus(next);
      }).catch(() => undefined);
    }
    try {
      const output = await runPersonalModel<T>(id, signal);
      if (!signal.aborted) {
        setStatus("completed");
        if (recoveryKey && !confirmed) {
          const resumed = await recoverPersonalModel<T>(id, signal);
          if (!signal.aborted) setResult({ value: output.result, selection: resumed.selection });
        } else setResult({ value: output.result, selection: confirmed });
      }
    } catch (cause) {
      if (!recoveryKey || signal.aborted) throw cause;
      const attempt = await recoverPersonalModel<T>(id, signal).catch(() => null);
      if (attempt?.result !== undefined && !signal.aborted) {
        setStatus(attempt.status);
        setReceipts(attempt.adopted_candidates ?? []);
        setResult({ value: attempt.result, selection: attempt.selection });
        return;
      }
      if (!signal.aborted) setStatus(attempt?.status ?? "");
      throw cause;
    } finally {
      progress.abort();
    }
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
      <h3>{preview.data.purpose} · 发送预览</h3>
      <p>{preview.data.target.provider} · {preview.data.target.model}</p>
      <p className={styles.content}>{preview.data.target.endpoint}</p>
      <p>授权五分钟内可用一次。输入上限 {preview.data.target.max_input_bytes} 字节，输出上限{" "}
        {preview.data.max_response_bytes ? `${preview.data.max_response_bytes} 字节`
          : `${preview.data.target.max_output_tokens} token`}。接收方可能保留收到的内容。</p>
      <pre className={styles.content}>{JSON.stringify(preview.data.inputs, null, 2)}</pre>
      <div className={styles.actions}>
        <button type="button" disabled={busy} onClick={send}>确认并发送一次</button>
        <button type="button" className="secondary" disabled={busy}
          onClick={clear}>取消预览</button>
      </div>
    </> : task ? <>
      {busy && <p role="status">{status === "admitted" ? "模型正在处理已授权的资料…" : "正在读取任务状态…"}</p>}
      {result && render(task, result.value, clear, result.selection, receipts)}
      {!result && !!receipts.length && renderReceipts?.(receipts)}
      {!busy && status === "ready" && <button type="button" onClick={() => void request((signal) => run(task, signal))}>
        继续已确认的发送
      </button>}
      {savedPlan && <p role="status">方案已保存为草稿。{" "}
        <Link href={`/planning${savedPlan.week ? `?week=${savedPlan.week}` : ""}#plan-${savedPlan.id}`}>查看计划</Link>
      </p>}
      {!busy && !result && ["failed", "revoked", "expired"].includes(status) &&
        <p role="status">本次任务已结束，可以重新预览。</p>}
      {!busy && status === "unknown" && <p role="status">
        服务中断，无法确认模型是否完成。提供者可能已收到请求或计费，系统不会自动重发。
      </p>}
      <div className={styles.actions}>
        {!savedPlan && <button type="button" className="secondary" onClick={() => void revoke()}>撤回本次模型授权</button>}
        {!busy && recoveryKey && !result && status !== "ready" && <button type="button" className="secondary"
          onClick={clear}>返回资料选择</button>}
      </div>
    </> : <button type="button" className="secondary" disabled={!selection || busy}
      onClick={showPreview}>{label}</button>}
  </div>;
}
