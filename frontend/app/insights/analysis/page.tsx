"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import { SiteHeader } from "@/components/site-chrome";
import { usePersonalSessionRevision } from "@/lib/use-personal-session";
import {
  changeAnalysis, changeAnalysisJob, describe, listAnalysis, listAnalysisJobs,
  type AnalysisJob, type AnalysisRun,
} from "@/lib/chat-archive";
import styles from "../../records/records.module.css";

const statuses: Record<string, string> = {
  queued: "等待运行", running: "分析中", paused: "已暂停", partial_failed: "部分失败",
  failed: "失败", cancelled: "已取消", waiting_review: "等待确认", completed: "已完成",
};
const actionLabels = { pause: "暂停", resume: "恢复排队", cancel: "取消", retry: "重试失败片段" } as const;

export default function AnalysisPage() {
  const session = usePersonalSessionRevision();
  return <main className="site-page">
    <SiteHeader active="profile" />
    <div className={styles.workspace}>
      <header className={styles.title}>
        <div>
          <h1>聊天分析任务</h1>
          <p>查看聊天分析的进度、模型诊断与结果；任务只读取你已勾选并确认的消息。</p>
        </div>
      </header>
      <Tasks key={session} />
    </div>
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
    <ParentJobs onError={setError} />
    <section className={styles.panel} aria-label="历史单会话任务">
      <h2>历史单会话任务</h2>
      {!items.length && <p className={styles.emptyNote}>此页暂无任务，可在上方预览并授权一条个人记录。</p>}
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
      {items.length > 0 && <div className={styles.actions}>
        <button type="button" className="secondary" disabled={!offset} onClick={() => setOffset(offset - 20)}>上一页</button>
        <button type="button" className="secondary" disabled={items.length < 20} onClick={() => setOffset(offset + 20)}>下一页</button>
      </div>}
    </section>
  </>;
}

function ParentJobs({ onError }: { onError: (message: string) => void }) {
  const [jobs, setJobs] = useState<AnalysisJob[]>([]);
  const [busy, setBusy] = useState("");
  useEffect(() => {
    const controller = new AbortController();
    function load() {
      void listAnalysisJobs(0, controller.signal).then((result) => {
        if (!controller.signal.aborted) setJobs(result);
      }, (failure) => {
        if (!controller.signal.aborted) onError(describe(failure));
      });
    }
    load();
    const timer = window.setInterval(load, 4000);
    return () => { controller.abort(); window.clearInterval(timer); };
  }, [onError]);

  return <section className={styles.panel} aria-label="父分析任务">
    <h2>多会话授权任务</h2>
    {!jobs.length && <p>暂无多会话任务。可在会话页跨页选择后统一授权。</p>}
    <ul className={styles.list}>{jobs.map((job) => {
      const actions = (job.allowed_actions ?? []).filter((action) => action !== "retry");
      return <li key={job.id}>
        <h3>{statuses[job.execution_status || job.status] ?? job.status}</h3>
        <p>会话 {job.sessions} 个 · 已处理 {job.processed_messages ?? 0} 条 ·
          执行 {job.execution_status ?? job.status} · 审核 {job.review_status ?? "none"} ·
          预算 {job.budget_status ?? "available"}</p>
        <p>预算 {job.charged}/{job.budget} 已结算，{job.reserved} 在途，未知 {job.usage_unknown}，
          剩余 {job.remaining ?? 0} 个令牌</p>
        <div className={styles.actions}>{actions.map((action) => <button type="button"
          className="secondary" key={action} disabled={!!busy} onClick={() => {
            setBusy(job.id); onError("");
            void changeAnalysisJob(job.id, action as "pause" | "resume" | "cancel")
              .then((changed) => setJobs((previous) => previous.map((item) =>
                item.id === changed.id ? changed : item)), (failure) => onError(describe(failure)))
              .finally(() => setBusy(""));
          }}>{actionLabels[action as keyof typeof actionLabels] ?? action}</button>)}</div>
      </li>;
    })}</ul>
  </section>;
}
