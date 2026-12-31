"use client";

import Link from "next/link";
import { FileText, RotateCcw } from "lucide-react";
import { SiteHeader } from "@/components/site-chrome";
import { EmptyState } from "@/components/ui/empty-state";
import { PersonalModelTask, usePersonalModelCapability } from "@/components/personal-model-task";
import { claimVersions, PersonalSourcePicker, sourceIds, type SourceChoice } from "@/components/personal-source-picker";
import { usePersonalSessionRevision } from "@/lib/use-personal-session";
import {
  adoptModelReview, commitMigration, createReview, deleteArtifact, editArtifact, exportArtifactText,
  generateArtifact, listArtifacts, listGoals, listMigrations, listReviews,
  previewContextPack, previewMigration, readLedger, readPersonalCalendar, readReviewFreshness,
  reviseReview, savePlanDraft, type ContextSelection, type MigrationBatch, type ModelReview,
  type GoalMilestone, type PeriodicReview, type PersonalArtifact, type PersonalGoal,
} from "@/lib/api";
import {
  recordReviewFeedback, reviewChanges, reviseReviewFeedback, withdrawReviewFeedback,
} from "@/lib/intelligence";
import { useEffect, useState, type FormEvent } from "react";
import { usePersonalCalendar } from "@/lib/personal-calendar";
import styles from "../records/records.module.css";
import disclosure from "./context-pack.module.css";
import { ReviewSchedules } from "./review-schedules";

function errorMessage(error: unknown) {
  return error instanceof Error ? error.message : "操作失败，请重试。";
}

function reviewAdvice(review: PeriodicReview) {
  const value = review.input_snapshot.model_advice;
  if (!value || typeof value !== "object") return [];
  const suggestion = value as { observations?: unknown[]; next_steps?: unknown[] };
  return [...(suggestion.observations ?? []), ...(suggestion.next_steps ?? [])]
    .filter((item): item is string => typeof item === "string");
}

function ReviewEvidence({ review }: { review: PeriodicReview }) {
  const records = review.input_snapshot.record_evidence as
    { id: string; revision: number; date: string; date_basis: string }[] | undefined;
  const outcomes = review.input_snapshot.outcome_evidence as
    { id: string; kind: string; week: string; plan_id?: string; revision: number; date: string }[] | undefined;
  if (!records || !outcomes) return null;
  return <details>
    <summary>记录与结果依据 · {Number(review.summary.record_count ?? 0)} 条记录 · {Number(review.summary.reported_outcome_count ?? 0)} 条结果备注</summary>
    <p>记录依据使用当前保存的版本回看此周期。每类展示最近至多 12 条；计数包括其余匹配资料。</p>
    {!records.length && !outcomes.length && <p>本周期没有可回看的记录或结果备注。</p>}
    <ul>{outcomes.map((item) => <li key={item.id}>
      <Link href={item.kind === "week" ? `/week?week=${item.week}#week-log-${item.revision}`
        : `/planning?week=${item.week}&plan=${item.plan_id}#plan-${item.plan_id}`}>
        {item.date} · 行动结果备注
      </Link>
    </li>)}
    {records.map((item) => <li key={item.id}>
      <Link href={`/records?record=${item.id}&revision=${item.revision}`}>
        {item.date} · {item.date_basis === "event" ? "发生日" : "录入日"} · 原记录
      </Link>
    </li>)}</ul>
  </details>;
}

function ReviewGoalSnapshot({ review }: { review: PeriodicReview }) {
  const goals = review.input_snapshot.goals as
    Array<{ id: string; title: string; status: string; revision: number; milestones?: GoalMilestone[] }> | undefined;
  const historical = Boolean(review.input_snapshot.goal_state_known_before);
  const unknown = Number(review.summary.goal_state_unknown_count ?? 0);
  if (!goals?.length && !unknown) return null;
  const labels: Record<string, string> = {
    draft: "草稿", active: "进行中", paused: "已暂停", completed: "已完成", archived: "已归档",
  };
  return <details>
    <summary>{historical ? "周期目标快照" : "旧版复盘保存的目标"}</summary>
    {!historical && <p>这份复盘采用生成时的目标状态。</p>}
    {unknown > 0 && <p>{unknown} 个目标缺少当时的版本记录，历史状态待确认。</p>}
    <ul>{goals?.map((goal) => <li key={goal.id}>
      {goal.title} · {labels[goal.status] ?? goal.status} · 版本 {goal.revision}
      {!!goal.milestones?.length && <ul>{goal.milestones.map((item) => <li key={item.id}>
        {item.stage} · {item.title} · {item.actual_outcome ? `成果 ${item.actual_outcome}` : "成果待记录"}
      </li>)}</ul>}
    </li>)}</ul>
  </details>;
}

