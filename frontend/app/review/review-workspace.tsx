"use client";

import { SiteHeader } from "@/components/site-chrome";
import { DesktopOnly } from "@/components/desktop-only";
import Link from "next/link";
import {
  commitMigration, createReview, deleteArtifact, editArtifact, exportArtifactText,
  generateArtifact, listArtifacts, listMigrations, listReviews, previewMigration,
  reviseReview, type MigrationBatch, type PeriodicReview, type PersonalArtifact,
} from "@/lib/api";
import { useEffect, useState, type FormEvent } from "react";
import styles from "../records/records.module.css";

function today() {
  const now = new Date();
  return [now.getFullYear(), now.getMonth() + 1, now.getDate()]
    .map((part) => String(part).padStart(2, "0")).join("-");
}

function mondayOf(day: string) {
  const date = new Date(`${day}T12:00:00Z`);
  const weekday = date.getUTCDay();
  date.setUTCDate(date.getUTCDate() - ((weekday + 6) % 7));
  return date.toISOString().slice(0, 10);
}

function errorMessage(error: unknown) {
  return error instanceof Error ? error.message : "操作失败，请重试。";
}

export function ReviewWorkspace() {
  return <main className="site-page">
    <SiteHeader active="review" />
    <div className={styles.workspace}>
      <header className={styles.title}><h1>复盘与产物</h1></header>
      <DesktopOnly fallback={<>
        <p>复盘、产物和迁移使用私有本机数据，请在 LifeLens Windows 客户端操作。</p>
        <Link href="/workspace">返回 Web 工作台</Link>
      </>}>
        <ReviewBody />
      </DesktopOnly>
    </div>
  </main>;
}

