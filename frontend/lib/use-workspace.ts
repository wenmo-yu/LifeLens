"use client";

import { ChangeEvent, FormEvent, useEffect, useMemo, useRef, useState } from "react";
import type { ImportResult } from "@/components/import-result-card";
import { BrowserCaptureDraft, parseBrowserCaptureDraft } from "@/lib/browser-capture";
import {
  ApiError,
  BackgroundRun,
  CareerReport,
  ChatResult,
  createRun,
  createUploadRun,
  getCareerReport,
  getJobAnalysis,
  getWikiPage,
  KnowledgeMode,
  listWikiEvidence,
  WikiPage,
  importEvidence,
  importBilibiliExport,
  importBrowserCapture,
  importWeiboExport,
  JobAnalysis,
  type JobSelfAssessment,
  Profile,
  ProfileProposal,
  EvidenceItem,
  EvaluationRun,
  ObservabilitySummary,
  AuditEvent,
  decideProfileUpdate,
  deleteAccount,
  deleteEvidence,
  deleteSavedJob,
  downloadCareerReport,
  exportUserData,
  getAuditLog,
  getProfile,
  getProfileOverview,
  getCourses,
  recommendRoles,
  saveJob,
  saveReportRevision,
  listSavedJobs,
  listJobAnalyses,
  updateSavedJob,
  type JobHistoryEntry,
  listPendingProfileUpdates,
  compareSavedJobs,
  getLearningPlan,
  updateLearningProgress,
  type LearningProgressEntry,
  type ProgressChanges,
  type Course,
  type LearningPlanStep,
  type RoleSuggestion,
  type SavedJob,
  type SavedJobComparison,
  listEvidence,
  getEvaluationRuns,
  getObservabilitySummary,
  proposeProfileUpdate,
  runBenchmarkRegression,
  rebuildProfile,
  sendChat,
  workspaceRequestSignal,
} from "@/lib/api";



type Notice = { kind: "ok" | "error"; text: string } | null;

/**
 * All workbench state and side effects.
 *
 * Keeping them here lets the page stay a pure rendering layer: every handler
 * below is the single owner of one API call, and the page never mutates state
 * inline beyond controlled inputs.
 */