function ReviewChatInsights({ review }: { review: PeriodicReview }) {
  const items = review.input_snapshot.chat_insights as
    Array<{ id: string; kind: string; statement: string; limitation: string; claim_id: string }> | undefined;
  if (!items?.length) return null;
  const labels: Record<string, string> = {
    experience: "经历", preference: "偏好", interest: "兴趣", goal: "目标",
    learning: "学习", constraint: "约束", observation: "观察",
  };
  return <details>
    <summary>本周期相关的已确认认知（{items.length}）</summary>
    <ul>{items.map((item) => <li key={item.id}>
      [{labels[item.kind] ?? item.kind}] {item.statement}
      <span className={styles.muted}> · {item.limitation}</span>
      <Link href={`/profile?claim=${encodeURIComponent(item.claim_id)}`}> · 查看档案陈述</Link>
    </li>)}</ul>
  </details>;
}

function ReviewFeedbackForm({ reviewId, targets }: {
  reviewId: string; targets: string[];
}) {
  const [message, setMessage] = useState("");
  const [summary, setSummary] = useState<string[]>([]);
  const [lastFeedback, setLastFeedback] = useState<{
    feedbackId: string; verdict: "useful" | "not_applicable"; reason: string;
  } | null>(null);

  async function refreshSummary(prefix: string) {
    const changes = await reviewChanges(reviewId);
    setSummary([
      prefix,
      `复盘反馈 ${changes.user_feedback.length} 条；真实投入 ${changes.actual_logs.length} 条。`,
    ]);
  }

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const values = new FormData(event.currentTarget);
    setMessage("");
    try {
      const verdict = String(values.get("verdict")) === "not_applicable" ? "not_applicable" : "useful";
      const reason = String(values.get("reason"));
      const result = await recordReviewFeedback({
        request_key: crypto.randomUUID(), review_id: reviewId,
        target_key: String(values.get("target") || "observation-0"),
        verdict, reason,
      });
      setLastFeedback({
        feedbackId: result.feedback.feedback_id, verdict, reason,
      });
      await refreshSummary(
        result.replayed ? "该反馈已保存，未重复生成候选。" : "反馈已保存为待核对候选。",
      );
    } catch (cause) {
      setMessage(errorMessage(cause));
    }
  }

  async function revise() {
    if (!lastFeedback) return;
    const reason = window.prompt("修正反馈原因", lastFeedback.reason)?.trim();
    if (!reason || reason === lastFeedback.reason) return;
    try {
      await reviseReviewFeedback(lastFeedback.feedbackId, {
        request_key: crypto.randomUUID(), verdict: lastFeedback.verdict, reason,
      });
      setLastFeedback({ ...lastFeedback, reason });
      await refreshSummary("反馈已修正为新版本；旧候选已按来源变更失效。");
    } catch (cause) {
      setMessage(errorMessage(cause));
    }
  }

  async function withdraw() {
    if (!lastFeedback || !window.confirm("撤回这条复盘反馈并清理其派生候选？")) return;
    try {
      await withdrawReviewFeedback(lastFeedback.feedbackId);
      setLastFeedback(null);
      await refreshSummary("反馈已撤回，派生候选已清理。");
    } catch (cause) {
      setMessage(errorMessage(cause));
    }
  }

  return <details className={styles.extra}>
    <summary>这条建议对我有用吗？</summary>
    <form className={styles.form} onSubmit={(event) => { void submit(event); }}>
      <label>建议<select name="target">
        {(targets.length ? targets : ["本次复盘观察"]).map((item, index) =>
          <option key={index} value={`observation-${index}`}>{item}</option>)}
      </select></label>
      <label>判断<select name="verdict">
        <option value="useful">有用</option><option value="not_applicable">不适用</option>
      </select></label>
      <label>原因<textarea name="reason" rows={2} required maxLength={2000} /></label>
      <button type="submit" className="secondary">保存反馈</button>
    </form>
    {lastFeedback && <div className={styles.actions}>
      <button type="button" className="secondary" onClick={() => void revise()}>修正最近反馈</button>
      <button type="button" className="secondary" onClick={() => void withdraw()}>撤回最近反馈</button>
    </div>}
    {message && <p role="alert" className={styles.error}>{message}</p>}
    {!!summary.length && <p role="status">{summary.join(" ")}</p>}
  </details>;
}

