"use client";

import { ImportResultCard } from "@/components/import-result-card";
import { AssessmentCard } from "@/components/assessment-card";
import { CareerDocuments } from "@/components/career-documents";
import { ImportHub } from "@/components/import-hub";
import { CapabilityCards, ProfileModes } from "@/components/profile-enhancements";
import { CourseCatalog, LearningBoard, RoleSuggestions } from "@/components/learning-board";
import { CoverageCard, EvidenceTimeline, ProfileRadar, SkillMatrix } from "@/components/profile-insights";
import { EvidenceReference, matchStatus, ReportOverview, ScoreBreakdown } from "@/components/score-breakdown";
import { RunCenter } from "@/components/run-center";
import { SiteHeader } from "@/components/site-chrome";
import Link from "next/link";
import { useEffect, useState, type FormEvent, type ReactNode } from "react";
import {
  SESSION_CHANGE, activateCareerLearningToWeek, clearAccessToken, getEvaluationRuns, getObservabilitySummary,
  getWorkspaceSession, listAssessmentResults, listGoals, readLedger, readPersonalCalendar, registerOwner,
  resetWorkspaceRequests, runBenchmarkRegression, setAccessToken, workspaceRequestSignal,
  type AssessmentResult, type EvaluationRun, type KnowledgeMode, type LearningPlanStep,
  type ObservabilitySummary, type JobSelfAssessment, type LearningProgressEntry,
  type PersonalGoal, type SavedJob, type WorkspaceSession,
} from "@/lib/api";
import { useWorkspace } from "@/lib/use-workspace";
import { setLocalWorkspaceUser, useLocalWorkspaceUser } from "@/lib/local-workspace";
import { usePersonalCalendar } from "@/lib/personal-calendar";

const INTENT_LABELS: Record<string, string> = {
  evidence_explanation: "证据解释",
  skill_gap: "能力缺口",
  career_direction: "职业方向",
  profile_question: "画像问答",
  memory_update: "画像纠正",
  unrelated: "范围外提问",
};

export default function Home() {
  const demoUser = useLocalWorkspaceUser();
  const [session, setSession] = useState<WorkspaceSession | null>(null);
  const [revision, setRevision] = useState(0);
  const [connectionError, setConnectionError] = useState("");
  const [connectionNotice, setConnectionNotice] = useState("");
  const [connecting, setConnecting] = useState(false);

  useEffect(() => {
    function resetSession() {
      setSession(null);
      setConnectionError("");
      setRevision((version) => version + 1);
    }
    window.addEventListener(SESSION_CHANGE, resetSession);
    return () => window.removeEventListener(SESSION_CHANGE, resetSession);
  }, []);

  useEffect(() => {
    const controller = new AbortController();
    void getWorkspaceSession(controller.signal).then((verified) => {
      if (!controller.signal.aborted) setSession(verified);
    }, (error: unknown) => {
      if (!controller.signal.aborted) {
        setConnectionError(error instanceof Error ? error.message : "无法连接工作台。");
      }
    });
    return () => controller.abort();
  }, [revision]);

  function login(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const token = String(new FormData(event.currentTarget).get("token") ?? "").trim();
    if (!token) return;
    event.currentTarget.reset();
    setConnectionNotice("");
    setAccessToken(token);
  }

  async function bootstrap(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = event.currentTarget;
    const values = new FormData(form);
    const signal = workspaceRequestSignal();
    setConnecting(true);
    setConnectionError("");
    try {
      const created = await registerOwner(
        String(values.get("user_id") || demoUser), String(values.get("secret") ?? ""),
      );
      if (signal.aborted) return;
      form.reset();
      setConnectionNotice("凭证已创建并保存在本次浏览器会话。");
      setAccessToken(created.token);
    } catch (error) {
      if (!signal.aborted) {
        setConnectionError(error instanceof Error ? error.message : "创建凭证失败。");
      }
    } finally {
      setConnecting(false);
    }
  }

  const demo = !!session && !session.user_id && (
    session.mode === "disabled" || (session.mode === "optional" && !session.can_operate)
  );
  const userId = session?.user_id ?? (demo ? demoUser : "");
  return <main className="site-page workspace-page">
    <SiteHeader active="workspace" />
    {!(session && userId.trim()) && (
      <section className="workspace" aria-label="账号入口">
        <div className="pt-2">
          <p className="eyebrow">Account & Career Workspace</p>
          <h1 className="mt-2 text-[30px] font-extrabold tracking-[-0.035em] sm:text-[34px]">职业档案与账号</h1>
          <p className="mt-2.5 max-w-[640px] text-[13.5px] leading-[1.75] text-muted-foreground">
            连接个人工作区后，导入资料、构建职业画像与岗位匹配，并管理导出与删除。还没有账号？展开「创建 Owner Token」用注册密钥创建本地账号。
          </p>
        </div>
      </section>
    )}
    <section className="workspace workspace-identity" aria-label="工作台身份">
      {demo && <label>用户标识<input value={demoUser} required onChange={(event) => {
        resetWorkspaceRequests();
        setLocalWorkspaceUser(event.target.value);
      }} /></label>}
      {session && (session.user_id || session.mode !== "disabled" && session.can_operate) &&
        <div><span>{session.user_id ?? "实例运维"}</span><button type="button" className="secondary"
          onClick={clearAccessToken}>退出会话</button></div>}
      {session && session.mode !== "disabled" && !session.user_id && !session.can_operate &&
        <form onSubmit={login}><label>访问令牌<input name="token" type="password" required /></label>
          <button type="submit">连接工作台</button></form>}
      {session?.registration_enabled && !session.user_id &&
        <details><summary>创建 Owner Token</summary><form onSubmit={bootstrap}>
          {!demo && <label>账号标识<input name="user_id" required maxLength={128} /></label>}
          <label>注册密钥<input name="secret" type="password" autoComplete="off" /></label>
          <button type="submit" disabled={connecting || demo && !demoUser.trim()}>创建并连接</button>
        </form></details>}
      {!session && !connectionError && <p role="status">正在确认工作台身份…</p>}
      {connectionError && <p role="alert">{connectionError} <button type="button" className="secondary"
        onClick={() => { setConnectionError(""); setRevision((version) => version + 1); }}>重试</button></p>}
      {connectionNotice && <p role="status">{connectionNotice}</p>}
    </section>
    {session && userId.trim() && <WorkspaceContent
      key={`${revision}:${userId}`} userId={userId} canOperate={session.can_operate}
      onDeleted={(message) => {
        setConnectionNotice(message);
        if (demo) setLocalWorkspaceUser(`demo-${crypto.randomUUID().slice(0, 8)}`);
        clearAccessToken();
      }}
    />}
    {session?.can_operate && !demo && !userId && <OperationsOnly key={revision} />}
  </main>;
}

