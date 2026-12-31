"use client";

import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { UserRound } from "lucide-react";
import { SiteHeader } from "@/components/site-chrome";
import { EmptyState } from "@/components/ui/empty-state";
import {
  ApiError, adoptModelManualAnalysis, createProfileClaim, decideProfileClaim, deleteProfileClaim,
  listProfileClaims, readControlledContext, readPersonalSpec, readProfileClaim, updateProfileClaimUse,
  type ControlledContext, type ManualAnalysisResult, type PersonalSpec, type PersonalModelSelection,
  type ProfileClaim,
} from "@/lib/api";
import { PersonalModelTask, usePersonalModelCapability } from "@/components/personal-model-task";
import {
  claimVersions, PersonalSourcePicker, sourceIds, sourceLabels, type SourceChoice,
  type SourceLimits,
} from "@/components/personal-source-picker";
import { claimStatus, claimText, groupClaims, specHighlights } from "@/lib/profile-s2";
import { usePersonalCalendar } from "@/lib/personal-calendar";
import { usePersonalSessionRevision } from "@/lib/use-personal-session";
import { Suspense, useEffect, useRef, useState, type FormEvent } from "react";
import styles from "./s2.module.css";

const subjects = [
  "self_report.current_focus",
  "preferences.learning_method",
  "reflection.note",
  "custom.custom_note",
];
const subjectTitles: Record<string, string> = {
  "self_report.current_focus": "当前关注",
  "self_report.import": "导入的自述",
  "preferences.learning_method": "学习偏好",
  "reflection.note": "反思",
  "custom.custom_note": "其他自述",
  "custom.ai.preference": "已确认的偏好",
  "custom.ai.reflection": "已确认的反思",
};
const categoryTitles: Record<string, string> = {
  self_report: "个人经历与自述", preferences: "兴趣与偏好", reflection: "反思", custom: "自述与提取陈述",
};
const useTitles = { self: "个人助手", planning: "计划", export: "导出" };
const kindTitles: Record<string, string> = {
  fact: "事实", self_report: "自述", preference: "偏好", reflection: "反思", hypothesis: "假设", intention: "意向",
};
const timestamp = new Intl.DateTimeFormat("zh-CN", { dateStyle: "medium", timeStyle: "short" });
const contextBudget = 2400;

function message(error: unknown) {
  return error instanceof Error ? error.message : "操作失败，请重试。";
}

const allPurposes = ["self", "planning", "export"] as const;

function UseEditor({ claim, onDone, onError }: {
  claim: ProfileClaim; onDone: (note: string) => void; onError: (note: string) => void;
}) {
  const [purposes, setPurposes] = useState<string[]>(claim.allowed_purposes ?? [...allPurposes]);
  const [sensitive, setSensitive] = useState(claim.privacy_scope === "sensitive");
  const [busy, setBusy] = useState(false);
  const effective = sensitive ? purposes.filter((item) => item === "self") : purposes;
  async function save() {
    setBusy(true);
    try {
      const updated = await updateProfileClaimUse(claim.id, claim.entity_revision ?? claim.revision, {
        privacy_scope: sensitive ? "sensitive" : "personal",
        allowed_purposes: [...effective],
      });
      onDone(`已更新用途，新版本 ${updated.revision}`);
    } catch (cause) {
      onError(message(cause));
    } finally { setBusy(false); }
  }
  return <div className={styles.actions}>
    {allPurposes.map((use) => <label key={use}>
      <input type="checkbox" checked={effective.includes(use)} disabled={busy || (sensitive && use !== "self")}
        onChange={(event) => setPurposes((items) => event.target.checked
          ? [...items, use] : items.filter((item) => item !== use))} />
      {useTitles[use]}
    </label>)}
    <label><input type="checkbox" checked={sensitive} disabled={busy}
      onChange={(event) => setSensitive(event.target.checked)} />敏感范围（仅个人助手）</label>
    <button className={`${styles.button} ${styles.buttonSecondary}`} disabled={busy}
      onClick={() => void save()}>保存用途</button>
  </div>;
}

