"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import { SiteHeader } from "@/components/site-chrome";
import { usePersonalSessionRevision } from "@/lib/use-personal-session";
import { changeAnalysis, describe, listAnalysis, type AnalysisRun } from "@/lib/chat-archive";
import styles from "../../records/records.module.css";

const statuses: Record<string, string> = {
  queued: "等待运行", running: "分析中", paused: "已暂停", partial_failed: "部分失败",
  failed: "失败", cancelled: "已取消", waiting_review: "等待审核", completed: "已完成",
};
const actionLabels = { pause: "暂停", resume: "恢复排队", cancel: "取消", retry: "重试失败片段" } as const;

export default function AnalysisPage() {
  const session = usePersonalSessionRevision();
  return <main className="site-page">
    <SiteHeader active="profile" />
    <div className={styles.workspace}><h1>聊天分析任务</h1><Tasks key={session} /></div>
  </main>;
}

function Tasks() {
  const [items, setItems] = useState<AnalysisRun[]>([]);
  const [offset, setOffset] = useState(0);
  const [busy, setBusy] = useState("");
  const [error, setError] = useState("");
  useEffect(() => {
    const controller = new AbortController();
    function load() {
      void listAnalysis(offset, controller.signal).then((result) => {
        if (!controller.signal.aborted) setItems(result);
      }, (failure) => {
        if (!controller.signal.aborted) setError(describe(failure));
      });
    }
    load();
    const timer = window.setInterval(load, 4000);
    return () => { controller.abort(); window.clearInterval(timer); };
  }, [offset]);

  return <>
    <div className={styles.actions}><Link href="/conversations">选择聊天资料</Link>
      <Link href="/insights">审核认知候选</Link></div>
    {error && <p role="alert" className={styles.error}>{error}</p>}
    {!items.length && <p>此页暂无任务。</p>}
    <ul className={styles.list}>{items.map((run) => {
      const active = ["queued", "running"].includes(run.status);
      const resumable = ["paused", "partial_failed", "failed"].includes(run.status);
      const actions = [
        ...(active ? ["pause", "cancel"] as const : []),
        ...(resumable ? ["resume", "retry", "cancel"] as const : []),
      ];
      return <li key={run.id} className={styles.panel}>
        <h2>{statuses[run.status] ?? run.status}</h2>
        <p>{run.target.model} · {new Date(run.created_at).toLocaleString("zh-CN")}</p>
        <p>完成 {run.progress.completed ?? 0}/{run.shards} 个片段 · 失败 {run.progress.failed ?? 0} 个
          · 调用结果未知 {run.progress.unknown ?? 0} 个</p>
        <p>实际输入 {run.prompt_tokens} · 实际输出 {run.completion_tokens} ·
          预算占用 {run.charged}/{run.budget} 个令牌 · 未报告用量 {run.unknown_usage} 次 · 费用未知</p>
        {run.error && <p>{run.error}</p>}
        <div className={styles.actions}>
          {actions.map((action) => <button type="button" className="secondary" key={action}
            disabled={!!busy} onClick={() => {
              if (action === "cancel" && !window.confirm("取消后会结束这次授权，已审核认知保留。")) return;
              setBusy(run.id); setError("");
              void changeAnalysis(run.id, action).then((changed) =>
                setItems((previous) => previous.map((item) => item.id === changed.id ? changed : item)),
              (failure) => setError(describe(failure))).finally(() => setBusy(""));
            }}>{actionLabels[action]}</button>)}
          <Link href={`/conversations?session=${run.session_id}`}>打开会话</Link>
          {run.status === "waiting_review" && <Link href="/insights">查看候选</Link>}
        </div>
      </li>;
    })}</ul>
    <div className={styles.actions}>
      <button type="button" className="secondary" disabled={!offset} onClick={() => setOffset(offset - 20)}>上一页</button>
      <button type="button" className="secondary" disabled={items.length < 20} onClick={() => setOffset(offset + 20)}>下一页</button>
    </div>
  </>;
}