function WorkspaceContent({ userId, canOperate, onDeleted }: {
  userId: string;
  canOperate: boolean;
  onDeleted: (message: string) => void;
}) {
  const [selectedJobIds, setSelectedJobIds] = useState<string[]>([]);
  const [savedSearch, setSavedSearch] = useState("");
  const [historySearch, setHistorySearch] = useState("");
  const [savedEdit, setSavedEdit] = useState<SavedJob | null>(null);
  const [assessmentChoices, setAssessmentChoices] = useState<AssessmentResult[] | null>(null);
  const [selectedAssessmentIds, setSelectedAssessmentIds] = useState<string[]>([]);
  const [learningGoals, setLearningGoals] = useState<PersonalGoal[]>([]);
  const [learningGoalId, setLearningGoalId] = useState("");
  const [learningDay, setLearningDay] = useState("");
  const calendar = usePersonalCalendar();
  const {
    evidenceText, setEvidenceText, profile, overview, evidenceList, jobTitle, setJobTitle, jdText, setJdText, weeklyHours, setWeeklyHours, education, setEducation, confirmedGaps, setConfirmedGaps, analysis, analysisChanged, roleSuggestions, courses, savedJobs, savedJobTitle, setSavedJobTitle, report, chatInput, setChatInput, chat, knowledgeMode, setKnowledgeMode, wikiSources, wikiSelection, setWikiSelection, wikiTitle, setWikiTitle, confirmWiki, setConfirmWiki, openedWiki, memoryInput, setMemoryInput, proposal, evaluation, telemetry, deleteEvidenceId, setDeleteEvidenceId, accountDeletionConfirm, setAccountDeletionConfirm, auditEvents, busy, notice, setNotice, resourceStatus, retryResources, browserDraft, setBrowserDraft, selectedCaptureItems, setSelectedCaptureItems, latestRun, importResult, setImportResult, tasksVersion, openRunResult, handleBuildProfile, handleJob, handleSaveJob, handleCompareJobs, handleOpenJob, jobComparison, savedFilter, setSavedFilter, handleEditSavedJob, handleDeleteSavedJob, jobHistory, loadJobHistory, handleRecommendRoles, planProgress, handleProgress, handleChat, loadWikiSources, handleWikiCompile, openWiki, handleReport, handleReportRevision, handleReportDownload, handleProposal, handleDecision, handleBilibili, handleWeibo, handleBrowserCapture, handleConfirmBrowserCapture, handleMedia, handleDocument, handleEvaluation, handleExport, handleLoadAudit, handleDeleteEvidence, handleDeleteAccount, skills,
  } = useWorkspace(userId, canOperate, onDeleted);
  const currentAnalysis = analysisChanged ? null : analysis;

  useEffect(() => {
    let active = true;
    void listGoals().then((rows) => {
      if (!active) return;
      setLearningGoals(rows);
      setLearningGoalId((current) => current || rows[0]?.id || "");
    }, () => {
      if (active) setLearningGoals([]);
    });
    return () => { active = false; };
  }, [userId]);

  async function activateLearningStep(step: LearningPlanStep, item?: LearningProgressEntry) {
    if (!item) return;
    const goal = learningGoals.find((row) => row.id === learningGoalId);
    if (!goal) {
      setNotice({ kind: "error", text: "请先在目标与计划页创建一个可用目标。" });
      return;
    }
    try {
      const learningWeek = (await readPersonalCalendar(learningDay || undefined)).window.week_start;
      const ledger = await readLedger(learningWeek);
      const minutes = Math.max(30, Math.min(10_080, Math.round((step.estimated_hours || 1) * 60)));
      await activateCareerLearningToWeek({
        user_id: userId,
        request_key: crypto.randomUUID(),
        learning_id: item.id,
        goal_id: goal.id,
        title: `${step.skill} · ${step.goal}`,
        planned_minutes: minutes,
        week_start: learningWeek,
        revisions: {
          capacity_revision: ledger.capacity_revision,
          ledger_revision: ledger.revision,
          goal_revisions: { [goal.id]: goal.revision },
        },
      });
      setNotice({ kind: "ok", text: "学习步骤已通过统一周账本纳入计划。" });
      retryResources();
    } catch (error) {
      setNotice({
        kind: "error",
        text: error instanceof Error ? error.message : "纳入周计划失败，请重试。",
      });
    }
  }

  return (
    <>
      <nav className="workspace-subnav" aria-label="工作台模块">
        <span>职业资料与结果</span>
        <div><a href="#profile">职业画像</a><a href="#matching">岗位匹配</a><a href="#report">职业报告</a><a href="#copilot">Career Copilot</a><a href="#runs">后台任务</a><a href="#assessment">自我探索</a>{canOperate && <a href="#quality">质量评测</a>}<a href="#privacy">数据控制</a></div>
      </nav>

      <section className="hero" id="top">
        <div>
          <h1>职业工作台</h1>
          <p className="hero-copy">从自己的简历或项目开始。导入资料后粘贴目标岗位，检查哪些要求已有证据、哪些需要核实。</p>
          <div className="report-actions"><Link href="/demo">体验虚构案例</Link><Link href="/agent">用对话完成职业任务</Link></div>
        </div>
        <div className="hero-metric" aria-label="当前状态">
          <span>当前用户</span>
          <strong>{userId}</strong>
          <p>{profile ? `${profile.count} 项画像` : "尚未构建画像"} · {evidenceList.length} 条证据</p>
        </div>
      </section>

      <div className="workspace-steps-wrap">
        <nav className="workspace-steps" aria-label="工作流程">
          <a href="#profile"><b>1</b><span><strong>导入与画像</strong><small>Evidence → Profile</small></span></a>
          <a href="#matching"><b>2</b><span><strong>岗位匹配</strong><small>JD → Match</small></span></a>
          <a href="#report"><b>3</b><span><strong>职业报告</strong><small>Report</small></span></a>
          <a href="#copilot"><b>4</b><span><strong>追问</strong><small>Copilot</small></span></a>
          <a href="#assessment"><b>5</b><span><strong>自我探索</strong><small>Optional</small></span></a>
          <a href="#dossier">个人档案</a>
          <a href="#outputs">我的产出</a>
        </nav>
      </div>

      {notice && <div className={`notice ${notice.kind}`} role="status">{notice.text}</div>}
      <div className="workspace">
        {resourceStatus.loading && <p role="status">正在读取工作台资料…</p>}
        {resourceStatus.errors.length > 0 && <p role="alert">
          {resourceStatus.errors.join("、")}读取失败。 <button type="button" className="secondary"
            onClick={retryResources}>重试读取</button>
        </p>}
      </div>
      <section className="workspace" id="profile">
        <div className="section-heading">
          <div><span>01</span><h2>构建职业画像</h2></div>
          <p>先从简历、自述或导出内容建立 Evidence。</p>
        </div>
        {importResult && <ImportResultCard result={importResult} onDismiss={() => setImportResult(null)} onDeleteEvidence={(id) => setDeleteEvidenceId(id)} />}

        <div className="two-column">
          <form id="import-form" className="panel input-panel" onSubmit={handleBuildProfile}>
            <label>个人经历与自述<textarea rows={9} value={evidenceText} onChange={(event) => setEvidenceText(event.target.value)} required /></label>
            <button disabled={busy !== null}>{busy === "profile" ? "正在构建…" : "导入并生成画像"}<span>↗</span></button>
            <button type="button" className="secondary" onClick={() => handleBuildProfile()}
              disabled={busy !== null || (profile?.freshness?.status === "needs_evidence" && evidenceList.length === 0)}>
              根据已导入的资料更新画像
            </button>
            {profile?.freshness?.status === "needs_evidence" && <small>请先导入可读资料。扫描件有待 OCR 时可以另传带文字层的文件。</small>}
            {(["stale", "needs_build", "legacy_unknown"] as const).some((status) => status === profile?.freshness?.status)
              && <small>资料尚未纳入当前画像。更新后可用于岗位技能分析。</small>}
          </form>
          <div className="panel profile-panel">
            <div className="panel-title"><h3>Structured Profile</h3><span>{profile ? `${profile.count} ITEMS` : "WAITING"}</span></div>
            {skills.length ? <div className="skill-list">{skills.map((skill) => (
              <article key={skill.id}>
                <div><strong>{skill.name}</strong><small>{skill.evidence_ids.length} 条证据</small></div>
                <LevelScale level={skill.level} />
                <span className="skill-meta">L{skill.level}<em>可信{confidenceBand(skill.confidence)}</em></span>
              </article>
            ))}</div> : (
              <Empty
                text="导入经历后，这里会显示带等级、证据条数与 Evidence ID 的技能画像。"
                action={<a className="empty-action" href="#import-form">填入第一段经历 ↑</a>}
              />
            )}
            {skills.length > 0 && <p className="profile-score-note">刻度是抽取器给出的等级（1–5）；可信度只分高/中/低三档，因为同分证据的细微差别不可信。两者都不是“具备该能力”的概率，请结合 Evidence 原文核对。</p>}
          </div>
        </div>
        {profile ? (
          <>
            <div className="insight-grid">
              <ProfileRadar profile={profile} />
              <CoverageCard overview={overview} />
              <SkillMatrix profile={profile} />
              <EvidenceTimeline evidence={evidenceList} />
            </div>
            <CapabilityCards profile={profile} evidence={evidenceList} />
          </>
        ) : (
          <div className="insight-placeholder">
            <strong>导入第一段经历后，这里会生成画像洞察</strong>
            <p>包括能力雷达、证据覆盖度、技能矩阵与证据时间线；每个条目都绑定可回看原文的 Evidence。能力卡只在有证据支撑时出现。</p>
          </div>
        )}
        <ProfileModes userId={userId} onNotice={(text) => setNotice({ kind: "ok", text })} />
        <ImportHub userId={userId} onImported={retryResources}
          onNotice={(text) => setNotice({ kind: "ok", text })} />
        <div className="connector-strip">
          <div><span>IMPORT HUB / 用户主动提供</span><h3>从个人数据源继续补充证据</h3><p>只支持用户上传文件、平台导出文件与当前页手动采集；不读取 Cookie、不自动翻页、不后台爬取。点赞/收藏/关注只作兴趣线索，不会变成能力事实。</p></div>
          <label className="upload-card"><b>Bilibili Export</b><small>JSON · 视频标题 / 简介 / 字幕 / 标签</small><input type="file" accept="application/json,.json" onChange={handleBilibili} disabled={busy !== null} /><i>{busy === "bilibili" ? "导入中…" : "选择导出文件 ↗"}</i></label>
          <label className="upload-card"><b>Weibo Export</b><small>JSON / CSV · 正文 / 话题 / 转发 / 时间</small><input type="file" accept="application/json,text/csv,.json,.csv" onChange={handleWeibo} disabled={busy !== null} /><i>{busy === "weibo" ? "导入中…" : "选择导出文件 ↗"}</i></label>
          <label className="upload-card"><b>Browser Capture</b><small>B站 / 微博 / 抖音 / 掘金 / CSDN / 知乎 / 小红书 / GitHub · 发布/贡献=自报，互动=兴趣线索 · JSON</small><input type="file" accept="application/json,.json" onChange={handleBrowserCapture} disabled={busy !== null} /><i>{busy === "browser-preview" ? "读取中…" : "选择采集文件并核对 ↗"}</i></label>
          <label className="upload-card"><b>OCR / ASR</b><small>PNG / JPG / MP3 / WAV / MP4 / WEBM</small><input type="file" accept="image/*,audio/*,video/*" onChange={handleMedia} disabled={busy !== null} /><i>{busy === "media" ? "解析中…" : "选择媒体文件 ↗"}</i></label>
          <label className="upload-card"><b>文档 · PDF / Word .docx / 表格</b><small>PDF / DOCX / XLSX / TXT / MD / CSV · 保留页码与表格；扫描页需 OCR，旧 .doc 请另存为 .docx 或带文字层 PDF</small><input type="file" accept=".pdf,.docx,.xlsx,.txt,.md,.markdown,.csv,.tsv" onChange={handleDocument} disabled={busy !== null} /><i>{busy === "document" ? "解析中…" : "选择文档 ↗"}</i></label>
          <label className="upload-card"><b>HTML / 导出 ZIP</b><small>网页另存为 HTML、个人数据下载 ZIP · 只本地解析，不联网、不登录平台</small><input type="file" accept=".html,.htm,.zip" onChange={handleDocument} disabled={busy !== null} /><i>{busy === "document" ? "解析中…" : "选择导出文件 ↗"}</i></label>
        </div>
        {browserDraft && <div className="capture-review" aria-label="页面采集审核">
          <div className="capture-review-head">
            <div><span>REVIEW BEFORE IMPORT</span><h3>核对页面采集内容</h3><p>目标用户：{browserDraft.userId} · {browserDraft.capture.platform} / {browserDraft.capture.kind} · 已选 {selectedCaptureItems.length} / {browserDraft.capture.items.length} 条</p></div>
            <div className="capture-review-actions"><button type="button" className="secondary" onClick={() => setSelectedCaptureItems(browserDraft.capture.items.map((_, index) => index))}>全选</button><button type="button" className="secondary" onClick={() => setSelectedCaptureItems([])}>全不选</button></div>
          </div>
          <p className="capture-review-note">只导入勾选的条目。请核对内容确实来自自己的页面，且没有不希望保存的文字。发布内容按用户自报处理；点赞、收藏与关注仅用于兴趣线索。</p>
          <div className="capture-review-list">{browserDraft.capture.items.map((item, index) => <label key={`${item.url}-${index}`} className="capture-review-item">
            <input type="checkbox" checked={selectedCaptureItems.includes(index)} onChange={(event) => setSelectedCaptureItems((current) => event.target.checked ? [...current, index] : current.filter((value) => value !== index))} />
            <span><strong>{item.title || `条目 ${index + 1}`}</strong><small>{item.text.slice(0, 240)}</small><em>{item.url}</em></span>
          </label>)}</div>
          <div className="capture-review-actions"><button type="button" onClick={handleConfirmBrowserCapture} disabled={busy !== null || selectedCaptureItems.length === 0}>{busy === "browser-capture" ? "导入中…" : `确认导入 ${selectedCaptureItems.length} 条`}</button><button type="button" className="secondary" disabled={busy !== null} onClick={() => { setBrowserDraft(null); setSelectedCaptureItems([]); setNotice({ kind: "ok", text: "已取消，本次采集内容没有写入。" }); }}>取消</button></div>
        </div>}
        <div className={`memory-panel${proposal ? " has-proposal" : ""}`}>
          <div><span>HUMAN IN THE LOOP</span><h3>长期画像纠正</h3><p>模型只生成变更草案；只有你确认后，系统才把它作为新证据写入画像。</p></div>
          <form onSubmit={handleProposal}><textarea rows={3} aria-label="长期画像纠正内容" value={memoryInput} onChange={(event) => setMemoryInput(event.target.value)} required /><button disabled={busy !== null}>{busy === "proposal" ? "解析中…" : "生成变更草案"}</button></form>
          {proposal && <div className={`proposal ${proposal.status}`}><b>{proposal.status === "pending" ? "等待确认" : proposal.status === "approved" ? "已写入" : "已拒绝"}</b>{proposal.changes.map((change, index) => <p key={`${change.name}-${index}`}><code>{change.action}</code> {change.category} · {change.name}</p>)}{proposal.status === "pending" && <div><button type="button" onClick={() => handleDecision(true)} disabled={busy !== null}>确认写入</button><button type="button" className="secondary" onClick={() => handleDecision(false)} disabled={busy !== null}>拒绝</button></div>}</div>}
        </div>
      </section>

      <section className="workspace dark-section" id="matching">
        <div className="section-heading light">
          <div><span>02</span><h2>岗位逐项匹配</h2></div>
          <p>逐项识别岗位要求，与带证据引用的职业画像对照。</p>
        </div>
        <form className="jd-form" onSubmit={handleJob}>
          <div className="jd-fields">
            <label>岗位名称<input value={jobTitle} onChange={(event) => setJobTitle(event.target.value)} required /></label>
            <label className="hours">每周学习小时<input type="number" min="1" max="80" value={weeklyHours} onChange={(event) => setWeeklyHours(Number(event.target.value))} /></label>
            <label className="wide">岗位描述<textarea rows={6} value={jdText} onChange={(event) => setJdText(event.target.value)} required /></label>
            <details className="wide">
              <summary>补充自己确认过的信息（可选）</summary>
              <label>最高学历<select value={education ?? ""} onChange={(event) =>
                setEducation(event.target.value as JobSelfAssessment["education"])}>
                <option value="">暂不填写</option><option value="associate">大专</option>
                <option value="bachelor">本科</option><option value="master">硕士</option>
                <option value="doctorate">博士</option>
              </select></label>
              <label>我确定还没掌握的岗位技能<input value={confirmedGaps} maxLength={1600}
                onChange={(event) => setConfirmedGaps(event.target.value)} placeholder="例如 Docker、SQL" /></label>
            </details>
            <button disabled={busy !== null}>{busy === "job" ? "分析中…" : "分析匹配度"}</button>
          </div>
          <div className="score-card">
            <span>证据支持的匹配</span>
            <strong>{currentAnalysis?.skill_match_score != null
              ? <>{currentAnalysis.skill_match_score}<small>%</small></>
              : <span className="score-empty">{currentAnalysis?.score_applicable === false
                ? "本次无技能分" : currentAnalysis ? "历史分析" : "待分析"}</span>}</strong>
            <p>{analysisChanged ? "岗位输入已变化，请重新分析。" : currentAnalysis?.report.recommendation ?? "完成画像后提交岗位描述"}</p>
            {currentAnalysis && <small className="score-disclaimer">
              规则匹配分，不是录用概率
              {currentAnalysis.report.required_unknown_count !== undefined && ` · 待核实的必需能力 ${currentAnalysis.report.required_unknown_count} 项`}
            </small>}
          </div>
        </form>
        {currentAnalysis && <ScoreBreakdown analysis={currentAnalysis} />}
        <div className="jd-save-row">
          <label>保存当前 JD 用于对比<input value={savedJobTitle} placeholder={jobTitle || "岗位名称"} onChange={(event) => setSavedJobTitle(event.target.value)} /></label>
          <button type="button" onClick={handleSaveJob} disabled={busy !== null}>保存 JD</button>
          <span>可选择两到三份进行对比</span>
        </div>
        <details><summary>岗位收藏与对比</summary>
          <form className="input-panel" onSubmit={(event) => {
            event.preventDefault();
            setSavedFilter({ q: savedSearch.trim(), offset: 0 });
          }}>
            <label>搜索收藏<input value={savedSearch} maxLength={160}
              onChange={(event) => setSavedSearch(event.target.value)} /></label>
            <button disabled={busy !== null}>查找岗位</button>
          </form>
          {!savedJobs.length && <p>当前页没有匹配的岗位。</p>}
          {savedJobs.slice(0, 10).map((job) => <div key={job.id}>
            <label><input type="checkbox" checked={selectedJobIds.includes(job.id)}
              disabled={busy !== null || (selectedJobIds.length >= 3 && !selectedJobIds.includes(job.id))}
              onChange={(event) => setSelectedJobIds((prior) => event.target.checked
                ? [...prior, job.id] : prior.filter((id) => id !== job.id))} />{job.title}</label>
            <button className="secondary" type="button" disabled={busy !== null}
              onClick={() => handleOpenJob(job)}>打开 JD</button>
            <button className="secondary" type="button" disabled={busy !== null}
              onClick={() => setSavedEdit(job)}>编辑收藏</button>
            <button className="secondary" type="button" disabled={busy !== null}
              onClick={() => {
                if (window.confirm(`从收藏移除「${job.title}」？`)) void handleDeleteSavedJob(job.id, () => {
                  setSelectedJobIds((prior) => prior.filter((id) => id !== job.id));
                  setSavedEdit((prior) => prior?.id === job.id ? null : prior);
                });
              }}>移除收藏</button>
          </div>)}
          {savedFilter.offset > 0 && <button type="button" className="secondary" disabled={busy !== null}
            onClick={() => setSavedFilter({ ...savedFilter, offset: savedFilter.offset - 10 })}>上一页收藏</button>}
          {savedJobs.length > 10 && <button type="button" className="secondary" disabled={busy !== null}
            onClick={() => setSavedFilter({ ...savedFilter, offset: savedFilter.offset + 10 })}>下一页收藏</button>}
          {savedEdit && <form className="input-panel" onSubmit={(event) => {
            event.preventDefault();
            void handleEditSavedJob(savedEdit, () => setSavedEdit(null));
          }}>
            <label>收藏标题<input maxLength={255} required value={savedEdit.title}
              onChange={(event) => setSavedEdit({ ...savedEdit, title: event.target.value })} /></label>
            <label>收藏原文<textarea maxLength={40000} required value={savedEdit.jd_text}
              onChange={(event) => setSavedEdit({ ...savedEdit, jd_text: event.target.value })} /></label>
            <label>收藏备注<textarea maxLength={4000} value={savedEdit.notes}
              onChange={(event) => setSavedEdit({ ...savedEdit, notes: event.target.value })} /></label>
            <button disabled={busy !== null}>保存收藏修改</button>
            <button type="button" className="secondary" onClick={() => setSavedEdit(null)}>取消编辑</button>
          </form>}
          {selectedJobIds.length > 0 && <p>已选 {selectedJobIds.length} 份
            <button type="button" className="secondary" disabled={busy !== null}
              onClick={() => setSelectedJobIds([])}>清除选择</button></p>}
          <button type="button" disabled={busy !== null || selectedJobIds.length < 2}
            onClick={() => handleCompareJobs(selectedJobIds)}>对比所选 JD</button>
          {jobComparison.length === selectedJobIds.length && jobComparison.length > 0 &&
            jobComparison.every((job) => selectedJobIds.includes(job.id)) &&
            <div className="role-grid">{jobComparison.map((job) => {
              const comparison = job.analysis;
              return <article key={job.id}>
                <h4>{job.title}</h4>
                {comparison?.freshness === "current" ? <>
                  <p>技能匹配 {comparison.skill_match_score == null ? "无适用技能分" : `${comparison.skill_match_score}%`}</p>
                  <p>技能组有证据 {comparison.coverage.assessed_groups} / {comparison.coverage.total_skill_groups}</p>
                  <p>必需技能待核实 {comparison.required_unknown_count} 项 · 确认缺口 {comparison.required_gap_count} 项</p>
                  <p>必需资格待核实 {comparison.qualification_summary.required_unknown} 项 · 暂不符合 {comparison.qualification_summary.required_not_met} 项</p>
                  {comparison.unresolved_required && <p>有必需条件需对照原文核实。</p>}
                  <p>已排入学习计划 {comparison.estimated_hours} 小时</p>
                  <p>{comparison.recommendation}</p>
                  <a href={`/workspace?analysis=${encodeURIComponent(comparison.analysis_id)}#matching`}>查看分析详情</a>
                </> : <p>{comparison?.freshness === "stale" ? "分析已过期。请打开 JD 重新分析。" : "请打开 JD 并完成岗位分析。"}</p>}
                <details><summary>查看 JD 原文</summary><p style={{ whiteSpace: "pre-wrap" }}>{job.jd_text}</p></details>
              </article>;
            })}</div>}
        </details>
        <details onToggle={(event) => {
          if (event.currentTarget.open && !jobHistory) loadJobHistory();
        }}><summary>岗位分析历史</summary>
          <form className="input-panel" onSubmit={(event) => {
            event.preventDefault();
            loadJobHistory(historySearch.trim());
          }}>
            <label>搜索分析标题<input maxLength={160} value={historySearch}
              onChange={(event) => setHistorySearch(event.target.value)} /></label>
            <button disabled={busy !== null}>查找分析</button>
          </form>
          {jobHistory && <>
            {!jobHistory.items.length && <p>当前页没有岗位分析。</p>}
            <ul>{jobHistory.items.map((item) => <li key={item.id}>
              <a href={`/workspace?analysis=${encodeURIComponent(item.id)}#matching`}>{item.title}</a>
              {" · "}{item.freshness === "current" ? "当前" : "历史"}{" · "}{item.created_at.slice(0, 10)}
            </li>)}</ul>
            {jobHistory.offset > 0 && <button type="button" className="secondary" disabled={busy !== null}
              onClick={() => loadJobHistory(jobHistory.q, jobHistory.offset - 15)}>上一页分析</button>}
            {jobHistory.has_more && <button type="button" className="secondary" disabled={busy !== null}
              onClick={() => loadJobHistory(jobHistory.q, jobHistory.offset + 15)}>下一页分析</button>}
          </>}
        </details>
        <div className="role-actions">
          <button type="button" onClick={handleRecommendRoles} disabled={busy !== null}>{busy === "roles" ? "生成中…" : "查看相邻职业方向"}</button>
          <small>方向来自本地教学模板；理由必须回到真实技能与证据，不使用人格测评结果排序。</small>
        </div>
        <RoleSuggestions rows={roleSuggestions} />
        {currentAnalysis && <div className="match-grid">
          <div className="match-table">
            <div className="table-row head"><span>岗位要求</span><span>状态</span><span>证据</span></div>
            {currentAnalysis.matches.map((match, index) => <div className="table-row" key={match.id ?? index}>
              <span>{match.name}<small>{match.priority === "preferred" ? "加分项" : "必需"}{match.alternative_group && " · 同组任选其一"}</small></span>
              <span className={`pill ${match.status}`}>{matchStatus(match)}</span>
              <div>{match.evidence_ids.map((id, index) => <EvidenceReference key={id}
                id={id} label={`证据 ${index + 1}`} />)}
                {match.conflicting_evidence_ids?.map((id) => <EvidenceReference key={id}
                  id={id} label="核对与自陈冲突的旧证据" />)}
                {!match.evidence_ids.length && !match.conflicting_evidence_ids?.length && <span>暂无</span>}
              </div>
            </div>)}
          </div>
          <div className="path-card"><h3>学习与练习</h3><p className="path-disclaimer">为已确认的缺口和部分满足的要求安排练习。</p>{currentAnalysis.learning_path.length ? currentAnalysis.learning_path.map((step) => <article key={step.skill}><b>0{step.stage}</b><div><strong>{step.skill}</strong><p>{step.goal}</p><small>{step.start_week ? `第 ${step.start_week} 周起 · ` : ""}预计 {step.weeks} 周{step.estimated_hours ? ` / ${step.estimated_hours} 小时` : ""}</small></div></article>) : <Empty text="先核实证据，或确认需要学习的技能。" />}</div>
        </div>}
        {analysis && <>
          <div className="learning-activation">
            <label>纳入周计划的日期
              <input type="date" value={learningDay || calendar?.data?.window.week_start || ""}
                onChange={(event) => setLearningDay(event.target.value)} />
            </label>
            <label>关联目标
              <select value={learningGoalId}
                onChange={(event) => setLearningGoalId(event.target.value)}>
                {learningGoals.map((goal) => (
                  <option key={goal.id} value={goal.id}>{goal.title}</option>
                ))}
              </select>
            </label>
            {!learningGoals.length && <small>先在目标与计划页创建目标，再纳入周计划。</small>}
          </div>
          <LearningBoard key={analysis.id} steps={analysis.learning_path as LearningPlanStep[]}
            items={planProgress} busy={busy !== null} onProgress={handleProgress}
            onActivate={(step, item) => void activateLearningStep(step, item)} />
        </>}
        {!!analysis?.report.unplanned_gaps?.length && <p className="insight-note">
          本轮尚未排入学习计划的技能 · {analysis.report.unplanned_gaps.join("、")}
        </p>}
        <CourseCatalog courses={courses} />
      </section>

      <CareerDocuments userId={userId} evidence={evidenceList}
        analysisId={currentAnalysis?.id} onDossierSaved={retryResources} />
      <section className="workspace report-section" id="report">
        <div className="section-heading">
          <div><span>03</span><h2>完整职业报告</h2></div>
          <p>将画像、岗位证据、能力缺口和学习路线固化为可追溯版本。</p>
        </div>
        <div className="report-shell">
          <div className="report-intro">
            <span>REPORT BUILDER</span>
            <h3>{report?.title ?? "等待岗位分析"}</h3>
            <p>{report?.content.executive_summary ?? "先完成目标 JD 分析，再生成八个固定章节的职业报告。模型只负责在证据边界内润色；不可用时自动生成确定性版本。"}</p>
            <div className="report-actions">
              <button type="button" onClick={() => handleReport(selectedAssessmentIds)} disabled={busy !== null || !currentAnalysis}>{busy === "report" ? "生成中…" : report ? "生成新版本" : "生成职业报告"}</button>
              <button type="button" className="secondary" onClick={handleReportDownload} disabled={busy !== null || !report}>{busy === "report-download" ? "导出中…" : "下载 Markdown"}</button>
            </div>
            <details><summary>选择要加入报告的自我探索记录（可选）</summary>
              <button type="button" className="secondary" onClick={() => void listAssessmentResults(userId)
                .then((rows) => {
                  setAssessmentChoices(rows);
                  setSelectedAssessmentIds((ids) => ids.filter((id) => rows.some((row) => row.id === id)));
                }).catch(() => setNotice({ kind: "error", text: "无法读取自我探索记录。" }))}>读取记录</button>
              {assessmentChoices?.length === 0 && <p>还没有自我探索记录。</p>}
              {assessmentChoices?.map((item) => <label key={item.id}>
                <input type="checkbox" checked={selectedAssessmentIds.includes(item.id)}
                  disabled={selectedAssessmentIds.length >= 3 && !selectedAssessmentIds.includes(item.id)}
                  onChange={(event) => setSelectedAssessmentIds((ids) => event.target.checked
                    ? [...ids, item.id] : ids.filter((id) => id !== item.id))} />
                {item.instrument} · {item.taken_at.slice(0, 10)}
              </label>)}
            </details>
            {currentAnalysis && <small>生成依据为 {currentAnalysis.title}（分析 {currentAnalysis.id.slice(0, 8)}）</small>}
            {analysisChanged && <small>岗位输入已变化，请先重新分析。</small>}
            {report && <div className="report-meta"><span>VERSION {report.version}</span><span>{report.model_diagnostics.provider} / {report.model_diagnostics.model}</span><span>{report.content.referenced_evidence_ids.length} EVIDENCE</span>{report.is_stale && <span className="stale">STALE</span>}</div>}
          </div>
          <div className="report-preview">
            {report ? <>
              <article><b>01</b><div><span>个人职业画像</span><strong>{report.content.core_capabilities.slice(0, 4).map((item) => item.name).join(" · ") || "等待画像"}</strong></div></article>
              <article><b>02</b><div><span>推荐就业方向</span><strong>{report.content.career_direction.primary_role} · {report.content.career_direction.match_score == null
                ? "本次无技能分" : `${report.content.career_direction.match_score}%`}</strong></div></article>
              <article><b>03</b><div><span>能力缺口</span><strong>{report.content.skill_gaps.map((item) => item.name).join(" · ") || "当前 JD 无明确缺口"}</strong></div></article>
              <article><b>04</b><div><span>下一步行动</span><strong>{report.content.action_plan[0]}</strong></div></article>
              <blockquote>{report.content.interview_pitch}</blockquote>
            </> : (
              <Empty
                text="报告会保留版本号、Provider 诊断与 Evidence 引用。先完成一次岗位匹配，再生成报告。"
                action={<a className="empty-action" href="#matching">去岗位匹配 ↓</a>}
              />
            )}
          </div>
        </div>
        {report && <ReportOverview key={report.id} content={report.content}
          busy={busy !== null} onSave={handleReportRevision} />}
      </section>

      <section className="workspace copilot" id="copilot">
        <div className="section-heading"><div><span>04</span><h2>Career Copilot</h2></div><p>追问结论，直接查看引用证据。</p></div>
        <details className="wiki-controls">
          <summary>从证据编译 Wiki 专题</summary>
          <form onSubmit={handleWikiCompile}>
            <label>专题标题<input value={wikiTitle} maxLength={255} onChange={(event) => setWikiTitle(event.target.value)} required /></label>
            <label className="run-confirm"><input type="checkbox" checked={confirmWiki}
              onChange={(event) => setConfirmWiki(event.target.checked)} /> 先创建任务，确认后编译</label>
            <button type="button" className="secondary" disabled={busy !== null} onClick={() => loadWikiSources(0, true)}>加载证据</button>
            {wikiSources?.userId === userId && <>
              <p>已选 {wikiSelection.length} / 50 条证据。{wikiSources.items.length === 0 && "本页没有证据。"}</p>
              <div className="wiki-source-list">
                {wikiSources.items.map((item) => <label key={item.id}>
                  <input type="checkbox" checked={wikiSelection.includes(item.id)}
                    disabled={wikiSelection.length >= 50 && !wikiSelection.includes(item.id)}
                    onChange={(event) => setWikiSelection((current) => event.target.checked
                      ? [...current, item.id] : current.filter((id) => id !== item.id))} />
                  <span>{item.source_name} · {item.content.slice(0, 100)}</span>
                </label>)}
              </div>
              <div className="report-actions">
                {wikiSources.offset > 0 && <button type="button" className="secondary" disabled={busy !== null} onClick={() => loadWikiSources(wikiSources.offset - 50)}>上一页</button>}
                {wikiSources.items.length === 50 && <button type="button" className="secondary" disabled={busy !== null} onClick={() => loadWikiSources(wikiSources.offset + 50)}>下一页</button>}
                <button disabled={busy !== null || !wikiSelection.length}>{busy === "wiki-compile" ? "编译中…" : "编译 Wiki"}</button>
              </div>
            </>}
          </form>
        </details>
        {openedWiki?.userId === userId && <article className="wiki-controls">
          <h3>{openedWiki.page.title} · v{openedWiki.page.version}</h3>
          <p className="wiki-markdown">{openedWiki.page.content}</p>
          <p>证据 ID：{openedWiki.page.chunk_refs.join(" · ")}</p>
        </article>}
        <label className="knowledge-mode">检索模式
          <select value={knowledgeMode} onChange={(event) => setKnowledgeMode(event.target.value as KnowledgeMode)}>
            <option value="rag">RAG · 原始证据</option>
            <option value="wiki">Wiki · 已编译专题</option>
            <option value="hybrid">混合 · 证据和专题</option>
          </select>
        </label>
        <div className="chat-shell">
          <div className="chat-context"><span>当前用户</span><strong>{userId}</strong><p>{skills.slice(0, 4).map((item) => item.name).join(" · ") || "等待画像"}</p></div>
          <div className="conversation">
            {chat ? <>
              {chat.messages.map((message, index) => (
                <div key={`${message.created_at ?? "msg"}-${index}`} className={`bubble ${message.role === "user" ? "user" : "agent"}`}>
                  {message.role === "assistant" && <small>LIFELENS · {INTENT_LABELS[message.intent ?? chat.intent] ?? (message.intent ?? chat.intent)}</small>}
                  <p>{message.content}</p>
                  {message.role === "assistant" && index === chat.messages.length - 1 && <div className="retrieval-badges"><span>{chat.model.provider} / {chat.model.model}</span><span>{chat.retrieval.backend}</span><span>{chat.retrieval.fusion}</span><span>{chat.retrieval.reranker}</span>{chat.model.fallback && <span className="fallback">model fallback</span>}{chat.retrieval.fallback && <span className="fallback">retrieval fallback</span>}</div>}
                </div>
              ))}
              {chat.evidence.length > 0 && <div className="evidence-stack">
                <b>引用来源 · {chat.retrieval.mode ?? "rag"}</b>
                {chat.evidence.map((item) => item.source_kind === "wiki"
                  ? <details key={item.page_id}><summary>{item.title}<span>Wiki</span></summary>
                    <p>{item.content}</p>
                    <button type="button" className="secondary" disabled={busy !== null} onClick={() => openWiki(item.slug)}>打开 Wiki 全文</button>
                    <p>证据 ID：{item.chunk_refs.join(" · ")}</p>
                  </details>
                  : <details key={item.evidence_id}><summary>{item.source_name}<span>RAG</span></summary>
                    <p>{item.content}</p><code>{item.evidence_id}</code>
                  </details>)}
              </div>}
            </> : (
              <Empty
                text="Copilot 只回答与你的证据有关的问题。可以先从这句开始。"
                action={
                  <button type="button" className="empty-action" onClick={() => setChatInput("为什么认为我适合 Agent 开发？")}>
                    用这个问题开始 ↑
                  </button>
                }
              />
            )}
            <form className="chat-input" onSubmit={handleChat}><input value={chatInput} onChange={(event) => setChatInput(event.target.value)} aria-label="向个人助手提问" placeholder="询问你的职业画像…" required /><button aria-label="发送" disabled={busy !== null}>↑</button></form>
          </div>
        </div>
      </section>

      <RunCenter key={`${userId}:${latestRun?.id ?? ""}:${tasksVersion}`} userId={userId}
        latest={latestRun} refresh={tasksVersion} onOpen={openRunResult} />

      <section className="workspace assessment-section" id="assessment">
        <AssessmentCard userId={userId} onNotice={(text) => setNotice({ kind: "ok", text })} />
      </section>

      {canOperate && <QualityPanel evaluation={evaluation} telemetry={telemetry}
        busy={busy !== null} running={busy === "evaluation"} onEvaluate={handleEvaluation} />}

      <section className="workspace privacy-section" id="privacy">
        <div className="section-heading light">
          <div><span>06</span><h2>隐私与数据控制</h2></div>
          <p>Token 只返回一次；导出和删除会留下不包含原文的审计记录。</p>
        </div>
        <div className="privacy-grid">
          <article><span>02 / PORTABILITY</span><h3>导出我的数据</h3><p>导出 Evidence、画像、JD 分析、职业报告、画像纠正和审计日志，不包含 Token 哈希。</p><button type="button" onClick={handleExport} disabled={busy !== null}>{busy === "export" ? "导出中…" : "下载 JSON 数据副本"}</button></article>
          <article><span>03 / ERASURE</span><h3>删除数据</h3><p>可删除单条 Evidence；永久删除账号会同时清理数据库、向量、对话状态和全部 Token。</p><input value={deleteEvidenceId} onChange={(event) => setDeleteEvidenceId(event.target.value)} aria-label="待删除的 Evidence ID" placeholder="Evidence ID" /><button type="button" className="danger" onClick={handleDeleteEvidence} disabled={busy !== null || !deleteEvidenceId}>{busy === "delete" ? "删除中…" : "删除 Evidence"}</button><div className="erasure-divider" /><input value={accountDeletionConfirm} onChange={(event) => setAccountDeletionConfirm(event.target.value)} aria-label="输入用户名确认永久删除" placeholder={`输入 ${userId} 确认永久删除`} /><button type="button" className="danger" onClick={handleDeleteAccount} disabled={busy !== null || accountDeletionConfirm !== userId}>{busy === "delete-account" ? "正在永久删除…" : "永久删除账号"}</button></article>
          <article className="audit-card"><span>04 / AUDIT</span><h3>最近操作</h3><button type="button" className="secondary" onClick={handleLoadAudit} disabled={busy !== null}>{busy === "audit" ? "读取中…" : "刷新审计日志"}</button>{auditEvents.length ? <div>{auditEvents.map((event) => <p key={event.id}><b>{event.action}</b><small>{event.resource_id ?? event.resource_type}</small></p>)}</div> : <p>尚未读取审计事件。</p>}</article>
        </div>
      </section>

    </>
  );
}