export function ProfileWorkspace() {
  return <Suspense fallback={<p role="status">正在读取个人档案…</p>}>
    <ProfileRoute key={usePersonalSessionRevision()} />
  </Suspense>;
}

const manualLimits: SourceLimits = {
  record: 5, claim: 8, goal: 8, decision: 8, career: 8,
};

function ManualAnalysis() {
  const available = usePersonalModelCapability();
  const calendar = usePersonalCalendar();
  const week = calendar?.data?.window.week_start;
  const [selected, setSelected] = useState<SourceChoice[]>([]);
  const [saveError, setSaveError] = useState("");
  const selection: PersonalModelSelection | null = week && selected.length ? {
    operation: "manual_analysis", week,
    record_ids: sourceIds(selected, "record"), claim_ids: sourceIds(selected, "claim"),
    claim_versions: claimVersions(selected), goal_ids: sourceIds(selected, "goal"),
    decision_ids: sourceIds(selected, "decision"),
    career_entry_ids: sourceIds(selected, "career"),
  } : null;
  if (!available) return null;
  const covered = (Object.keys(manualLimits) as SourceChoice["kind"][])
    .map((kind) => `${sourceLabels[kind]} ${sourceIds(selected, kind).length}`)
    .filter((part) => !part.endsWith(" 0"));
  return <section className={styles.card}>
    <h3>AI 个人说明书</h3>
    <p className={styles.muted}>从本人资料中选取本次范围；本地程序整理已确认事实，模型只给有依据的洞察。</p>
    <PersonalSourcePicker selected={selected} onChange={setSelected} limits={manualLimits}
      purpose="self" searchLabel="检索说明书资料" />
    <p role="status">本次覆盖范围：{covered.join("、") || "尚未选择资料"}。</p>
    {!week && <p role="status">正在读取账户周历，确定本次分析周。</p>}
    {saveError && <p role="alert" className={styles.error}>{saveError}</p>}
    <PersonalModelTask<ManualAnalysisResult> selection={selection} requireCurrentSelection
      recoveryKey="lifelens:model:manual-analysis" label="预览 AI 个人说明书资料"
      render={(task, result, finish) => <>
        <h4>AI 个人说明书草稿</h4>
        <h5>已确认事实（来自所选资料）</h5>
        <ul>{result.facts.map((item, index) => <li key={index}>
          {item.text}（来源：{item.source_id}）
        </li>)}</ul>
        <h5>洞察与假设</h5>
        <ul>{result.insights.map((item, index) => <li key={index}>
          <strong>[{item.kind}] {item.text}</strong>
          <div>依据：{item.source_ids.join("、")} · 推理：{item.rationale}</div>
          <div>不确定：{item.uncertainty}</div>
          {item.suggested_action && <div>下一步：{item.suggested_action}</div>}
        </li>)}</ul>
        <h5>待补充</h5>
        <ul>{result.unknowns.map((item, index) => <li key={index}>{item}</li>)}</ul>
        <button type="button" className={styles.button} onClick={() => {
          setSaveError("");
          void adoptModelManualAnalysis(task, result).then(() => {
            setSaveError("");
            finish();
          }, (cause: unknown) => {
            setSaveError(cause instanceof Error ? cause.message : "保存失败，请重试。");
          });
        }}>保存为报告草稿</button>
        <p className={styles.muted}>保存只生成草稿；洞察不会自动写入个人陈述。</p>
      </>} />
  </section>;
}

function ProfileRoute() {
  const params = useSearchParams();
  const claimId = params.get("claim");
  const raw = Number(params.get("revision"));
  const revision = Number.isInteger(raw) && raw > 0 ? raw : undefined;
  return <ProfileBody key={`${claimId ?? "current"}:${revision ?? 0}`}
    claimId={claimId} revision={revision} />;
}