export function useWorkspace(
  userId: string, canOperate: boolean, onDeleted: (message: string) => void,
) {
  const [evidenceText, setEvidenceText] = useState("");
  const [profile, setProfile] = useState<Profile | null>(null);
  const [overview, setOverview] = useState<Awaited<ReturnType<typeof getProfileOverview>> | null>(null);
  const [evidenceList, setEvidenceList] = useState<EvidenceItem[]>([]);
  const [jobTitle, setJobTitle] = useState("");
  const [jdText, setJdText] = useState("");
  const [weeklyHours, setWeeklyHours] = useState(8);
  const [education, setEducation] = useState<JobSelfAssessment["education"]>("");
  const [confirmedGaps, setConfirmedGaps] = useState("");
  const [analysis, setAnalysis] = useState<JobAnalysis | null>(null);
  const [roleSuggestions, setRoleSuggestions] = useState<RoleSuggestion[]>([]);
  const [courses, setCourses] = useState<Course[]>([]);
  const [savedJobs, setSavedJobs] = useState<SavedJob[]>([]);
  const [savedFilter, setSavedFilter] = useState({ q: "", offset: 0 });
  const [jobHistory, setJobHistory] = useState<{
    items: JobHistoryEntry[]; q: string; offset: number; has_more: boolean;
  } | null>(null);
  const [jobComparison, setJobComparison] = useState<SavedJobComparison[]>([]);
  const [savedJobTitle, setSavedJobTitle] = useState("");
  const [report, setReport] = useState<CareerReport | null>(null);
  const [chatInput, setChatInput] = useState("");
  const [chat, setChat] = useState<ChatResult | null>(null);
  const [knowledgeMode, setKnowledgeMode] = useState<KnowledgeMode>("rag");
  const [wikiSources, setWikiSources] = useState<{
    userId: string;
    items: Awaited<ReturnType<typeof listWikiEvidence>>["items"];
    offset: number;
  } | null>(null);
  const [wikiSelection, setWikiSelection] = useState<string[]>([]);
  const [wikiTitle, setWikiTitle] = useState("");
  const [confirmWiki, setConfirmWiki] = useState(false);
  const [openedWiki, setOpenedWiki] = useState<{ userId: string; page: WikiPage } | null>(null);
  const [memoryInput, setMemoryInput] = useState("");
  const [proposal, setProposal] = useState<ProfileProposal | null>(null);
  const [evaluation, setEvaluation] = useState<EvaluationRun | null>(null);
  const [telemetry, setTelemetry] = useState<ObservabilitySummary | null>(null);
  const [deleteEvidenceId, setDeleteEvidenceId] = useState("");
  const [accountDeletionConfirm, setAccountDeletionConfirm] = useState("");
  const [auditEvents, setAuditEvents] = useState<AuditEvent[]>([]);
  const [busy, setBusy] = useState<string | null>(null);
  const [notice, setNotice] = useState<Notice>(null);
  const [resourceStatus, setResourceStatus] = useState({ loading: true, errors: [] as string[] });
  const [resourceRefresh, setResourceRefresh] = useState(0);
  const [browserDraft, setBrowserDraft] = useState<{ capture: BrowserCaptureDraft; userId: string } | null>(null);
  const [selectedCaptureItems, setSelectedCaptureItems] = useState<number[]>([]);
  const [latestRun, setLatestRun] = useState<BackgroundRun | null>(null);
  const [importResult, setImportResult] = useState<ImportResult | null>(null);
  const [tasksVersion, setTasksVersion] = useState(0);
  const [learningProgress, setLearningProgress] = useState<{
    planId: string; userId: string; items: LearningProgressEntry[];
  } | null>(null);
  const activeAction = useRef(false);
  const submittedKeys = useRef(new Map<string, string>());
  const gapNames = confirmedGaps.split(/[,，、\n]+/).map((item) => item.trim()).filter(Boolean);
  const selfAssessment = { education: education || null, confirmed_gaps: gapNames };
  const analysisChanged = Boolean(analysis && (
    analysis.title !== jobTitle.trim() || analysis.jd_text !== jdText.trim() ||
    analysis.report.weekly_hours !== undefined && analysis.report.weekly_hours !== weeklyHours ||
    (analysis.report.self_assessment?.education ?? null) !== selfAssessment.education ||
    JSON.stringify(analysis.report.self_assessment?.confirmed_gaps ?? []) !== JSON.stringify(gapNames)
  ));
  const planId = analysis?.id;
  const planProgress = learningProgress?.planId === planId && learningProgress?.userId === userId
    ? learningProgress.items : null;

  useEffect(() => {
    if (!planId) return;
    let active = true;
    void getLearningPlan(planId, userId).then((plan) => {
      if (active) setLearningProgress({ planId, userId, items: plan.items });
    }, () => {
      if (active) setNotice({ kind: "error", text: "读取学习进度失败。请重新打开这份分析。" });
    });
    return () => { active = false; };
  }, [planId, userId]);

  const skills = useMemo(
    () => profile?.items.filter((item) => item.category === "skill") ?? [],
    [profile],
  );

  // Notices used to stay until the next action replaced them, so a single
  // toast could sit over the navigation indefinitely. Clear them on a timer;
  // the duration is long enough to read a two-line message.
  useEffect(() => {
    if (!notice) return;
    const timer = window.setTimeout(() => setNotice(null), 4500);
    return () => window.clearTimeout(timer);
  }, [notice]);

  useEffect(() => {
    const controller = new AbortController();
    function resource<T>(name: string, request: Promise<T>, accept: (value: T) => void) {
      return request.then((value) => {
        if (!controller.signal.aborted) accept(value);
        return null;
      }, () => name);
    }
    const requests = [
      resource("职业画像", getProfile(userId), setProfile),
      resource("画像概览", getProfileOverview(userId), setOverview),
      resource("证据列表", listEvidence(userId), (value) => setEvidenceList(value.items)),
      resource("课程目录", getCourses(), setCourses),
    ];
    if (canOperate) {
      requests.push(
        resource("质量评测", getEvaluationRuns(), (runs) => setEvaluation(runs[0] ?? null)),
        resource("模型观测", getObservabilitySummary(), setTelemetry),
      );
    }
    void Promise.all(requests).then((results) => {
      if (!controller.signal.aborted) {
        setResourceStatus({ loading: false, errors: results.filter((item) => item !== null) });
      }
    });
    return () => controller.abort();
  }, [canOperate, userId, resourceRefresh]);

  useEffect(() => {
    let active = true;
    void listSavedJobs(userId, savedFilter.q, savedFilter.offset).then(
      (rows) => { if (active) setSavedJobs(rows); },
      () => { if (active) setNotice({ kind: "error", text: "读取岗位收藏失败。" }); },
    );
    return () => { active = false; };
  }, [userId, savedFilter, resourceRefresh]);

  function retryResources() {
    setJobComparison([]);
    setResourceStatus({ loading: true, errors: [] });
    setResourceRefresh((version) => version + 1);
  }


  async function run(label: string, action: () => Promise<void>) {
    if (activeAction.current) return;
    activeAction.current = true;
    setBusy(label);
    setNotice(null);
    try {
      await action();
    } catch (error) {
      setNotice({ kind: "error", text: error instanceof Error ? error.message : "操作失败" });
    } finally {
      activeAction.current = false;
      setBusy(null);
    }
  }

  async function submitTask(identity: string, submit: (key: string) => Promise<BackgroundRun>) {
    if (!submittedKeys.current.has(identity) && submittedKeys.current.size >= 64) {
      throw new Error("未确认的提交过多，请先检查后台任务列表。");
    }
    const key = submittedKeys.current.get(identity) ?? crypto.randomUUID();
    submittedKeys.current.set(identity, key);
    let task;
    try {
      task = await submit(key);
    } catch (error) {
      if (error instanceof ApiError && error.submissionRejected) {
        submittedKeys.current.delete(identity);
      }
      throw error;
    }
    submittedKeys.current.delete(identity);
    setLatestRun(task);
    setNotice({ kind: "ok", text: task.status === "waiting_confirmation"
      ? "任务已创建，在后台任务中确认后执行。" : "已提交，可在后台任务中查看进度与结果。" });
    document.getElementById("runs")?.scrollIntoView({ block: "start" });
  }

  function openRunResult(task: BackgroundRun) {
    if (task.user_id !== userId || !task.result) return;
    const result = task.result;
    void run("run-result", async () => {
      if (task.operation === "file_import" || task.operation === "media_import") {
        retryResources();
        const { items } = await listWikiEvidence(userId);
        const wanted = new Set(result.evidence_ids ?? []);
        setImportResult({
          label: task.operation === "file_import" ? "文档导入" : "媒体解析",
          count: result.count ?? 0,
          parseStatus: result.parse_status,
          readableCount: result.readable_count,
          ocrPendingCount: result.ocr_pending_count,
          duplicateCount: result.duplicate_count,
          warnings: result.warnings,
          evidenceIds: result.evidence_ids,
          items: wanted.size ? items.filter((item) => wanted.has(item.id)) : [],
        });
        document.getElementById("profile")?.scrollIntoView({ block: "start" });
      } else if (result.job_analysis_id) {
        const saved = await getJobAnalysis(result.job_analysis_id);
        restoreAnalysis(saved);
        document.getElementById("matching")?.scrollIntoView();
      } else if (result.report_id) {
        const saved = await getCareerReport(result.report_id);
        const origin = await getJobAnalysis(saved.job_analysis_id).catch(() => null);
        if (origin?.user_id === userId) restoreAnalysis(origin);
        else setAnalysis(null);
        setReport(saved);
        document.getElementById("report")?.scrollIntoView();
      } else if (result.wiki_slug) {
        setOpenedWiki({ userId, page: await getWikiPage(userId, result.wiki_slug) });
        setKnowledgeMode("hybrid");
        document.getElementById("copilot")?.scrollIntoView();
      }
    });
  }

  function restoreAnalysis(saved: JobAnalysis) {
    setJobComparison([]);
    setJobTitle(saved.title);
    setJdText(saved.jd_text);
    setWeeklyHours(saved.report.weekly_hours ?? 10);
    setEducation(saved.report.self_assessment?.education ?? "");
    setConfirmedGaps(saved.report.self_assessment?.confirmed_gaps.join("、") ?? "");
    setAnalysis(saved);
    setReport(null);
  }

  useEffect(() => {
    const input = new URLSearchParams(window.location.search);
    const analysisId = input.get("analysis");
    const reportId = input.get("report");
    const proposalId = input.get("proposal");
    if (proposalId) {
      let active = true;
      void listPendingProfileUpdates(userId).then((proposals) => {
        if (!active) return;
        const pending = proposals.find((item) => item.id === proposalId);
        if (pending) setProposal(pending);
        else setNotice({ kind: "error", text: "这条画像建议已处理或不属于当前工作区。" });
      }, () => {
        if (active) setNotice({ kind: "error", text: "无法读取待审核的画像建议。" });
      });
      return () => { active = false; };
    }
    if (!analysisId && !reportId) return;
    let active = true;
    const request = analysisId ? getJobAnalysis(analysisId) : getCareerReport(reportId!);
    void request.then(async (saved) => {
      if (!active) return;
      if (saved.user_id !== userId) {
        setNotice({ kind: "error", text: "当前工作区无法查看这项结果。" });
      } else if ("jd_text" in saved) {
        restoreAnalysis(saved);
      } else {
        const origin = await getJobAnalysis(saved.job_analysis_id).catch(() => null);
        if (!active) return;
        if (origin?.user_id === userId) restoreAnalysis(origin);
        else setAnalysis(null);
        setReport(saved);
      }
    }, () => {
      if (active) setNotice({ kind: "error", text: "无法读取该结果，请从对应会话重试。" });
    });
    return () => { active = false; };
  }, [userId]);

  function handleBuildProfile(event?: FormEvent) {
    event?.preventDefault();
    void run("profile", async () => {
      if (event) {
        await importEvidence(userId, evidenceText);
      }
      const result = await rebuildProfile(userId).catch((error: unknown) => {
        retryResources();
        throw error;
      });
      setProfile(result);
      setOverview(await getProfileOverview(userId));
      setEvidenceList((await listEvidence(userId)).items);
      setJobComparison([]);
      setAnalysis(null);
      setReport(null);
      setNotice({ kind: "ok", text: `画像已更新：${result.count} 个可追溯条目` });
    });
  }

  function handleJob(event: FormEvent) {
    event.preventDefault();
    void run("job", async () => {
      const input = {
        title: jobTitle.trim(), jd_text: jdText.trim(), weekly_hours: weeklyHours,
        self_assessment: selfAssessment,
      };
      await submitTask(JSON.stringify([userId, "job", input]), (key) =>
        createRun(userId, { operation: "job_analysis", input }, key));
    });
  }

  function handleSaveJob() {
    void run("save-job", async () => {
      const saved = await saveJob({
        user_id: userId,
        title: savedJobTitle.trim() || jobTitle,
        jd_text: jdText,
        notes: weeklyHours ? `每周可投入 ${weeklyHours} 小时` : "",
      });
      setSavedFilter({ q: "", offset: 0 });
      setSavedJobTitle("");
      setNotice({ kind: "ok", text: `已保存「${saved.title}」。` });
    });
  }

  function handleEditSavedJob(row: SavedJob, onSaved: () => void) {
    return run("edit-saved-job", async () => {
      await updateSavedJob(userId, row);
      setSavedFilter((filter) => ({ ...filter }));
      setJobComparison([]);
      onSaved();
      setNotice({ kind: "ok", text: "岗位收藏已更新。历史分析保留原始输入。" });
    });
  }

  function handleDeleteSavedJob(id: string, onDeleted: () => void) {
    return run("delete-saved-job", async () => {
      await deleteSavedJob(id, userId);
      setSavedFilter((filter) => ({ ...filter }));
      setJobComparison([]);
      onDeleted();
      setNotice({ kind: "ok", text: "岗位已从收藏移除。" });
    });
  }

  function loadJobHistory(q = "", offset = 0) {
    void run("job-history", async () => {
      setJobHistory({ ...(await listJobAnalyses(userId, q, offset)), q, offset });
    });
  }

  function handleCompareJobs(ids: string[]) {
    void run("compare-jobs", async () => {
      setJobComparison((await compareSavedJobs(userId, ids)).jobs);
    });
  }

  function handleOpenJob(job: SavedJob) {
    setJobTitle(job.title);
    setJdText(job.jd_text);
    setEducation("");
    setConfirmedGaps("");
    setAnalysis(null);
    setReport(null);
  }

  function handleRecommendRoles() {
    void run("roles", async () => {
      const rows = await recommendRoles(userId, 5);
      setRoleSuggestions(rows);
      setNotice({ kind: "ok", text: rows.length ? `给出 ${rows.length} 个相邻方向，理由均可回查证据。` : "暂无可推荐方向，请先导入证据并生成画像。" });
    });
  }

  function handleProgress(step: LearningPlanStep, changes: ProgressChanges, revision: number) {
    if (!planId || planProgress === null) return;
    void run("progress", async () => {
      try {
        const saved = await updateLearningProgress(planId, userId, {
          skill: step.skill, stage: step.stage, expected_revision: revision, ...changes,
        });
        setLearningProgress((current) => current?.planId === planId && current.userId === userId
          ? { ...current, items: [
            ...current.items.filter((row) => row.stage !== saved.stage || row.skill !== saved.skill),
            saved,
          ] } : current);
        setNotice({ kind: "ok", text: `${step.skill} 的学习记录已保存。` });
      } catch (error) {
        if (error instanceof ApiError && error.status === 409) {
          const latest = await getLearningPlan(planId, userId);
          setLearningProgress((current) => current?.planId === planId && current.userId === userId
            ? { ...current, items: latest.items } : current);
        }
        throw error;
      }
    });
  }

  function handleChat(event: FormEvent) {
    event.preventDefault();
    void run("chat", async () => {
      const result = await sendChat(userId, chatInput, chat?.thread_id,
        analysisChanged ? undefined : analysis?.id, knowledgeMode);
      setChat(result);
    });
  }

  function loadWikiSources(offset = 0, resetSelection = false) {
    void run("wiki-sources", async () => {
      const { items } = await listWikiEvidence(userId, offset);
      setWikiSources({ userId, items, offset });
      if (resetSelection || wikiSources?.userId !== userId) setWikiSelection([]);
    });
  }

  function handleWikiCompile(event: FormEvent) {
    event.preventDefault();
    if (wikiSources?.userId !== userId || !wikiSelection.length || !wikiTitle.trim()) return;
    void run("wiki-compile", async () => {
      const title = wikiTitle.trim();
      const ids = [...wikiSelection].sort();
      await submitTask(JSON.stringify([userId, "wiki", title, ids, confirmWiki]), (key) =>
        createRun(userId, {
          operation: "wiki_compile", requires_confirmation: confirmWiki,
          input: { slug: `topic-${key}`, title, evidence_ids: ids },
        }, key));
    });
  }

  function openWiki(slug: string) {
    void run("wiki-page", async () => {
      const page = await getWikiPage(userId, slug);
      setOpenedWiki({ userId, page });
    });
  }

  function handleReport(assessmentIds: string[]) {
    if (!analysis || analysisChanged) return;
    void run("report", async () => {
      const input = { job_analysis_id: analysis.id, assessment_result_ids: assessmentIds };
      await submitTask(JSON.stringify([userId, "report", input]), (key) =>
        createRun(userId, { operation: "report", input }, key));
    });
  }

  function handleReportDownload() {
    if (!report) return;
    void run("report-download", async () => {
      const markdown = await downloadCareerReport(report.id);
      const blob = new Blob([markdown], { type: "text/markdown;charset=utf-8" });
      const url = URL.createObjectURL(blob);
      const anchor = document.createElement("a");
      anchor.href = url;
      anchor.download = `careerlens-report-v${report.version}.md`;
      anchor.click();
      URL.revokeObjectURL(url);
      setNotice({ kind: "ok", text: "Markdown 职业报告已下载。" });
    });
  }

  function handleReportRevision(actions: string[], note: string) {
    if (!report) return;
    void run("report-edit", async () => {
      setReport(await saveReportRevision(report.id, actions, note));
      setNotice({ kind: "ok", text: "行动建议已保存为新的报告版本。" });
    });
  }

  function handleProposal(event: FormEvent) {
    event.preventDefault();
    void run("proposal", async () => {
      const result = await proposeProfileUpdate(userId, memoryInput);
      setProposal(result);
      setNotice({ kind: "ok", text: "已生成画像变更草案，确认前不会写入。" });
    });
  }

  function handleDecision(approve: boolean) {
    if (!proposal) return;
    void run("decision", async () => {
      const result = await decideProfileUpdate(proposal.id, approve);
      setProposal(result);
      if (approve) {
        setProfile(await getProfile(userId));
        setOverview(await getProfileOverview(userId));
        setAnalysis(null);
        setReport(null);
      }
      setNotice({ kind: "ok", text: approve ? "已确认并写入长期画像。" : "已拒绝，本次没有修改画像。" });
    });
  }

  function handleBilibili(event: ChangeEvent<HTMLInputElement>) {
    const file = event.target.files?.[0];
    if (!file) return;
    void run("bilibili", async () => {
      const result = await importBilibiliExport(userId, file);
      setNotice({
        kind: "ok",
        text: `B站导出已导入 ${result.created_count} 条，跳过 ${result.duplicate_count} 条重复内容。`,
      });
    });
    event.target.value = "";
  }

  function handleWeibo(event: ChangeEvent<HTMLInputElement>) {
    const file = event.target.files?.[0];
    if (!file) return;
    void run("weibo", async () => {
      const result = await importWeiboExport(userId, file);
      setNotice({
        kind: "ok",
        text: `微博导出已导入 ${result.created_count} 条，跳过 ${result.duplicate_count} 条重复内容。`,
      });
    });
    event.target.value = "";
  }

  function handleBrowserCapture(event: ChangeEvent<HTMLInputElement>) {
    const file = event.target.files?.[0];
    if (!file) return;
    setBrowserDraft(null);
    setSelectedCaptureItems([]);
    void run("browser-preview", async () => {
      if (!userId.trim()) throw new Error("请先填写用户标识。");
      if (file.size > 2_000_000) throw new Error("采集文件不能超过 2 MB。");
      const capture = parseBrowserCaptureDraft(await file.text());
      setBrowserDraft({ capture, userId: userId.trim() });
      setSelectedCaptureItems(capture.items.map((_, index) => index));
      setNotice({ kind: "ok", text: `已读取 ${capture.items.length} 条采集内容。请逐条核对，确认后才会入库。` });
    });
    event.target.value = "";
  }

  function handleConfirmBrowserCapture() {
    if (!browserDraft || !selectedCaptureItems.length) return;
    void run("browser-capture", async () => {
      const capture = {
        ...browserDraft.capture,
        items: browserDraft.capture.items.filter((_, index) => selectedCaptureItems.includes(index)),
      };
      const file = new File([JSON.stringify(capture)], "careerlens-reviewed-capture.json", { type: "application/json" });
      const result = await importBrowserCapture(browserDraft.userId, file);
      setBrowserDraft(null);
      setSelectedCaptureItems([]);
      setNotice({
        kind: "ok",
        text: `已为 ${browserDraft.userId} 导入 ${result.created_count} 条，跳过 ${result.skipped_count} 条无效项与 ${result.duplicate_count} 条重复项。互动记录仅作兴趣线索。`,
      });
    });
  }

  function handleMedia(event: ChangeEvent<HTMLInputElement>) {
    handleUpload(event, true);
  }

  function handleDocument(event: ChangeEvent<HTMLInputElement>) {
    handleUpload(event, false);
  }

  function handleUpload(event: ChangeEvent<HTMLInputElement>, media: boolean) {
    const file = event.target.files?.[0];
    if (!file) return;
    void run(media ? "media" : "document", async () => {
      if (file.size > 200 * 1024 * 1024) throw new Error("文件超过上传上限。");
      const signal = workspaceRequestSignal();
      const hash = await crypto.subtle.digest("SHA-256", await file.arrayBuffer());
      signal.throwIfAborted();
      const digest = Array.from(new Uint8Array(hash), (part) => part.toString(16).padStart(2, "0"));
      const identity = JSON.stringify([userId, media, file.name, file.type, digest.join("")]);
      await submitTask(identity, (key) => createUploadRun(userId, file, media, key));
    });
    event.target.value = "";
  }

  function handleEvaluation() {
    void run("evaluation", async () => {
      const [result, summary] = await Promise.all([
        runBenchmarkRegression(),
        getObservabilitySummary(),
      ]);
      setEvaluation(result.run);
      setTelemetry(summary);
      setNotice({
        kind: result.status === "passed" ? "ok" : "error",
        text: result.status === "passed"
          ? `质量门禁通过：${result.run.dataset_name}`
          : `质量门禁失败：${result.failures.length} 项指标低于基线`,
      });
    });
  }

  function handleExport() {
    void run("export", async () => {
      const data = await exportUserData(userId);
      const blob = new Blob([JSON.stringify(data, null, 2)], { type: "application/json" });
      const url = URL.createObjectURL(blob);
      const anchor = document.createElement("a");
      anchor.href = url;
      anchor.download = `careerlens-${userId}-export.json`;
      anchor.click();
      URL.revokeObjectURL(url);
      setAuditEvents(await getAuditLog(userId));
      setNotice({ kind: "ok", text: "用户数据已导出，导出动作已写入审计日志。" });
    });
  }

  function handleLoadAudit() {
    void run("audit", async () => setAuditEvents(await getAuditLog(userId)));
  }

  function handleDeleteEvidence() {
    if (!deleteEvidenceId || !window.confirm("确认删除这条 Evidence？关联的解析块、Wiki 专题和版本也可能被删除。")) return;
    void run("delete", async () => {
      const result = await deleteEvidence(deleteEvidenceId);
      setDeleteEvidenceId("");
      setProfile(await getProfile(userId));
      setOverview(await getProfileOverview(userId));
      setEvidenceList((await listEvidence(userId)).items);
      setOpenedWiki(null);
      setChat(null);
      setAnalysis(null);
      setReport(null);
      setWikiSources(null);
      setWikiSelection([]);
      setAuditEvents(await getAuditLog(userId));
      setNotice({ kind: "ok", text: `Evidence 已删除，并清理 ${result.removed_profile_items} 个失去证据的画像条目。` });
    });
  }

  function handleDeleteAccount() {
    if (accountDeletionConfirm !== userId) return;
    if (!window.confirm("确认关闭账号访问并清除数据？外部索引和检查点可能需要后台处理。")) return;
    void run("delete-account", async () => {
      const result = await deleteAccount(userId);
      const cleanup = result.cleanup_status === "completed" ? "外部清理已完成。" : "外部清理状态见回执。";
      onDeleted(`已关闭账号访问。${cleanup}回执 ${result.receipt_id}`);
    });
  }


  return {
    userId, evidenceText, setEvidenceText, profile, setProfile, overview, setOverview, evidenceList, setEvidenceList, jobTitle, setJobTitle, jdText, setJdText, weeklyHours, setWeeklyHours, education, setEducation, confirmedGaps, setConfirmedGaps, analysis, analysisChanged, setAnalysis, roleSuggestions, setRoleSuggestions, courses, setCourses, savedJobs, setSavedJobs, savedJobTitle, setSavedJobTitle, report, setReport, chatInput, setChatInput, chat, setChat, knowledgeMode, setKnowledgeMode, wikiSources, setWikiSources, wikiSelection, setWikiSelection, wikiTitle, setWikiTitle, confirmWiki, setConfirmWiki, openedWiki, setOpenedWiki, memoryInput, setMemoryInput, proposal, setProposal, evaluation, setEvaluation, telemetry, setTelemetry, deleteEvidenceId, setDeleteEvidenceId, accountDeletionConfirm, setAccountDeletionConfirm, auditEvents, setAuditEvents, busy, setBusy, notice, setNotice, resourceStatus, retryResources, browserDraft, setBrowserDraft, selectedCaptureItems, setSelectedCaptureItems, latestRun, setLatestRun, importResult, setImportResult, tasksVersion, setTasksVersion, run, submitTask, openRunResult, handleBuildProfile, handleJob, handleSaveJob, handleCompareJobs, handleOpenJob, jobComparison, savedFilter, setSavedFilter, handleEditSavedJob, handleDeleteSavedJob, jobHistory, loadJobHistory, handleRecommendRoles, planProgress, handleProgress, handleChat, loadWikiSources, handleWikiCompile, openWiki, handleReport, handleReportRevision, handleReportDownload, handleProposal, handleDecision, handleBilibili, handleWeibo, handleBrowserCapture, handleConfirmBrowserCapture, handleMedia, handleDocument, handleUpload, handleEvaluation, handleExport, handleLoadAudit, handleDeleteEvidence, handleDeleteAccount, skills,
  };
}
