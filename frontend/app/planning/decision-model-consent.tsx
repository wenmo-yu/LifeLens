import { useEffect, useRef, useState } from "react";
import {
  SESSION_CHANGE, authorizeDecisionModel, previewDecisionModel, revokeDecisionModel, runDecisionModel,
  type DecisionCandidate, type DecisionModelPreview,
} from "@/lib/api";
import styles from "../records/records.module.css";

export function DecisionModelConsent({ decisionId, onCandidate }: {
  decisionId: string;
  onCandidate: (id: string, candidate: DecisionCandidate | null) => void;
}) {
  const [preview, setPreview] = useState<DecisionModelPreview | null>(null);
  const [taskId, setTaskId] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [revoking, setRevoking] = useState(false);
  const [message, setMessage] = useState("");
  const [error, setError] = useState("");
  const active = useRef<AbortController | null>(null);

  useEffect(() => {
    function reset() {
      active.current?.abort();
      active.current = null;
      setPreview(null);
      setTaskId(null);
      setBusy(false);
      setMessage("");
      setError("");
      onCandidate(decisionId, null);
    }
    window.addEventListener(SESSION_CHANGE, reset);
    return () => {
      active.current?.abort();
      window.removeEventListener(SESSION_CHANGE, reset);
    };
  }, [decisionId, onCandidate]);

  function reportError(cause: unknown) {
    setError(cause instanceof Error ? cause.message : "模型任务未完成。");
  }

  async function showPreview() {
    if (active.current) return;
    const controller = new AbortController();
    active.current = controller;
    setError("");
    setMessage("");
    setBusy(true);
    try {
      const source = await previewDecisionModel(decisionId, controller.signal);
      if (!controller.signal.aborted) setPreview(source);
    } catch (error) {
      if (!controller.signal.aborted) reportError(error);
    } finally {
      if (active.current === controller) {
        active.current = null;
        setBusy(false);
      }
    }
  }

  async function authorizeOnce() {
    if (!preview || active.current) return;
    const controller = new AbortController();
    active.current = controller;
    setError("");
    setMessage("");
    setBusy(true);
    onCandidate(decisionId, null);
    try {
      const task = await authorizeDecisionModel(
        decisionId, crypto.randomUUID(), preview.fingerprint, controller.signal,
      );
      if (controller.signal.aborted) return;
      setPreview(null);
      setTaskId(task.id);
      setMessage("正在生成候选。");
      const result = await runDecisionModel(task.id, controller.signal);
      if (!controller.signal.aborted) {
        setMessage("候选已返回。你可以手工选择或确认采用。");
        onCandidate(decisionId, result);
      }
    } catch (error) {
      if (!controller.signal.aborted) {
        setPreview(null);
        setMessage("");
        reportError(error);
      }
    } finally {
      if (active.current === controller) {
        active.current = null;
        setBusy(false);
      }
    }
  }

  async function revoke() {
    if (!taskId || revoking) return;
    active.current?.abort();
    active.current = null;
    setRevoking(true);
    setMessage("");
    setError("");
    onCandidate(decisionId, null);
    try {
      await revokeDecisionModel(taskId);
      setTaskId(null);
      setMessage("授权已撤回，已发送的数据可能由模型服务保留。");
    } catch (error) {
      reportError(error);
    } finally {
      setBusy(false);
      setRevoking(false);
    }
  }

  return <section className={styles.extra} aria-label="本次模型授权">
    {message && <p role="status">{message}</p>}
    {error && <p role="alert">{error}</p>}
    {preview ? <>
      <h3>预览发送内容</h3>
      <p>用途为生成此决策的一条候选。授权在 5 分钟内可使用一次。</p>
      <p>可以撤回授权。模型服务可能保留已经收到的文字。</p>
      <p>模型 {preview.target.provider} · {preview.target.model}</p>
      <p className={styles.content}>发送至 {preview.target.endpoint}</p>
      <p>输入上限 {preview.target.max_input_bytes} 字节 · 回答上限 {preview.target.max_output_tokens} token</p>
      <dl className={styles.content}>
        <dt>问题</dt><dd>{preview.question}</dd>
        <dt>选项</dt><dd>{preview.options.join("\n")}</dd>
        {preview.criteria.length > 0 && <><dt>判断标准</dt><dd>{preview.criteria.join("\n")}</dd></>}
        {preview.assumptions && <><dt>已知条件</dt><dd>{preview.assumptions}</dd></>}
      </dl>
      <div className={styles.actions}>
        <button type="button" disabled={busy} onClick={() => { void authorizeOnce(); }}>
          授权发送并生成一次
        </button>
        <button type="button" className="secondary" disabled={busy} onClick={() => setPreview(null)}>
          取消预览
        </button>
      </div>
    </> : taskId ? <button type="button" className="secondary" disabled={revoking}
      onClick={() => { void revoke(); }}>撤回本次授权</button>
      : <button type="button" className="secondary" disabled={busy}
        onClick={() => { void showPreview(); }}>预览模型发送内容</button>}
  </section>;
}