function QualityPanel({ evaluation, telemetry, busy, running, onEvaluate }: {
  evaluation: EvaluationRun | null;
  telemetry: ObservabilitySummary | null;
  busy: boolean;
  running: boolean;
  onEvaluate: () => void;
}) {
  return (
<section className="workspace quality-section" id="quality">
        <div className="section-heading">
          <div><span>05</span><h2>质量评测与观测</h2></div>
          <p>使用人工标注基准衡量抽取、检索和匹配，不让模型自己给自己打分。</p>
        </div>
        <div className="quality-grid">
          <div className="quality-main">
            <div className="quality-title"><div><span>CONTINUOUS REGRESSION GATE</span><h3>{evaluation?.dataset_name ?? "等待首次评测"}</h3></div><button type="button" onClick={onEvaluate} disabled={busy}>{running ? "评测中…" : "运行质量门禁"}</button></div>
            <div className="metric-grid">
              <Metric label="Profile Extraction F1" value={evaluation?.profile_extraction_f1} />
              <Metric label={`Evidence Recall@${evaluation?.metrics.recall_k ?? "K"}`} value={evaluation?.evidence_recall_at_k} />
              <Metric label="Supported Claim Rate" value={evaluation?.supported_claim_rate} />
              <Metric label="Requirement Matching F1" value={evaluation?.requirement_matching_f1} />
            </div>
            {evaluation?.details.regression && <div className={`gate-strip ${evaluation.details.regression.status}`}><strong>{evaluation.details.regression.status === "passed" ? "PASS" : "FAIL"}</strong><span>{evaluation.details.regression.status === "passed" ? "全部核心指标达到冻结基线" : `${evaluation.details.regression.failures.length} 项指标未达到最低阈值`}</span></div>}
            <p className="sample-note">{evaluation ? `${evaluation.metrics.case_count} 个场景 · ${evaluation.metrics.query_count} 个检索问题 · ${evaluation.metrics.claim_count} 个画像结论` : "开发基准用于持续回归；真实业务指标需另行扩充脱敏人工标注集后再引用。"} {evaluation?.dataset_name.includes("dev-benchmark") && "当前为合成开发基准，不代表真实用户准确率。"}</p>
          </div>
          <aside className="telemetry-card">
            <span>MODEL OBSERVABILITY</span><h3>当前进程 · 最近请求</h3>
            <dl><div><dt>请求数</dt><dd>{telemetry?.request_count ?? 0}</dd></div><div><dt>成功率</dt><dd>{Math.round((telemetry?.success_rate ?? 0) * 100)}%</dd></div><div><dt>平均延迟</dt><dd>{telemetry?.average_latency_ms ?? 0}<small> ms</small></dd></div><div><dt>P95 延迟</dt><dd>{telemetry?.p95_latency_ms ?? 0}<small> ms</small></dd></div><div><dt>Token</dt><dd>{(telemetry?.prompt_tokens ?? 0) + (telemetry?.completion_tokens ?? 0)}</dd></div><div><dt>估算成本</dt><dd>{telemetry?.pricing_status === "configured" ? `$${telemetry.estimated_cost_usd.toFixed(4)}` : "缺少完整价格"}</dd></div></dl>
            <p>成本由环境变量中的每百万 Token 单价估算；OTLP Span 只记录模型、耗时、Token 和状态，不记录 Prompt、API Key 或 Evidence 原文。</p>
          </aside>
        </div>
      </section>
  );
}