function ProfileBody({ claimId, revision }: { claimId: string | null; revision?: number }) {
  const [claims, setClaims] = useState<ProfileClaim[]>([]);
  const [linkedClaim, setLinkedClaim] = useState<ProfileClaim | null>(null);
  const [spec, setSpec] = useState<PersonalSpec | null>(null);
  const [context, setContext] = useState<ControlledContext | null>(null);
  const [purpose, setPurpose] = useState("self");
  const [subject, setSubject] = useState(subjects[0]);
  const [text, setText] = useState("");
  const [validFrom, setValidFrom] = useState("");
  const [sensitive, setSensitive] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [category, setCategory] = useState("");
  const contextRequest = useRef<AbortController | null>(null);
  const [paging, setPaging] = useState(false);

  async function pageContext(cursor?: string) {
    contextRequest.current?.abort();
    const controller = new AbortController();
    contextRequest.current = controller;
    const { signal } = controller;
    setPaging(true);
    setError("");
    try {
      setContext(await readControlledContext(purpose, { budget: contextBudget, cursor, signal }));
    } catch (failure) {
      if (!signal.aborted) {
        if (failure instanceof ApiError && failure.status === 409) setContext(null);
        setError(message(failure));
      }
    } finally {
      if (!signal.aborted) setPaging(false);
    }
  }

  async function load() {
    const [nextClaims, nextSpec, nextContext] = await Promise.all([
      listProfileClaims(), readPersonalSpec(), readControlledContext(purpose, { budget: contextBudget }),
    ]);
    setClaims(nextClaims);
    setSpec(nextSpec);
    setContext(nextContext);
    if (claimId) setLinkedClaim(await readProfileClaim(claimId, undefined, revision).catch(() => null));
  }

  useEffect(() => {
    const controller = new AbortController();
    const { signal } = controller;
    void Promise.all([
      listProfileClaims(signal), readPersonalSpec(), readControlledContext(purpose, { budget: contextBudget, signal }),
      claimId ? readProfileClaim(claimId, signal, revision).catch(() => null) : Promise.resolve(null),
    ]).then(([nextClaims, nextSpec, nextContext, linked]) => {
      if (signal.aborted) return;
      setClaims(nextClaims);
      setSpec(nextSpec);
      setContext(nextContext);
      setLinkedClaim(linked);
    }, (failure) => {
      if (!signal.aborted) setError(message(failure));
    });
    return () => {
      controller.abort();
      contextRequest.current?.abort();
    };
  }, [purpose, claimId, revision]);

  useEffect(() => {
    if (linkedClaim) document.getElementById(`claim-${linkedClaim.id}`)?.scrollIntoView();
  }, [linkedClaim]);

  async function run(action: () => Promise<unknown>, ok: string) {
    setBusy(true);
    setError("");
    setNotice("");
    try {
      await action();
      await load();
      setNotice(ok);
    } catch (failure) {
      setError(message(failure));
    } finally {
      setBusy(false);
    }
  }

  function propose(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!text.trim()) {
      setError("请输入自述内容。");
      return;
    }
    const draft = {
      subject_key: subject,
      kind: subject === "preferences.learning_method" ? "preference"
        : subject === "reflection.note" ? "reflection" : "self_report",
      value: { text: text.trim() },
      valid_from: validFrom || null,
      date_precision: validFrom ? "day" : "unknown",
      privacy_scope: sensitive ? "sensitive" : "personal",
      source_refs: ["manual:profile"],
    };
    void run(() => createProfileClaim(draft, crypto.randomUUID()), "已保存候选陈述，等待确认。");
    setText("");
    setValidFrom("");
  }

  const groups = groupClaims(linkedClaim && !claims.some((item) => item.id === linkedClaim.id)
    ? [...claims, linkedClaim] : claims);
  const categories = [...new Set(groups.map((group) => group.key.split(".")[0]))];

  return (
    <main className="site-page">
      <SiteHeader active="profile" />
      <div className={styles.workspace}>
        <div className={styles.heading}>
          <h1>个人档案与说明书</h1>
          <span className={styles.muted}>来源可回查 · 当前与历史分开查询</span>
        </div>
        {error && <p className={styles.error}>{error}</p>}
        {notice && <p className={styles.notice}>{notice}</p>}
        <nav className={styles.actions} aria-label="相关个人档案">
          <a href="#profile-statements">自述、偏好与反思</a>
          <Link href="/workspace#dossier">教育、项目与职业履历 ↗</Link>
          <Link href="/week">本周可用时间与计划 ↗</Link>
          <Link href="/planning">目标与决策 ↗</Link>
          <Link href="/timeline">事件时间线 ↗</Link>
        </nav>

        <div className={styles.grid}>
          <section className={styles.card}>
            <h2>添加一条陈述</h2>
            <form className={styles.form} onSubmit={propose}>
              <label>
                内容类别
                <select className={styles.select} value={subject} onChange={(event) => setSubject(event.target.value)}>
                  {subjects.map((item) => <option key={item} value={item}>{subjectTitles[item]}</option>)}
                </select>
              </label>
              <label>
                自述内容
                <textarea className={styles.textarea} value={text} onChange={(event) => setText(event.target.value)} />
              </label>
              <label>
                生效日期（可留空）
                <input className={styles.input} type="date" value={validFrom} onChange={(event) => setValidFrom(event.target.value)} />
              </label>
              <label>
                <input type="checkbox" checked={sensitive} onChange={(event) => setSensitive(event.target.checked)} />
                标记为敏感内容（默认只给个人助手使用）
              </label>
              <button className={styles.button} type="submit" disabled={busy}>保存陈述</button>
            </form>
          </section>

          <section className={styles.card}>
            <h2>个人说明书</h2>
            <p className={styles.muted}>{spec ? specHighlights(spec) : "正在读取…"}</p>
            <p className={styles.muted}>
              摘要只使用你确认过的陈述；生效日期未知的当前自述会单独说明，不进入精确历史查询。
            </p>
            <label className={styles.form}>
              摘要用途
              <select className={styles.select} value={purpose} onChange={(event) => {
                setContext(null);
                setPaging(false);
                setPurpose(event.target.value);
              }}>
                <option value="self">个人助手</option>
                <option value="planning">计划</option>
                <option value="export">导出</option>
              </select>
            </label>
            {context && <>
              <p className={styles.muted}>
                给「{useTitles[purpose as keyof typeof useTitles]}」的摘要预览，已按用途与隐私规则筛选（排除 {context.excluded_count} 条）；完整记录见下方「我的陈述」。
              </p>
              <details>
                <summary>查看摘要中的 {context.claims.length} 条内容</summary>
                <ul>{context.claims.map((item) => <li key={item.id}>
                  <Link href={`/profile?claim=${item.id}#claim-${item.id}`}>{item.excerpt}</Link>
                </li>)}</ul>
              </details>
            </>}
            <div className={styles.actions}>
              <button type="button" className={styles.button} disabled={paging}
                onClick={() => void pageContext()}>刷新摘要预览</button>
              {context?.cursor && <button type="button" className={styles.button} disabled={paging}
                onClick={() => void pageContext(context.cursor!)}>下一页摘要</button>}
            </div>
            <ManualAnalysis />
          </section>
        </div>

        <section className={styles.card} id="profile-statements">
          <h2>我的陈述</h2>
          <p className={styles.muted}>确认后的陈述会进入档案与摘要；候选需要你逐条确认或撤回。</p>
          <label>筛选档案类别
            <select className={styles.select} value={category}
              onChange={(event) => setCategory(event.target.value)}>
              <option value="">全部</option>
              {categories.map((item) => <option key={item} value={item}>
                {categoryTitles[item] ?? "其他档案"}
              </option>)}
            </select>
          </label>
          {groups.length === 0 && (
            <EmptyState
              compact
              icon={UserRound}
              tone="lime"
              title="还没有已确认的陈述"
              description="档案只收录你亲自确认过的内容。可以从上方手动添加一条候选，也可以先写记录或做一次访谈，再回来逐条确认。"
              steps={[
                "写下几段有具体细节的个人记录",
                "从记录中确认哪些陈述可以作为「关于我」的事实",
                "确认后的内容会出现在这里，并可被计划与复盘引用",
              ]}
              action={<Link href="/records" className="inline-flex h-8 items-center rounded-lg bg-primary px-3.5 text-[12.5px] font-semibold text-primary-foreground">先去写记录</Link>}
              secondaryAction={<Link href="/interview" className="inline-flex h-8 items-center rounded-lg border border-border bg-secondary px-3.5 text-[12.5px] font-semibold text-ink-2">做一次访谈</Link>}
            />
          )}
          {groups.filter((group) => !category || group.key.split(".")[0] === category).map((group) => (
            <div className={styles.group} key={group.key}>
              <h3>{subjectTitles[group.key] ?? categoryTitles[group.key.split(".")[0]] ?? "其他陈述"}</h3>
              {group.items.map((claim) => (
                <div className={styles.item} key={`${claim.id}-${claim.revision}`} id={`claim-${claim.id}`}>
                  <p className={styles.itemText}>{claimText(claim)}</p>
                  <div className={styles.meta}>
                    <span>{claimStatus(claim)}</span>
                    {kindTitles[claim.kind] && <span>{kindTitles[claim.kind]}</span>}
                    <span>生效 {claim.valid_from ?? "生效日期未知"}</span>
                    <span>{claim.privacy_scope === "sensitive" ? "敏感" : "一般"}</span>
                  </div>
                  <details key={claim.entity_revision ?? claim.revision}>
                    <summary>版本与来源</summary>
                    {claim.allowed_purposes && <p>可用于 · {claim.allowed_purposes.length
                      ? claim.allowed_purposes.map((use) => useTitles[use]).join("、") : "仅在档案查看"}</p>}
                    <p>当前版本 {claim.revision} · 记录于 {timestamp.format(new Date(claim.known_from))}</p>
                    {claim.valid_to && <p>有效至 {claim.valid_to}</p>}
                    {claim.source_refs.map((ref) => {
                      if (ref.startsWith("chat-insight:")) {
                        return <p key={ref}><Link href="/insights">聊天认知与原文证据</Link></p>;
                      }
                      const recordRef = ref.match(/^record:([0-9a-fA-F-]+):(\d+)$/);
                      if (recordRef) {
                        return (
                          <p key={ref}>
                            <Link href={`/records?record=${encodeURIComponent(recordRef[1])}`} className="underline underline-offset-2">
                              个人记录 · 第 {recordRef[2]} 版
                            </Link>
                          </p>
                        );
                      }
                      if (ref.startsWith("manual:")) return <p key={ref}>手动添加</p>;
                      return <p key={ref}>{ref}</p>;
                    })}
                    {claim.approval_status === "confirmed" && <UseEditor claim={claim}
                      onDone={(note) => { setNotice(note); void load(); }}
                      onError={setError} />}
                  </details>
                  <div className={styles.actions}>
                    {claim.approval_status === "confirmed" && !claim.known_to &&
                      (claim.allowed_purposes === null || claim.allowed_purposes?.includes("self")) &&
                      <Link href={`/agent?claim=${encodeURIComponent(claim.id)}&revision=${claim.version_revision ?? claim.revision}`}>
                        用本条陈述提问
                      </Link>}
                    {claim.approval_status === "proposed" && <>
                      <button className={styles.button} disabled={busy}
                        onClick={() => void run(() => decideProfileClaim(
                          claim.id, claim.version_revision ?? claim.revision, "confirm", claim.entity_revision,
                        ), "已确认陈述。")}>
                        确认
                      </button>
                      <button className={`${styles.button} ${styles.buttonSecondary}`} disabled={busy}
                        onClick={() => void run(() => decideProfileClaim(
                          claim.id, claim.version_revision ?? claim.revision, "reject", claim.entity_revision,
                        ), "已拒绝候选。")}>
                        拒绝
                      </button>
                    </>}
                    <button className={`${styles.button} ${styles.buttonSecondary}`} disabled={busy}
                      onClick={() => {
                        if (window.confirm("撤回这条陈述及其历史版本和关联导出？")) {
                          void run(() => deleteProfileClaim(
                            claim.id, claim.entity_revision ?? claim.revision,
                          ), "陈述已撤回。");
                        }
                      }}>
                      撤回这条陈述
                    </button>
                  </div>
                </div>
              ))}
            </div>
          ))}
        </section>
        {context && <p className={styles.muted}>
          来源清单 {Array.isArray(context.manifest.source_refs) ? context.manifest.source_refs.length : 0} 项 · 只记录来源引用，不复制原文
        </p>}
      </div>
    </main>
  );
}