function ReviewBody() {
  const [reviews, setReviews] = useState<PeriodicReview[]>([]);
  const [artifacts, setArtifacts] = useState<PersonalArtifact[]>([]);
  const [migrations, setMigrations] = useState<MigrationBatch[]>([]);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [refresh, setRefresh] = useState(0);

  useEffect(() => {
    const controller = new AbortController();
    void Promise.all([
      listReviews(), listArtifacts(), listMigrations(),
    ]).then(([reviewList, artifactList, migrationList]) => {
      if (controller.signal.aborted) return;
      setReviews(reviewList);
      setArtifacts(artifactList);
      setMigrations(migrationList);
      setError("");
    }, (failure) => {
      if (!controller.signal.aborted) setError(errorMessage(failure));
    });
    return () => controller.abort();
  }, [refresh]);

  async function run(action: () => Promise<unknown>, message: string) {
    setError("");
    setNotice("");
    try {
      await action();
      setNotice(message);
      setRefresh((value) => value + 1);
    } catch (failure) {
      setError(errorMessage(failure));
    }
  }

  async function submitReview(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = event.currentTarget;
    const values = new FormData(form);
    const type = String(values.get("period"));
    const start = String(values.get("start"));
    const aligned = type === "week" ? mondayOf(start)
      : type === "month" ? `${start.slice(0, 7)}-01`
        : `${start.slice(0, 4)}-01-01`;
    await run(() => createReview({
      request_key: crypto.randomUUID(),
      period_type: type as "week" | "month" | "year",
      period_start: aligned,
      findings: String(values.get("findings")),
      next_adjustment: String(values.get("adjustment") ?? ""),
      status: "confirmed",
    }), "周期复盘已生成，数字来自权威记录。");
    form.reset();
  }

  async function submitMigration(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const values = new FormData(event.currentTarget);
    const file = values.get("file");
    if (!(file instanceof File)) return;
    const payload = JSON.parse(await file.text()) as Record<string, unknown>;
    await run(() => previewMigration({
      request_key: crypto.randomUUID(),
      schema_version: String(payload.schema_version ?? ""),
      payload,
    }), "迁移预览已生成；提交前请核对支持范围。");
  }

  async function download(artifact: PersonalArtifact, format: "md" | "json") {
    await run(async () => {
      const content = await exportArtifactText(artifact.id, format);
      const blob = new Blob([content], { type: format === "json" ? "application/json" : "text/markdown" });
      const url = URL.createObjectURL(blob);
      const link = document.createElement("a");
      link.href = url;
      link.download = `${artifact.title}.${format === "json" ? "json" : "md"}`;
      link.click();
      URL.revokeObjectURL(url);
    }, "导出已开始，请检查浏览器下载。");
  }

  return <>
    {error && <p role="alert" className={styles.error}>{error}</p>}
    {notice && <p role="status">{notice}</p>}
    <div className={styles.columns}>
      <section className={styles.panel} aria-label="周期复盘">
        <h2>周期复盘</h2>
        <form className={styles.form} onSubmit={(event) => { void submitReview(event); }}>
          <label>周期<select name="period" defaultValue="week">
            <option value="week">周</option><option value="month">月</option><option value="year">年</option>
          </select></label>
          <label>起始日期<input name="start" type="date" required defaultValue={today()} /></label>
          <label>观察与依据<textarea name="findings" rows={3} required maxLength={6000} /></label>
          <label>下周调整<textarea name="adjustment" rows={2} maxLength={2000} /></label>
          <button type="submit">生成复盘</button>
        </form>
        <ul className={styles.list}>{reviews.map((review) => <li key={review.id}>
          {review.period_type} · {review.period_start} 至 {review.period_end} · 版本 {review.revision}
          <p>计划 {review.summary.plan_count ?? 0} 份 · 行动 {review.summary.action_count ?? 0} 项
            {" · "}已知投入 {review.summary.known_actual_minutes ?? 0} 分钟</p>
          {review.summary.insufficient_data === true && <p>本周期暂无可汇总的记录，资料不足。</p>}
          <p className={styles.content}>{review.findings}</p>
          <form className={styles.form} onSubmit={(event) => {
            event.preventDefault();
            const values = new FormData(event.currentTarget);
            void run(() => reviseReview(review.id, {
              request_key: crypto.randomUUID(),
              findings: String(values.get("findings")),
              next_adjustment: String(values.get("adjustment") ?? ""),
            }), "复盘新版本已保存。");
          }}>
            <label>补充观察<textarea name="findings" rows={2} required maxLength={6000} /></label>
            <label>调整<textarea name="adjustment" rows={2} maxLength={2000} /></label>
            <button type="submit" className="secondary">保存新版本</button>
          </form>
        </li>)}</ul>
      </section>

      <section className={styles.panel} aria-label="产物中心">
        <h2>产物中心</h2>
        <div className={styles.actions}>
          {([
            ["review_report", "复盘报告"], ["personal_manual", "个人说明书"],
            ["life_plan", "规划报告"], ["decision_memo", "决策备忘录"],
            ["context_pack", "选择性上下文包"],
          ] as const).map(([type, label]) => <button key={type} type="button"
            className="secondary" onClick={() => {
              void run(() => generateArtifact({
                request_key: crypto.randomUUID(), artifact_type: type, title: label,
                review_id: reviews[0]?.id ?? null,
              }), `${label}草稿已生成，可编辑后再导出。`);
            }}>生成{label}</button>)}
        </div>
        <ul className={styles.list}>{artifacts.map((artifact) => <ArtifactCard key={`${artifact.id}-${artifact.version}`}
          artifact={artifact} onRun={run} onDownload={download} />)}</ul>
      </section>

      <section className={styles.panel} aria-label="选择性迁移">
        <h2>选择性迁移（合成样例）</h2>
        <p>仅接受 CareerLens 用户主动导出的 JSON。原库保持只读；凭证、活动租约、启用中的调度和职业报告不迁移。</p>
        <form className={styles.form} onSubmit={(event) => { void submitMigration(event); }}>
          <label>导出文件<input name="file" type="file" accept="application/json,.json" required /></label>
          <button type="submit">生成迁移预览</button>
        </form>
        <ul className={styles.list}>{migrations.map((batch) => <li key={batch.id}>
          {batch.status} · schema {batch.source_schema_version}
          <pre className={styles.content}>{JSON.stringify(batch.summary, null, 2)}</pre>
          {batch.status !== "committed" && <button type="button" className="secondary"
            onClick={() => { void run(() => commitMigration(batch.id), "迁移已按映射提交，可重复提交不会新增副本。"); }}>
            确认提交
          </button>}
        </li>)}</ul>
      </section>
    </div>
  </>;
}

function ArtifactCard({ artifact, onRun, onDownload }: {
  artifact: PersonalArtifact;
  onRun: (action: () => Promise<unknown>, message: string) => Promise<void>;
  onDownload: (artifact: PersonalArtifact, format: "md" | "json") => Promise<void>;
}) {
  const [draft, setDraft] = useState(artifact.content.markdown ?? "");
  return <li>
    <strong>{artifact.title}</strong> · {artifact.artifact_type} · 版本 {artifact.version}
    <textarea value={draft} rows={5} maxLength={20000}
      onChange={(event) => setDraft(event.target.value)} aria-label={`${artifact.title}正文`} />
    <div className={styles.actions}>
      <button type="button" className="secondary" onClick={() => {
        void onRun(() => editArtifact(artifact.id, {
          content: { markdown: draft }, title: artifact.title,
        }), "编辑已保存为新版本，原始事实未改变。");
      }}>保存编辑</button>
      <button type="button" className="secondary" onClick={() => { void onDownload(artifact, "md"); }}>下载 Markdown</button>
      <button type="button" className="secondary" onClick={() => { void onDownload(artifact, "json"); }}>下载 JSON</button>
      <button type="button" className="secondary" onClick={() => {
        void onRun(() => deleteArtifact(artifact.id), "产物及其历史版本已删除。");
      }}>删除</button>
    </div>
  </li>;
}