function OperationsOnly() {
  const [evaluation, setEvaluation] = useState<EvaluationRun | null>(null);
  const [telemetry, setTelemetry] = useState<ObservabilitySummary | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  useEffect(() => {
    let active = true;
    void getEvaluationRuns().then((runs) => { if (active) setEvaluation(runs[0] ?? null); },
      () => { if (active) setError("评测记录读取失败。"); });
    void getObservabilitySummary().then((summary) => { if (active) setTelemetry(summary); },
      () => { if (active) setError("模型观测读取失败。"); });
    return () => { active = false; };
  }, []);
  async function evaluate() {
    setBusy(true);
    setError("");
    try {
      setEvaluation((await runBenchmarkRegression()).run);
      setTelemetry(await getObservabilitySummary());
    } catch (failure) {
      setError(failure instanceof Error ? failure.message : "运行评测失败。");
    } finally {
      setBusy(false);
    }
  }
  return <>
    {error && <p role="alert">{error}</p>}
    <QualityPanel evaluation={evaluation} telemetry={telemetry} busy={busy} running={busy}
      onEvaluate={() => void evaluate()} />
  </>;
}

function Empty({ text, action }: { text: string; action?: ReactNode }) {
  return <div className="empty"><span>＋</span><p>{text}</p>{action}</div>;
}

/** Skill level as five discrete marks: a 1/5 and a 5/5 must never look alike. */
function LevelScale({ level }: { level: number }) {
  return (
    <span className="level-scale" role="img" aria-label={`等级 ${level} / 5`}>
      {[1, 2, 3, 4, 5].map((n) => <i key={n} className={n <= level ? "on" : ""} />)}
    </span>
  );
}

const confidenceBand = (value: number) => (value >= .9 ? "高" : value >= .8 ? "中" : "低");

function Metric({ label, value }: { label: string; value?: number }) {
  return <article><span>{label}</span><strong>{value === undefined ? "—" : Math.round(value * 100)}<small>{value === undefined ? "" : "%"}</small></strong><i><b style={{ width: `${(value ?? 0) * 100}%` }} /></i></article>;
}
