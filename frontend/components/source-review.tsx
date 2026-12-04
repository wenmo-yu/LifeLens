"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import { ApiError, confirmPendingSource, listPendingSources, type PendingSource } from "@/lib/api";
import { usePersonalSessionRevision } from "@/lib/use-personal-session";

export function usePendingSources(refresh = 0) {
  const session = usePersonalSessionRevision();
  const [state, setState] = useState<{ session: number; items: PendingSource[]; error: string }>();
  useEffect(() => {
    let request: AbortController | undefined;
    function load() {
      request?.abort();
      const controller = new AbortController();
      request = controller;
      void listPendingSources(controller.signal).then((items) => {
        if (!controller.signal.aborted) setState({ session, items, error: "" });
      }, (cause) => {
        if (!controller.signal.aborted && !(cause instanceof ApiError && [401, 404].includes(cause.status))) {
          setState({ session, items: [], error: cause instanceof Error ? cause.message : "无法读取来源状态。" });
        }
      });
    }
    load();
    window.addEventListener("focus", load);
    return () => { request?.abort(); window.removeEventListener("focus", load); };
  }, [refresh, session]);
  return {
    find: (kind: PendingSource["kind"], id: string) =>
      state?.session === session ? state.items.find((item) => item.kind === kind && item.id === id) : undefined,
    clear: (token: string) =>
      setState((current) => current && ({ ...current, items: current.items.filter((item) => item.token !== token) })),
    error: state?.session === session ? state.error : "",
  };
}

export function SourceReview({ source, revision, disabled = false, onConfirmed }: {
  source?: PendingSource; revision: number; disabled?: boolean; onConfirmed: (token: string) => void;
}) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  async function confirm() {
    if (!source) return;
    setBusy(true);
    setError("");
    try {
      await confirmPendingSource(source, revision);
      onConfirmed(source.token);
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "确认失败，请重新载入资料。");
    } finally {
      setBusy(false);
    }
  }
  if (!source) return null;
  return <div>
    <p><strong>来源待复核</strong>。原访谈答案已修改。核对并保存当前条目后，可以重新确认。</p>
    {source.interview_ids.map((id) => <p key={id}>
      <Link href={`/interview#interview-${id}`}>查看来源访谈</Link>
    </p>)}
    <button type="button" className="secondary" disabled={disabled || busy}
      onClick={() => { void confirm(); }}>已核对，保留当前内容</button>
    {error && <p role="alert">{error}</p>}
  </div>;
}
