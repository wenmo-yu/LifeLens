"use client";

import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { SiteHeader } from "@/components/site-chrome";
import {
  ApiError, adoptModelManualAnalysis, createProfileClaim, decideProfileClaim, deleteProfileClaim,
  listProfileClaims, readControlledContext, readPersonalSpec, readProfileClaim, updateProfileClaimUse,
  type ControlledContext, type ManualAnalysisResult, type PersonalSpec, type ProfileClaim,
} from "@/lib/api";
import { PersonalModelTask, usePersonalModelCapability } from "@/components/personal-model-task";
import { claimStatus, claimText, groupClaims, specHighlights } from "@/lib/profile-s2";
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
const useTitles = { self: "个人助手", planning: "AI 规划", export: "选择性上下文包" };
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

function ManualAnalysis({ claims }: { claims: ProfileClaim[] }) {
  const available = usePersonalModelCapability();
  const selection = {
    operation: "manual_analysis" as const,
    week: new Date().toISOString().slice(0, 10),
    claim_ids: claims.filter((item) => item.approval_status === "confirmed" && !item.known_to)
      .map((item) => item.id),
    claim_versions: Object.fromEntries(claims
      .filter((item) => item.approval_status === "confirmed" && !item.known_to)
      .map((item) => [item.id, item.version_revision ?? item.revision])),
  };
  if (!available || selection.claim_ids.length === 0) return null;
  return <PersonalModelTask<ManualAnalysisResult> key={selection.claim_ids.join(",")}
    selection={selection} label="预览 AI 个人说明书资料" render={(task, result, finish) => <>
      <h3>AI 个人说明书草稿</h3>
      <h4>已确认事实</h4>
      <ul>{result.facts.map((item, index) => <li key={index}>{item}</li>)}</ul>
      <h4>洞察与假设</h4>
      <ul>{result.insights.map((item, index) => <li key={index}>
        <strong>[{item.kind}] {item.text}</strong>
        <div>依据：{item.source_ids.join("、") || "未指定"} · 推理：{item.rationale}</div>
        <div>不确定：{item.uncertainty}</div>
        {item.suggested_action && <div>下一步：{item.suggested_action}</div>}
      </li>)}</ul>
      <h4>待补充</h4>
      <ul>{result.unknowns.map((item, index) => <li key={index}>{item}</li>)}</ul>
      <button type="button" className={styles.button} onClick={() => {
        void adoptModelManualAnalysis(task, result).then(() => finish()).catch(() => undefined);
      }}>保存为产物草稿</button>
      <p className={styles.muted}>保存只生成草稿；洞察不会自动写入个人陈述。</p>
    </>} />;
}

function ProfileRoute() {
  const claimId = useSearchParams().get("claim");
  return <ProfileBody key={claimId ?? "current"} claimId={claimId} />;
}

function ProfileBody({ claimId }: { claimId: string | null }) {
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
    if (claimId) setLinkedClaim(await readProfileClaim(claimId).catch(() => null));
  }

  useEffect(() => {
    const controller = new AbortController();
    const { signal } = controller;
    void Promise.all([
      listProfileClaims(signal), readPersonalSpec(), readControlledContext(purpose, { budget: contextBudget, signal }),
      claimId ? readProfileClaim(claimId, signal).catch(() => null) : Promise.resolve(null),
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
  }, [purpose, claimId]);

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
          <Link href="/week">时间约束与周容量 ↗</Link>
          <Link href="/planning">目标与决策 ↗</Link>
          <Link href="/timeline">事件时间线 ↗</Link>
        </nav>

        <div className={styles.grid}>
          <section className={styles.card}>
            <h2>添加陈述候选</h2>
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
                标记为敏感内容（默认不进入规划上下文）
              </label>
              <button className={styles.button} type="submit" disabled={busy}>保存候选</button>
            </form>
          </section>

          <section className={styles.card}>
            <h2>个人说明书</h2>
            <p className={styles.muted}>{spec ? specHighlights(spec) : "正在读取…"}</p>
            <p className={styles.muted}>
              已确认内容只使用已审核陈述；起始日期未知的当前自述单独列出，不进入精确历史查询。
            </p>
            <label className={styles.form}>
              受控上下文用途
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
              <p className={styles.muted}>本页 {context.claims.length} 条 · 排除 {context.excluded_count} 条</p>
              <ul>{context.claims.map((item) => <li key={item.id}>
                <Link href={`/profile?claim=${item.id}#claim-${item.id}`}>{item.excerpt}</Link>
              </li>)}</ul>
            </>}
            <div className={styles.actions}>
              <button type="button" className={styles.button} disabled={paging}
                onClick={() => void pageContext()}>重新读取第一页</button>
              {context?.cursor && <button type="button" className={styles.button} disabled={paging}
                onClick={() => void pageContext(context.cursor!)}>下一页上下文</button>}
            </div>
            <ManualAnalysis claims={claims} />
          </section>
        </div>

        <section className={styles.card} id="profile-statements">
          <h2>时序陈述与待审候选</h2>
          <label>筛选档案类别
            <select className={styles.select} value={category}
              onChange={(event) => setCategory(event.target.value)}>
              <option value="">全部</option>
              {categories.map((item) => <option key={item} value={item}>
                {categoryTitles[item] ?? "其他档案"}
              </option>)}
            </select>
          </label>
          {groups.length === 0 && <p className={styles.muted}>还没有陈述。导入资料或手动添加一条候选。</p>}
          {groups.filter((group) => !category || group.key.split(".")[0] === category).map((group) => (
            <div className={styles.group} key={group.key}>
              <h3>{subjectTitles[group.key] ?? categoryTitles[group.key.split(".")[0]] ?? "其他陈述"}</h3>
              {group.items.map((claim) => (
                <div className={styles.item} key={`${claim.id}-${claim.revision}`} id={`claim-${claim.id}`}>
                  <p className={styles.itemText}>{claimText(claim)}</p>
                  <div className={styles.meta}>
                    <span>{claimStatus(claim)}</span>
                    {kindTitles[claim.kind] && <span>{kindTitles[claim.kind]}</span>}
                    <span>生效 {claim.valid_from ?? "起始未知"}</span>
                    <span>{claim.privacy_scope === "sensitive" ? "敏感" : "一般"}</span>
                  </div>
                  <details key={claim.entity_revision ?? claim.revision}>
                    <summary>版本与来源</summary>
                    {claim.allowed_purposes && <p>允许用途 · {claim.allowed_purposes.length
                      ? claim.allowed_purposes.map((use) => useTitles[use]).join("、") : "仅在档案查看"}</p>}
                    <p>{group.key} · 版本 {claim.revision} · 记录于 {timestamp.format(new Date(claim.known_from))}</p>
                    {claim.valid_to && <p>有效至 {claim.valid_to}</p>}
                    {claim.source_refs.map((ref) => <p key={ref}>{ref}</p>)}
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
                        if (window.confirm("撤回该陈述及其所有有效区间和关联产物？")) {
                          void run(() => deleteProfileClaim(
                            claim.id, claim.entity_revision ?? claim.revision,
                          ), "陈述已撤回。");
                        }
                      }}>
                      撤回整条陈述
                    </button>
                  </div>
                </div>
              ))}
            </div>
          ))}
        </section>
        {context && <p className={styles.muted}>
          {context.manifest.policy_version as string} · 来源清单 {Array.isArray(context.manifest.source_refs) ? context.manifest.source_refs.length : 0} 项（内容不复制到上下文清单）
        </p>}
      </div>
    </main>
  );
}