export function ReviewWorkspace() {
  const sessionRevision = usePersonalSessionRevision();
  return <main className="site-page">
    <SiteHeader active="review" />
    <div className={styles.workspace}>
      <header className={styles.title}><h1>复盘与导出</h1></header>
      <ReviewBody key={sessionRevision} />
    </div>
  </main>;
}

function ReviewBody() {
  const modelAvailable = usePersonalModelCapability();
  const calendar = usePersonalCalendar()?.data;
  const [reviews, setReviews] = useState<PeriodicReview[]>([]);
  const [artifacts, setArtifacts] = useState<PersonalArtifact[]>([]);
  const [migrations, setMigrations] = useState<MigrationBatch[]>([]);
  const [goals, setGoals] = useState<PersonalGoal[]>([]);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [refresh, setRefresh] = useState(0);
  const [reviewDate, setReviewDate] = useState<string | null>(null);
  const reviewDay = reviewDate ?? calendar?.today ?? "";
  const [reportReviewId, setReportReviewId] = useState("");
  const [freshness, setFreshness] = useState<Record<string, boolean>>({});
  const [loaded, setLoaded] = useState(false);

  useEffect(() => {
    const controller = new AbortController();
    void Promise.all([
      listReviews(), listArtifacts(), listMigrations(), listGoals(controller.signal),
    ]).then(([reviewList, artifactList, migrationList, goalList]) => {
      if (controller.signal.aborted) return;
      setReviews(reviewList);
      setArtifacts(artifactList);
      setMigrations(migrationList);
      setGoals(goalList.filter((goal) => goal.status === "active"));
      setError("");
      setLoaded(true);
    }, (failure) => {
      if (!controller.signal.aborted) {
        setError(errorMessage(failure));
        setLoaded(true);
      }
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
    await run(async () => {
      const aligned = type === "week" ? (await readPersonalCalendar(start)).window.week_start
        : type === "month" ? `${start.slice(0, 7)}-01`
          : `${start.slice(0, 4)}-01-01`;
      await createReview({
        request_key: crypto.randomUUID(),
        period_type: type as "week" | "month" | "year",
        period_start: aligned,
        findings: String(values.get("findings")),
        next_adjustment: String(values.get("adjustment") ?? ""),
        status: "confirmed",
      });
      form.reset();
      setReviewDate(null);
    }, "复盘已生成。");
  }

  async function submitMigration(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const values = new FormData(event.currentTarget);
    const file = values.get("file");
    if (!(file instanceof File)) return;
    await run(async () => {
      let payload: Record<string, unknown>;
      try {
        payload = JSON.parse(await file.text()) as Record<string, unknown>;
      } catch {
        throw new Error("迁移文件不是有效的 JSON，请检查后重试。");
      }
      return previewMigration({
        request_key: crypto.randomUUID(),
        schema_version: String(payload.schema_version ?? ""),
        payload,
      });
    }, "迁移预览已生成；提交前请核对支持范围。");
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
    {loaded && !error && reviews.length === 0 && artifacts.length === 0 && (
      <EmptyState
        icon={RotateCcw}
        title="还没有复盘记录"
        description="复盘会汇总这周的认知变化、计划与真实投入。先积累几条记录和一次实际投入，再回来生成复盘。"
        steps={[
          "在个人记录写下这周发生的几件事",
          "在每周计划设定可用时间、安排行动，并记录一次真实投入",
          "回到这里填写观察与调整，生成可导出的复盘",
        ]}
        action={<Link href="/records?new=1" className="inline-flex h-9 items-center rounded-lg bg-primary px-4 text-[13px] font-semibold text-primary-foreground">写一条记录</Link>}
        secondaryAction={<Link href="/week" className="inline-flex h-9 items-center rounded-lg border border-border bg-secondary px-4 text-[13px] font-semibold text-ink-2">打开每周计划</Link>}
      />
    )}
    <div className={styles.columns}>
      <section className={styles.panel} aria-label="复盘记录">
        <h2>复盘记录</h2>
        <form className={styles.form} onSubmit={(event) => { void submitReview(event); }}>
          <label>周期<select name="period" defaultValue="week">
            <option value="week">周</option><option value="month">月</option><option value="year">年</option>
          </select></label>
          <label>周期内日期<input name="start" type="date" required value={reviewDay}
            onChange={(event) => setReviewDate(event.target.value)} /></label>
          <label>观察与依据<textarea name="findings" rows={3} required maxLength={6000} /></label>
          <label>下周调整<textarea name="adjustment" rows={2} maxLength={2000} /></label>
          <button type="submit" disabled={!reviewDay}>生成复盘</button>
        </form>
        {calendar && <ReviewSchedules defaultStart={calendar.window.week_start} onRevoke={(schedule) => {
          setReviews((current) => current.map((row) => {
            const advice = row.input_snapshot.model_advice as { schedule_id?: string } | undefined;
            return advice?.schedule_id === schedule
              ? { ...row, input_snapshot: { ...row.input_snapshot, model_advice: undefined } }
              : row;
          }));
          setRefresh((version) => version + 1);
        }} />}
        <ul className={styles.list}>{reviews.map((review) => <li key={review.id} id={`review-${review.id}`}>
          {({ week: "周", month: "月", year: "年" } as Record<string, string>)[review.period_type] ?? review.period_type} · {review.period_start} 至 {review.period_end} · 版本 {review.revision}
          {review.status === "superseded" && " · 历史版本"}
          <p>每周计划 {review.summary.week_plan_count ?? 0} 份（{review.summary.week_plan_action_count ?? 0} 项行动）
            {" · "}多目标计划 {review.summary.plan_count ?? 0} 份
            {" · "}排定行动合计 {review.summary.scheduled_action_count ?? 0} 项
            {" · "}有日志的行动 {review.summary.recorded_action_count ?? "旧版本未单列"}
            {" · "}实际投入 {review.summary.known_actual_minutes ?? 0} 分钟
            {" · "}时长未知 {review.summary.unknown_actual_entries ?? 0} 条</p>
          {typeof review.summary.count_basis === "string" && (
            <details><summary>统计口径</summary><p>{review.summary.count_basis}</p></details>
          )}
          {review.summary.insufficient_data === true && <p>本周期暂无可汇总的记录，资料不足。</p>}
          <ReviewGoalSnapshot review={review} />
          <ReviewEvidence review={review} />
          <ReviewChatInsights review={review} />
          <p className={styles.content}>{review.findings}</p>
          {!!reviewAdvice(review).length && <details>
            <summary>排程模型生成的建议</summary>
            <ul>{reviewAdvice(review).map((item, index) => <li key={index}>{item}</li>)}</ul>
          </details>}
          {review.status === "confirmed" && <ReviewFeedbackForm
            reviewId={review.id} targets={reviewAdvice(review)} />}
          <button type="button" className="secondary" onClick={() => {
            void readReviewFreshness(review.id)
              .then((value) => setFreshness((current) => ({ ...current, [review.id]: value.stale })))
              .catch((cause) => setError(errorMessage(cause)));
          }}>检查来源变化</button>
          {freshness[review.id] !== undefined && <p role="status">
            {freshness[review.id] ? "来源有更新，可保存新版本重新汇总。" : "当前快照与来源一致。"}
          </p>}
          {review.status !== "superseded" && <form className={styles.form} onSubmit={(event) => {
            event.preventDefault();
            const values = new FormData(event.currentTarget);
            void run(() => reviseReview(review.id, {
              request_key: crypto.randomUUID(),
              findings: String(values.get("findings")),
              next_adjustment: String(values.get("adjustment") ?? ""),
            }), "复盘新版本已保存。");
          }}>
            <label>补充观察<textarea name="findings" rows={2} required maxLength={6000} defaultValue={review.findings} /></label>
            <label>调整<textarea name="adjustment" rows={2} maxLength={2000} defaultValue={review.next_adjustment} /></label>
            <button type="submit" className="secondary">保存新版本</button>
          </form>}
        </li>)}</ul>
      </section>

      <section className={styles.panel} aria-label="导出与报告">
        <h2>导出与报告</h2>
        <p>说明书、规划报告和决策备忘录根据已保存资料生成结构化草稿，可编辑后导出。</p>
        <label className={styles.form}>报告使用的复盘范围
          <select value={reportReviewId} onChange={(event) => setReportReviewId(event.target.value)}>
            <option value="">使用近期统计</option>
            {reviews.map((review) => <option key={review.id} value={review.id}>
              {review.period_start} 至 {review.period_end}
            </option>)}
          </select>
        </label>
        <div className={styles.actions}>
          {([
            ["review_report", "复盘报告"], ["personal_manual", "个人说明书"],
            ["life_plan", "规划报告"], ["decision_memo", "决策备忘录"],
          ] as const).map(([type, label]) => <button key={type} type="button"
            className="secondary" onClick={() => {
              void run(() => generateArtifact({
                request_key: crypto.randomUUID(), artifact_type: type, title: label,
                review_id: type === "review_report" ? reportReviewId || null : null,
              }), `${label}草稿已生成，可编辑后再导出。`);
            }}>生成{label}</button>)}
        </div>
        {modelAvailable && <PersonalModelTask<ModelReview> key={reportReviewId} label="预览 AI 复盘资料"
          recoveryKey="lifelens:review-analysis"
          selection={reviews.some((item) => item.id === reportReviewId && item.status === "confirmed")
            ? { operation: "review_analysis", source_id: reportReviewId } : null}
          render={(task, result, finish) => <>
            <h3>AI 观察与建议</h3>
            <ul>{[...result.observations, ...result.next_steps].map((item, index) => <li key={index}>{item}</li>)}</ul>
            <button type="button" onClick={() => void run(async () => {
              await adoptModelReview(task, result);
              finish();
            }, "含 AI 建议的复盘报告已保存，可编辑后导出。")}>保存为复盘报告草稿</button>
          </>}
        />}
        <ContextPackForm reviews={reviews} onSaved={() => setRefresh((value) => value + 1)} />
        {artifacts.length === 0 && (
          <EmptyState
            compact
            icon={FileText}
            tone="lime"
            title="还没有导出报告"
            description="生成复盘后，可以把结论整理成个人说明书、规划报告或决策备忘录，编辑后再导出。"
          />
        )}
        <ul className={styles.list}>{artifacts.map((artifact) => <ArtifactCard key={`${artifact.id}-${artifact.version}`}
          artifact={artifact} onRun={run} onDownload={download} goals={goals}
          week={calendar?.window.week_start ?? ""} />)}</ul>
      </section>

      <section className={styles.panel} aria-label="导入旧版导出" style={{ gridColumn: "1 / -1" }}>
        <h2>导入旧版导出</h2>
        <p>如果你之前导出过 LifeLens 的 JSON 备份，可以在这里先预览、核对，再恢复支持的内容。凭证、进行中的任务与职业报告不会导入。</p>
        <form className={styles.form} onSubmit={(event) => { void submitMigration(event); }}>
          <label>导出文件（JSON）
            <span className={styles.fileField}>
              <span aria-hidden="true" className={styles.fileButton}>选择 JSON 文件</span>
              <span className={styles.fileHint}>点击选择或拖入文件</span>
              <input name="file" type="file" accept="application/json,.json" required />
            </span>
          </label>
          <button type="submit">生成导入预览</button>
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

function ContextPackForm({ reviews, onSaved }: {
  reviews: PeriodicReview[];
  onSaved: () => void;
}) {
  const [sources, setSources] = useState<SourceChoice[]>([]);
  const [reviewId, setReviewId] = useState("");
  const [opened, setOpened] = useState(false);
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState("");
  const [preview, setPreview] = useState<{
    selection: ContextSelection; markdown: string; preview_hash: string;
  } | null>(null);

  function open() {
    setMessage("");
    setSources([]);
    setReviewId("");
    setOpened(true);
  }

  async function renderPreview(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const selection = {
      claim_ids: sourceIds(sources, "claim"),
      claim_versions: claimVersions(sources),
      goal_ids: sourceIds(sources, "goal"),
      decision_ids: sourceIds(sources, "decision"),
      review_id: reviewId || null,
    };
    setBusy(true);
    setMessage("");
    setPreview(null);
    try {
      setPreview({ selection, ...await previewContextPack(selection) });
    } catch (error) {
      setMessage(errorMessage(error));
    } finally {
      setBusy(false);
    }
  }

  async function save() {
    if (!preview) return;
    setBusy(true);
    setMessage("");
    try {
      await generateArtifact({
        request_key: crypto.randomUUID(), artifact_type: "context_pack", title: "选择性导出",
        context_selection: preview.selection, preview_hash: preview.preview_hash,
      });
      setPreview(null);
      setOpened(false);
      setMessage("选择性导出已保存，可在导出列表中下载。");
      onSaved();
    } catch (error) {
      setPreview(null);
      setMessage(errorMessage(error));
    } finally {
      setBusy(false);
    }
  }

  return <div className={styles.form}>
    {message && <p role="status">{message}</p>}
    {opened ? <>
      <form className={styles.form} onSubmit={(event) => { void renderPreview(event); }}>
        <fieldset className={disclosure.choices} disabled={busy}>
          <legend>选择要放入导出内容</legend>
          <PersonalSourcePicker purpose="export" limits={{ claim: 50, goal: 50, decision: 50 }}
            selected={sources} initialSearch onChange={(items) => { setSources(items); setPreview(null); }} />
          <label>复盘观察
            <select value={reviewId} onChange={(event) => { setReviewId(event.target.value); setPreview(null); }}>
              <option value="">不包含</option>
              {reviews.filter((review) => review.status === "confirmed").map((review) =>
                <option key={review.id} value={review.id}>{review.period_start} 至 {review.period_end}</option>,
              )}
            </select>
          </label>
        </fieldset>
        <div className={styles.actions}>
          <button type="submit" className="secondary" disabled={busy || (!sources.length && !reviewId)}>预览实际正文</button>
          <button type="button" className="secondary" disabled={busy} onClick={() => {
            setPreview(null);
            setOpened(false);
          }}>取消</button>
        </div>
      </form>
      {preview && <>
        <label>核对导出正文<textarea value={preview.markdown} rows={8} readOnly /></label>
        <button type="button" disabled={busy} onClick={() => { void save(); }}>确认并保存</button>
      </>}
    </> : <button type="button" className="secondary" disabled={busy}
      onClick={open}>选择要导出的内容</button>}
  </div>;
}

function SuggestionToDraft({ artifact, goals, week, onRun }: {
  artifact: PersonalArtifact; goals: PersonalGoal[]; week: string;
  onRun: (action: () => Promise<unknown>, message: string) => Promise<void>;
}) {
  const structured = artifact.content.structured as { next_steps?: unknown[] } | undefined;
  const steps = (structured?.next_steps ?? []).filter(
    (item): item is string => typeof item === "string" && item.trim().length > 0,
  );
  const [goalId, setGoalId] = useState("");
  if (!steps.length || !goals.length || !week) return null;
  return <details className={styles.extra}>
    <summary>把复盘建议转为行动草稿</summary>
    <p className={styles.muted}>只生成草稿，不自动激活；保存前会重新读取本周时间与投入。</p>
    <label>关联目标<select value={goalId} onChange={(event) => setGoalId(event.target.value)}>
      <option value="">请选择目标</option>
      {goals.map((goal) => <option key={goal.id} value={goal.id}>{goal.title}</option>)}
    </select></label>
    <ul>{steps.map((step, index) => <li key={index}>{step}</li>)}</ul>
    <button type="button" className="secondary" disabled={!goalId}
      onClick={() => void onRun(async () => {
        if (!goalId) return;
        const ledger = await readLedger(week);
        const goal = goals.find((item) => item.id === goalId)!;
        await savePlanDraft({
          request_key: crypto.randomUUID(), week_start: week, goal_ids: [goalId],
          actions: steps.map((step) => ({
            title: step.slice(0, 200), goal_ids: [goalId], planned_minutes: 30,
            week_start: week, depends_on: [], due_date: null, origin: "manual",
            expected_outcome: "按复盘建议尝试一次并记录结果",
          })),
          revisions: {
            goal_revisions: { [goal.id]: goal.revision },
            ledger_revision: ledger.revision, capacity_revision: ledger.capacity_revision,
          },
        });
      }, "已生成周草稿，请到每周计划页面校验并调整。")}>生成草稿</button>
  </details>;
}

function ArtifactCard({ artifact, onRun, onDownload, goals, week }: {
  artifact: PersonalArtifact;
  onRun: (action: () => Promise<unknown>, message: string) => Promise<void>;
  onDownload: (artifact: PersonalArtifact, format: "md" | "json") => Promise<void>;
  goals: PersonalGoal[]; week: string;
}) {
  const [draft, setDraft] = useState(artifact.content.markdown ?? "");
  const [mode, setMode] = useState<"read" | "edit">("read");
  const saved = artifact.content.markdown ?? "";
  const changed = draft !== saved;
  const structured = artifact.content.structured as {
    facts?: string[]; insights?: { kind: string; text: string; source_ids: string[];
      uncertainty: string }[]; options?: { title: string; feasibility?: string }[];
    paths?: { title: string }[]; unknowns?: string[];
  } | undefined;
  const inputs = (artifact.input_manifest.inputs ?? []) as {
    type: string; id: string; revision?: number; label?: string;
  }[];
  function sourceHref(item: { type: string; id: string; revision?: number }) {
    const version = item.revision ? `&revision=${item.revision}` : "";
    if (item.type === "claim") return `/profile?claim=${encodeURIComponent(item.id)}${version}`;
    if (item.type === "record") return `/records?record=${encodeURIComponent(item.id)}${version}`;
    if (item.type === "goal" || item.type === "ledger") return "/planning";
    if (item.type === "decision") return "/planning";
    return "/workspace";
  }
  return <li>
    <strong>{artifact.title}</strong> · {artifact.artifact_type} · 版本 {artifact.version}
    {" "}{artifact.input_manifest.generated_at
      ? <span className={styles.muted}>生成于 {new Date(String(artifact.input_manifest.generated_at)).toLocaleString("zh-CN")}</span>
      : null}
    {mode === "read" ? <pre className={styles.content}>{saved}</pre> : <textarea value={draft}
      rows={8} maxLength={20000} onChange={(event) => setDraft(event.target.value)}
      aria-label={`${artifact.title}正文`} />}
    {structured?.facts && structured.facts.length > 0 && <p className={styles.muted}>
      已确认事实 {structured.facts.length} 条 · 洞察 {structured.insights?.length ?? 0} 条
    </p>}
    {structured?.insights?.map((item, index) => <p key={index}>
      [{item.kind}] {item.text}（不确定：{item.uncertainty}）
    </p>)}
    {structured?.unknowns && structured.unknowns.length > 0 && <p className={styles.muted}>
      待补充：{structured.unknowns.join("；")}
    </p>}
    {artifact.artifact_type === "review_report" &&
      <SuggestionToDraft artifact={artifact} goals={goals} week={week} onRun={onRun} />}
    <details className={styles.extra}>
      <summary>输入来源与覆盖范围（{inputs.length}）</summary>
      <ul>{inputs.map((item) => <li key={`${item.type}-${item.id}`}>
        <Link href={sourceHref(item)}>{item.label || item.type} {item.id}</Link>
        {item.revision ? ` · 版本 ${item.revision}` : ""}
      </li>)}</ul>
      <p className={styles.muted}>AI 辅助：{artifact.input_manifest.model_assisted ? "是" : "否"}</p>
    </details>
    <div className={styles.actions}>
      <button type="button" className="secondary" onClick={() => setMode(mode === "read" ? "edit" : "read")}>
        {mode === "read" ? "编辑正文" : "返回阅读"}
      </button>
      {mode === "edit" && <button type="button" className="secondary" onClick={() => {
        void onRun(() => editArtifact(artifact.id, {
          content: { markdown: draft }, title: artifact.title,
        }), "编辑已保存为新版本，原始事实未改变。");
      }}>保存编辑为新版本</button>}
      {changed && <span className={styles.muted}>有未保存编辑；下载仍使用已保存版本。</span>}
      <button type="button" className="secondary" onClick={() => { void onDownload(artifact, "md"); }}>下载已保存版 Markdown</button>
      <button type="button" className="secondary" onClick={() => { void onDownload(artifact, "json"); }}>下载已保存版 JSON</button>
      <button type="button" className="secondary" onClick={() => {
        void onRun(() => deleteArtifact(artifact.id), "导出内容及其历史版本已删除。");
      }}>删除全部版本</button>
    </div>
  </li>;
}
