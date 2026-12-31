import { readRunEvents } from "./run-events";
import {
  desktopAvailable, desktopServer, desktopSessionToken, LOCAL_DESKTOP_API, normalizeDesktopServer,
  selectDesktopServer,
} from "./desktop";

import { resetWorkspaceRequests, workspaceRequestSignal } from "./workspace-scope";

const API_URL = process.env.NEXT_PUBLIC_API_URL ?? "http://localhost:8100/api/v1";
export const SESSION_CHANGE = "lifelens-session-change";
export { resetWorkspaceRequests, workspaceRequestSignal } from "./workspace-scope";

export function personalApiTarget(): { remote: boolean; label: string } {
  if (typeof window === "undefined") return { remote: false, label: "本地工作区" };
  const server = desktopServer();
  const remote = Boolean(server && !/^http:\/\/(127\.0\.0\.1|localhost)(:\d+)?/.test(server));
  return { remote, label: server || "本地工作区" };
}
const SESSION_STORAGE_KEY = "lifelens_access_token";

export class ApiError extends Error {
  status: number;
  submissionRejected: boolean;

  constructor(status: number, message: string, submissionRejected = false) {
    super(message);
    this.status = status;
    this.submissionRejected = submissionRejected;
  }
}

export type ProfileItem = {
  id: string;
  user_id?: string;
  category: string;
  name: string;
  level: number;
  confidence: number;
  evidence_ids: string[];
  details?: Record<string, unknown>;
  updated_at?: string;
};

export type Profile = {
  user_id: string;
  items: ProfileItem[];
  count: number;
  freshness?: {
    status: "needs_evidence" | "needs_build" | "legacy_unknown" | "stale" | "current";
    evidence_revision: number;
    profile_revision: number;
    built_from_evidence_revision: number | null;
  };
};

export type ProfileProposal = {
  id: string;
  user_id: string;
  message: string;
  changes: Array<{
    action: "upsert" | "remove";
    category: string;
    name: string;
    level: number;
    confidence: number;
  }>;
  status: "pending" | "approved" | "rejected";
  created_at: string;
  resolved_at: string | null;
};

export type Match = {
  id?: string;
  name: string;
  priority: "required" | "preferred";
  status: "strong" | "partial" | "gap" | "unknown";
  assessment_source?: "user_confirmed";
  alternative_group?: string;
  unresolved_group?: boolean;
  conflicting_evidence_ids?: string[];
  raw_quote?: string;
  confidence?: number;
  evidence_ids: string[];
};

export type JobSelfAssessment = {
  confirmed_gaps: string[];
  education: "" | "associate" | "bachelor" | "master" | "doctorate" | null;
};

export type JobAnalysis = {
  id: string;
  user_id: string;
  title: string;
  jd_text: string;
  score: number;
  score_applicable?: boolean | null;
  skill_match_score?: number | null;
  matches: Match[];
  gaps: Match[];
  learning_path: Array<{
    stage: number;
    skill: string;
    weeks: number;
    start_week?: number;
    estimated_hours?: number;
    current_level?: number;
    goal: string;
    deliverables: string[];
    source_evidence_ids?: string[];
  }>;
  report: {
    summary: string;
    recommendation: string;
    claim_policy: string;
    required_gap_count?: number;
    required_unknown_count?: number;
    weekly_hours?: number;
    self_assessment?: JobSelfAssessment;
    unresolved_required?: boolean;
    unplanned_gaps?: string[];
    group_results?: Array<Pick<Match, "priority" | "status"> & { id: string; scorable: boolean }>;
    match_coverage?: {
      assessed_groups: number;
      total_skill_groups: number;
      coverage: number | null;
      qualification_checks: Array<{
        requirement_id: string; name: string; status: "unknown" | "met" | "not_met";
        priority?: "required" | "preferred";
      }>;
    };
  };
};

export type CareerReport = {
  id: string;
  user_id: string;
  job_analysis_id: string;
  version: number;
  title: string;
  content: {
    executive_summary: string;
    interview_pitch: string;
    claim_policy: string;
    core_capabilities: Array<{
      name: string;
      category: string;
      level: number;
      confidence: number;
      evidence_ids: string[];
    }>;
    evidence_catalog: Array<{ id: string; source_type: string; source_name: string }>;
    career_direction: { primary_role: string; match_score: number | null; recommendation: string };
    job_matching: Match[];
    skill_gaps: Match[];
    learning_path: JobAnalysis["learning_path"];
    action_plan: string[];
    user_note?: string;
    self_exploration?: Array<{ instrument: string; version: string; scores: Record<string, unknown> }>;
    referenced_evidence_ids: string[];
  };
  markdown: string;
  model_diagnostics: { provider: string; model: string; fallback: boolean; reason?: string };
  is_stale: boolean;
  created_at: string;
};

export type KnowledgeMode = "rag" | "wiki" | "hybrid";

export type WikiPage = {
  id: string;
  slug: string;
  title: string;
  content: string;
  version: number;
  chunk_refs: string[];
};

export type EvidenceItem = {
  id: string;
  user_id?: string;
  source_type: string;
  source_name: string;
  content: string;
  content_type?: string;
  chunk_index?: number;
  source_metadata?: Record<string, unknown>;
  created_at?: string;
};

export type EvidenceBatch = {
  items: EvidenceItem[];
  count: number;
  parse_status?: string | null;
  source_document_id?: string | null;
  readable_count?: number;
  ocr_pending_count?: number;
  duplicate_count?: number;
  warnings?: string[];
};

export type ChatResult = {
  thread_id: string;
  intent: string;
  answer: string;
  evidence: Array<{
    source_kind?: "rag";
    evidence_id: string;
    score: number;
    source_name: string;
    content: string;
    rerank_score: number;
    retrieval_method: string;
  } | {
    source_kind: "wiki";
    page_id: string;
    slug: string;
    title: string;
    content: string;
    chunk_refs: string[];
  }>;
  retrieval: {
    mode?: KnowledgeMode;
    backend?: string;
    fusion?: string;
    knowledge_fusion?: string;
    reranker?: string;
    fallback?: boolean;
    reason?: string;
  };
  model: { provider: string; model: string; fallback: boolean; reason?: string };
  messages: Array<{ role: string; content: string; intent?: string | null; created_at?: string | null }>;
};

export type EvaluationRun = {
  id: string;
  dataset_name: string;
  profile_extraction_f1: number;
  evidence_recall_at_k: number;
  supported_claim_rate: number;
  requirement_matching_f1: number;
  metrics: { case_count: number; query_count: number; claim_count: number; recall_k: number };
  details: {
    regression?: {
      status: "passed" | "failed";
      minimums: Record<string, number>;
      failures: RegressionFailure[];
    };
  };
  created_at: string;
};

export type RegressionFailure = {
  metric: string;
  actual: number;
  minimum: number;
  delta: number;
};

export type RegressionResult = {
  status: "passed" | "failed";
  run: EvaluationRun;
  minimums: Record<string, number>;
  failures: RegressionFailure[];
};

export type ObservabilitySummary = {
  scope: "process_recent";
  window_size: number;
  request_count: number;
  success_rate: number;
  average_latency_ms: number;
  p95_latency_ms: number;
  prompt_tokens: number;
  completion_tokens: number;
  estimated_cost_usd: number;
  pricing_status?: "configured" | "unknown" | "partial";
  status_counts: Record<string, number>;
  providers: Record<string, number>;
};

export type AccessTokenCreated = {
  id: string;
  user_id: string;
  name: string;
  scopes: string[];
  token: string;
  created_at: string;
};

export type AuditEvent = {
  id: string;
  action: string;
  resource_type: string;
  resource_id: string | null;
  details: Record<string, unknown>;
  created_at: string;
};

export type AccountDeletionResult = {
  deleted: boolean;
  receipt_id: string;
  deleted_counts: Record<string, number>;
  vector_result: Record<string, unknown>;
  checkpoint_result: { status: string; deleted: number };
  cleanup_status: "pending" | "completed" | "failed" | "unknown";
  created_at: string;
};

function accessTokenKey(server = desktopServer()) {
  return server ? SESSION_STORAGE_KEY + ":" + server : SESSION_STORAGE_KEY;
}

function accessToken(key = accessTokenKey()) {
  return typeof window === "undefined" ? null : window.sessionStorage.getItem(key);
}

export async function connectDesktopServer(address: string, token: string): Promise<WorkspaceSession> {
  if (!desktopAvailable()) throw new Error("请在桌面客户端中切换连接。");
  const server = normalizeDesktopServer(address);
  const response = await fetch(server + "/auth/me", {
    headers: { Authorization: "Bearer " + token },
    redirect: "error", credentials: "omit", cache: "no-store",
    signal: AbortSignal.timeout(10_000),
  });
  if (!response.ok) throw await responseError(response);
  const session = await response.json() as WorkspaceSession;
  if (!session.user_id || !["optional", "required"].includes(session.mode)) {
    throw new Error("服务器未确认此令牌对应的工作区身份。");
  }
  window.sessionStorage.setItem(accessTokenKey(server), token);
  selectDesktopServer(server);
  clearPersonalSourceCache();
  resetWorkspaceRequests();
  return session;
}

export function selectLocalDesktopServer() {
  selectDesktopServer(null);
  clearPersonalSourceCache();
  resetWorkspaceRequests();
}

export type WorkspaceSession = {
  mode: "disabled" | "optional" | "required";
  user_id: string | null;
  scopes: string[];
  can_operate: boolean;
  registration_enabled: boolean;
};

export function getWorkspaceSession(signal?: AbortSignal) {
  return request<WorkspaceSession>("/auth/me", { signal });
}

export type RunRequest =
  | { operation: "job_analysis"; input: {
    title: string; jd_text: string; weekly_hours: number; self_assessment?: JobSelfAssessment;
  } }
  | { operation: "report"; input: { job_analysis_id: string; assessment_result_ids?: string[] } }
  | { operation: "wiki_compile"; input: {
      slug: string; title: string; evidence_ids: string[]; base_version?: number;
    }; requires_confirmation?: boolean };

export type RunStatus = "queued" | "running" | "waiting_confirmation" |
  "succeeded" | "failed" | "cancelled" | "interrupted";

export type BackgroundRun = {
  id: string;
  user_id: string;
  cancel_outcome?: "cancelled" | "already_cancelled" | "already_terminal";
  operation: RunRequest["operation"] | "file_import" | "media_import" | "agent_turn";
  session_id?: string | null;
  status: RunStatus;
  confirmation: string;
  attempts: number;
  event_seq: number;
  error_code: string | null;
  result: null | {
    job_analysis_id?: string;
    report_id?: string;
    wiki_slug?: string;
    count?: number;
    parse_status?: string;
    source_document_id?: string;
    readable_count?: number;
    ocr_pending_count?: number;
    duplicate_count?: number;
    warnings?: string[];
    evidence_ids?: string[];
    version?: number;
    saved_outputs?: Array<{ id: string; kind: "analysis" | "report" | "proposal"; title: string }>;
  };
  created_at: string;
};

export type RunEvent = {
  run_id: string;
  seq: number;
  generation: number;
  event_type: string;
  data: {
    step?: string;
    reason?: string;
    attempt?: number;
    citation_count?: number;
    duration_ms?: number;
    error_type?: string;
    fallback?: boolean;
    block_count?: number;
    text?: string;
    turn?: number;
    tool?: string;
    team_id?: string;
  };
};

export const terminalRun = (status: RunStatus) =>
  status === "succeeded" || status === "failed" || status === "cancelled";

const runQuery = (userId: string) => new URLSearchParams({ user_id: userId }).toString();
const runPath = (userId: string, id: string, suffix = "") =>
  `/runs/${encodeURIComponent(id)}${suffix}?${runQuery(userId)}`;

export function createRun(userId: string, payload: RunRequest, key: string) {
  return request<BackgroundRun>("/runs", {
    method: "POST",
    headers: { "Idempotency-Key": key },
    body: JSON.stringify({ user_id: userId, ...payload }),
  });
}

export function createUploadRun(userId: string, file: File, media: boolean, key: string) {
  const form = new FormData();
  form.append("user_id", userId);
  form.append("upload", file);
  form.append("media", String(media));
  return upload<BackgroundRun>("/runs/uploads", form, { "Idempotency-Key": key });
}

export function listRuns(userId: string, signal?: AbortSignal, sessionId?: string) {
  const query = new URLSearchParams({ user_id: userId });
  if (sessionId) query.set("session_id", sessionId);
  return request<BackgroundRun[]>("/runs?" + query, { signal });
}

export function getRun(userId: string, id: string, signal?: AbortSignal) {
  return request<BackgroundRun>(runPath(userId, id), { signal });
}

export function cancelRun(userId: string, id: string) {
  return request<BackgroundRun>(runPath(userId, id, "/cancel"), { method: "POST" });
}

export function decideRun(userId: string, id: string, approve: boolean) {
  return request<BackgroundRun>(runPath(userId, id, "/decision"), {
    method: "POST", body: JSON.stringify({ approve }),
  });
}

export async function streamRun(
  userId: string, id: string, after: number,
  signal: AbortSignal, onEvent: (event: RunEvent) => void,
) {
  const response = await scopedFetch(runPath(userId, id, "/stream"), {
    headers: {
      Accept: "text/event-stream", "Last-Event-ID": String(after),
    },
    signal, cache: "no-store",
  });
  if (!response.ok) throw await responseError(response);
  if (!response.body) throw new Error("任务进度响应缺少事件流。");
  await readRunEvents(response.body, (event) => onEvent(event as RunEvent));
}

export function getJobAnalysis(id: string) {
  return request<JobAnalysis>(`/jobs/${encodeURIComponent(id)}`);
}

export function getCareerReport(id: string) {
  return request<CareerReport>(`/reports/${encodeURIComponent(id)}`);
}

export function setAccessToken(token: string) {
  window.sessionStorage.setItem(accessTokenKey(), token);
  clearPersonalSourceCache();
  resetWorkspaceRequests();
  window.dispatchEvent(new Event(SESSION_CHANGE));
}

export function clearAccessToken() {
  window.sessionStorage.removeItem(accessTokenKey());
  clearPersonalSourceCache();
  resetWorkspaceRequests();
  window.dispatchEvent(new Event(SESSION_CHANGE));
}

function compactHash(value: string) {
  let hash = 2166136261;
  for (let index = 0; index < value.length; index += 1) {
    hash ^= value.charCodeAt(index);
    hash = Math.imul(hash, 16777619);
  }
  return (hash >>> 0).toString(36);
}

/** 选材缓存按当前工作区与令牌隔离，不保存任何私密正文。 */
export function personalSourceScope() {
  return compactHash(`${desktopServer() ?? "web"}:${accessToken() ?? ""}`);
}

export function clearPersonalSourceCache() {
  if (typeof window === "undefined") return;
  for (const key of Object.keys(window.sessionStorage)) {
    if (key.startsWith("lifelens:pick:")) window.sessionStorage.removeItem(key);
  }
}

async function scopedFetch(path: string, init: RequestInit = {}) {
  const scope = workspaceRequestSignal();
  const server = desktopServer();
  const base = server ?? API_URL;
  const key = accessTokenKey(server);
  const localToken = base === LOCAL_DESKTOP_API ? await desktopSessionToken() : null;
  const token = localToken ?? accessToken(key);
  const headers = new Headers(init.headers);
  if (token) headers.set("Authorization", `Bearer ${token}`);
  scope.throwIfAborted();
  const response = await fetch(base + path, {
    ...init, headers, signal: init.signal ? AbortSignal.any([scope, init.signal]) : scope,
    cache: "no-store",
    ...(server || localToken ? { redirect: "error", credentials: "omit" } : {}),
  });
  scope.throwIfAborted();
  if (response.status === 401 && localToken) {
    throw new ApiError(401, "本机凭证已失效，请退出桌面客户端后重新打开。");
  }
  if (response.status === 401 && token && token === accessToken(key)) {
    clearAccessToken();
    throw new ApiError(401, "会话已失效，请重新连接。");
  }
  return response;
}

async function responseError(response: Response) {
  const payload = await response.json().catch(() => null);
  const message = typeof payload?.detail === "string" ? payload.detail
    : response.status === 403 ? "当前身份没有权限执行此操作。"
    : response.status === 422 ? "输入未通过校验，请检查后重试。"
    : `请求失败（HTTP ${response.status}）。`;
  return new ApiError(
    response.status, message, response.headers.get("X-Submission-Outcome") === "rejected",
  );
}

export async function getPersonalWorkspaceSession(signal?: AbortSignal) {
  return (await personalWorkspaceFetch("/auth/me", { signal })).json() as Promise<WorkspaceSession>;
}

function localPersonalFetch(path: string, init: RequestInit = {}) {
  return personalWorkspaceFetch("/personal" + path, init);
}

async function personalWorkspaceFetch(path: string, init: RequestInit): Promise<Response> {
  const scope = workspaceRequestSignal();
  const headers = new Headers(init.headers);
  if (init.body && !(init.body instanceof FormData) && !headers.has("Content-Type")) {
    headers.set("Content-Type", "application/json");
  }
  const localToken = await desktopSessionToken();
  scope.throwIfAborted();
  if (localToken) {
    headers.set("Authorization", "Bearer " + localToken);
    const response = await fetch(LOCAL_DESKTOP_API + path, {
      ...init, headers, signal: init.signal ? AbortSignal.any([scope, init.signal]) : scope,
      credentials: "omit", redirect: "error", cache: "no-store",
    });
    scope.throwIfAborted();
    if (response.status === 401) throw new ApiError(401, "本机凭证已失效，请重新打开桌面客户端。");
    if (!response.ok) throw await responseError(response);
    return response;
  }
  const response = await scopedFetch(path, { ...init, headers });
  if (!response.ok) throw await responseError(response);
  return response;
}

type PersonalRecordInput = { body: string; event_date: string | null; source_note?: string | null };
type PersonalRecordSelection = { id: string; revision: number };
export type PersonalRecord = PersonalRecordInput & PersonalRecordSelection & { recorded_at: string };

export async function listPersonalRecords(offset: number, limit: number, signal?: AbortSignal) {
  return (await localPersonalFetch("/records?offset=" + offset + "&limit=" + limit, { signal }))
    .json() as Promise<PersonalRecord[]>;
}

export async function readPersonalRecord(id: string, revision?: number, signal?: AbortSignal) {
  return (await localPersonalFetch("/records/" + encodeURIComponent(id)
    + (revision === undefined ? "" : "?revision=" + revision), { signal }))
    .json() as Promise<PersonalRecord>;
}

export async function createPersonalRecord(input: PersonalRecordInput, key: string) {
  return (await localPersonalFetch("/records", {
    method: "POST", headers: { "Idempotency-Key": key }, body: JSON.stringify(input),
  })).json() as Promise<PersonalRecord>;
}

export async function editPersonalRecord(
  id: string, input: PersonalRecordInput & { revision: number; correction?: boolean },
) {
  return (await localPersonalFetch("/records/" + encodeURIComponent(id), {
    method: "PUT", body: JSON.stringify(input),
  })).json() as Promise<PersonalRecord>;
}

export async function deletePersonalRecord(id: string, revision: number) {
  await localPersonalFetch("/records/" + encodeURIComponent(id) + "?revision=" + revision, { method: "DELETE" });
}

export async function downloadPersonalRecords(items: PersonalRecordSelection[], format: "json" | "md") {
  return (await localPersonalFetch("/records/export", { method: "POST", body: JSON.stringify({ items, format }) })).blob();
}

export type ClaimPurpose = "self" | "planning" | "export";

export type ProfileClaim = {
  id: string;
  revision: number;
  entity_revision?: number;
  version_revision?: number;
  subject_key: string;
  kind: string;
  value: Record<string, unknown>;
  valid_from: string | null;
  valid_to: string | null;
  date_precision: string;
  known_from: string;
  known_to: string | null;
  approval_status: string;
  privacy_scope: string;
  allowed_purposes?: ClaimPurpose[] | null;
  source_refs: string[];
  excerpt: string;
};

export type ProfileDraft = {
  subject_key: string;
  kind: string;
  value: Record<string, unknown>;
  valid_from?: string | null;
  valid_to?: string | null;
  date_precision?: string;
  privacy_scope?: string;
  source_refs?: string[];
};

export type PersonalSpec = {
  generated_at: string;
  confirmed: ProfileClaim[];
  unknown_start: ProfileClaim[];
  source_count: number;
};

export type ControlledContext = {
  purpose: string;
  valid_at: string;
  known_at: string;
  policy_version: string;
  claims: ProfileClaim[];
  excluded_count: number;
  cursor?: string | null;
  manifest: Record<string, unknown>;
};

export type ImportPreview = {
  filename: string;
  format: string;
  source_hash: string;
  conversation_count: number;
  message_count: number;
  user_count: number;
  first_at: string | null;
  last_at: string | null;
  roles: string[];
  branches: string[];
  unsupported: string[];
  messages: Array<{
    message_id: string | null; parent_id: string | null; role: string;
    branch: string; occurred_at: string | null; excerpt: string; primary_branch: boolean;
  }>;
};

export type ImportBatch = {
  id: string;
  filename: string;
  source_format: string;
  source_hash: string;
  summary: Record<string, unknown>;
  created_at: string;
  deleted_at: string | null;
};

export type ImportResult = {
  batch: ImportBatch;
  saved_messages: number;
  duplicate_messages: number;
  proposals_created: number;
  proposal_ids: string[];
};

export async function listProfileClaims(signal?: AbortSignal) {
  return (await localPersonalFetch("/profile/claims", { signal })).json() as Promise<ProfileClaim[]>;
}

export async function readProfileClaim(id: string, signal?: AbortSignal, revision?: number) {
  const version = revision === undefined ? "" : `?revision=${revision}`;
  return (await localPersonalFetch(`/profile/claims/${encodeURIComponent(id)}${version}`, { signal })).json() as Promise<ProfileClaim>;
}

export type PersonalSourceCandidate = {
  source_type: "record" | "claim" | "goal" | "decision" | "career";
  id: string;
  revision: number;
  time_basis: string;
  valid_at: string | null;
  valid_to?: string | null;
  known_at: string | null;
  purpose: string;
  privacy_scope: string;
  source_excerpt: string;
  label: string;
};

export type PersonalAgentSelection = {
  purpose: ClaimPurpose;
  record_ids?: string[]; claim_ids?: string[]; goal_ids?: string[];
  claim_versions?: Record<string, number>;
  decision_ids?: string[]; career_entry_ids?: string[]; ledger_week?: string;
  budget?: number;
};

export type CandidateScope = {
  label?: string | null;
  valid_from?: string | null;
  valid_to?: string | null;
  known_at?: string | null;
  time_basis?: string | null;
  purpose: string;
  privacy_scope: string | null;
};

export type RecallSearchScope = {
  mode: string;
  is_semantic_search: boolean;
  source_types: string[];
  page_size: number;
  max_pool: number;
  pages_scanned: number;
  scanned: number;
  available_total: number;
  truncated: boolean;
  deduplicated: number;
  returned: number;
  limit: number;
  date_scope: string;
  excludes_pending_review: boolean;
  note: string;
};

export type AssistantCandidate = {
  source_type: PersonalSourceCandidate["source_type"];
  id: string;
  revision: number | null;
  version: string | null;
  label: string;
  statement: string;
  source_refs: string[];
  purpose: string;
  privacy_scope: string;
  includes_body: boolean;
  counter_evidence: boolean;
  score: number;
  why: string[];
  valid_from?: string | null;
  valid_to?: string | null;
  scope?: CandidateScope;
  duplicate_group?: string[];
};

export function recommendAgentSources(
  query: string, signal?: AbortSignal, topicKey?: string,
) {
  const params = new URLSearchParams({ query, limit: "12" });
  if (topicKey) params.set("topic_key", topicKey);
  return localPersonalFetch(`/sources/recommend?${params}`, { signal })
    .then((response) => response.json()) as Promise<{
      is_semantic_synthesis: boolean;
      candidates: AssistantCandidate[];
      total: number;
      search_scope: RecallSearchScope;
      suggested_selection: PersonalAgentSelection;
    }>;
}

export async function searchPersonalSources(
  query: string, offset: number, limit: number, signal?: AbortSignal,
  filters?: { purpose: ClaimPurpose; types?: PersonalSourceCandidate["source_type"][];
    since?: string; until?: string; ids?: string[] },
) {
  const params = new URLSearchParams({
    query, purpose: filters?.purpose ?? "self", offset: String(offset), limit: String(limit),
  });
  filters?.types?.forEach((type) => params.append("source_types", type));
  filters?.ids?.forEach((id) => params.append("ids", id));
  if (filters?.since) params.set("since", filters.since);
  if (filters?.until) params.set("until", filters.until);
  return (await localPersonalFetch(`/sources/search?${params}`, { signal })).json() as Promise<{
    items: PersonalSourceCandidate[]; total: number; offset: number;
  }>;
}

export async function previewAgentSources(selection: PersonalAgentSelection, signal?: AbortSignal) {
  const response = await localPersonalFetch("/sources/agent-preview", {
    method: "POST", signal, body: JSON.stringify(selection),
  });
  return response.json() as Promise<{
    fingerprint: string; snapshot: Record<string, unknown>;
    target: { provider: string; model: string | null; endpoint: string | null };
    manifest: {
      version: string; refs: { kind: string; id: string; version: string | null }[];
      budget: number; snapshot_digest: string; purpose: string;
    };
  }>;
}

export type PendingSource = {
  kind: "record" | "goal" | "decision" | "career";
  id: string; token: string; interview_ids: string[];
};

export async function listPendingSources(signal?: AbortSignal) {
  return (await localPersonalFetch("/sources/pending-review", { signal })).json() as Promise<PendingSource[]>;
}

export async function confirmPendingSource(source: PendingSource, revision: number) {
  await localPersonalFetch(`/sources/pending-review/${source.kind}/${encodeURIComponent(source.id)}`, {
    method: "POST", body: JSON.stringify({ token: source.token, revision }),
  });
}

export function createProfileClaim(input: ProfileDraft, key: string) {
  return localPersonalFetch("/profile/claims", {
    method: "POST", headers: { "Idempotency-Key": key }, body: JSON.stringify(input),
  }).then((response) => response.json() as Promise<ProfileClaim>);
}

export function decideProfileClaim(id: string, revision: number, decision: "confirm" | "reject", entityRevision?: number) {
  return localPersonalFetch(`/profile/claims/${encodeURIComponent(id)}/decision`, {
    method: "POST", body: JSON.stringify({ revision, decision, entity_revision: entityRevision }),
  }).then((response) => response.json() as Promise<ProfileClaim>);
}

export function updateProfileClaimUse(
  id: string, revision: number, use: {
    privacy_scope: "personal" | "sensitive"; allowed_purposes: string[];
  },
) {
  return localPersonalFetch(`/profile/claims/${encodeURIComponent(id)}/use`, {
    method: "PATCH", body: JSON.stringify({ revision, ...use }),
  }).then((response) => response.json() as Promise<ProfileClaim>);
}

export async function deleteProfileClaim(id: string, revision: number) {
  await localPersonalFetch(`/profile/claims/${encodeURIComponent(id)}?revision=${revision}`, {
    method: "DELETE",
  });
}

export function readPersonalSpec() {
  return localPersonalFetch("/profile/spec").then((response) => response.json() as Promise<PersonalSpec>);
}

export function readControlledContext(purpose: string, options?: {
  budget?: number; cursor?: string; signal?: AbortSignal;
}) {
  const params = new URLSearchParams({ purpose });
  if (options?.budget !== undefined) params.set("budget_chars", String(options.budget));
  if (options?.cursor) params.set("cursor", options.cursor);
  return localPersonalFetch(`/profile/context?${params}`, { signal: options?.signal })
    .then((response) => response.json() as Promise<ControlledContext>);
}

export function previewPersonalImport(input: {
  filename: string; content: string; encoding?: "text" | "base64";
}) {
  return localPersonalFetch("/imports/preview", {
    method: "POST", body: JSON.stringify(input),
  }).then((response) => response.json() as Promise<ImportPreview>);
}

export function commitPersonalImport(input: {
  filename: string; content: string; encoding?: "text" | "base64"; create_proposals?: boolean;
}, key: string) {
  return localPersonalFetch("/imports", {
    method: "POST", headers: { "Idempotency-Key": key }, body: JSON.stringify(input),
  }).then((response) => response.json() as Promise<ImportResult>);
}

export function listPersonalImports() {
  return localPersonalFetch("/imports").then((response) => response.json() as Promise<ImportBatch[]>);
}

export async function deletePersonalImport(id: string) {
  await localPersonalFetch(`/imports/${encodeURIComponent(id)}`, { method: "DELETE" });
}

export type WeekAction = {
  id: string; title: string; planned_minutes: number;
  actual_minutes: number; unknown_entries: number; completed: boolean;
};

export type WeekPlan = {
  week_start: string; week_end: string; revision: number; time_zone: string | null;
  capacity_minutes: number | null; goal: string | null; day_minutes: Record<string, number>;
  source_record: PersonalRecordSelection | null;
  actions: WeekAction[];
  logs: Array<{ revision: number; action_id: string; occurred_on: string;
    actual_minutes: number | null; completed: boolean; outcome: string }>;
  history: Array<{ revision: number; known_at: string; capacity_minutes: number; goal: string }>;
  spent_minutes: number; reserved_minutes: number; available_minutes: number | null;
  needs_replan: boolean; draft_goal: string | null; draft_source_revision: number | null;
};

export type PersonalCalendar = {
  today: string;
  window: { week_start: string; week_end: string; time_zone: string };
  first_weekday: number; time_zone: string; pending_from: string | null;
  saved_first_weekday: number; saved_time_zone: string;
};

export async function readPersonalCalendar(day?: string, signal?: AbortSignal) {
  const query = day ? "?day=" + encodeURIComponent(day) : "";
  return (await localPersonalFetch("/weeks/calendar" + query, { signal })).json() as Promise<PersonalCalendar>;
}

export async function savePersonalCalendar(input: { first_weekday: number; time_zone: string }) {
  return (await localPersonalFetch("/weeks/calendar", {
    method: "PUT", body: JSON.stringify(input),
  })).json() as Promise<PersonalCalendar>;
}

export async function readPersonalWeek(week: string, revision?: number, signal?: AbortSignal) {
  return (await localPersonalFetch("/weeks/" + encodeURIComponent(week)
    + (revision === undefined ? "" : "?revision=" + revision), { signal }))
    .json() as Promise<WeekPlan>;
}

export type SampleWorkspaceStatus = {
  loaded: boolean;
  eligible: boolean;
  week_start: string | null;
  counts: {
    records: number;
    claims: number;
    goals: number;
    actions: number;
    reviews: number;
  } | null;
};

export async function getSampleWorkspace(signal?: AbortSignal) {
  return (await localPersonalFetch("/sample-workspace", { signal }))
    .json() as Promise<SampleWorkspaceStatus>;
}

export async function loadSampleWorkspace() {
  return (await localPersonalFetch("/sample-workspace", { method: "POST" }))
    .json() as Promise<SampleWorkspaceStatus>;
}

export async function clearSampleWorkspace() {
  return (await localPersonalFetch("/sample-workspace", { method: "DELETE" }))
    .json() as Promise<{ cleared: boolean; removed: Record<string, number> }>;
}

async function updatePersonalWeek(week: string, action: string, method: string, input: object) {
  return (await localPersonalFetch("/weeks/" + encodeURIComponent(week) + "/" + action, {
    method, body: JSON.stringify(input),
  })).json() as Promise<WeekPlan>;
}

export function saveWeekCapacity(week: string, input: {
  revision: number; time_zone: string; capacity_minutes: number; goal: string; source_record_id: string | null;
  day_minutes?: Record<string, number>;
}) {
  return updatePersonalWeek(week, "capacity", "PUT", input);
}

export function saveWeekPlan(week: string, revision: number, actions: Array<{
  id: string | null; title: string; planned_minutes: number;
}>) {
  return updatePersonalWeek(week, "plan", "PUT", { revision, actions });
}

export type WeekActualInput = {
  revision: number; request_key: string; action_id: string; occurred_on: string;
  actual_minutes: number | null; completed: boolean; outcome: string;
};

export function saveWeekActual(week: string, input: WeekActualInput) {
  return updatePersonalWeek(week, "actual", "POST", input);
}

export function correctWeekActual(week: string, entry: number, input: WeekActualInput) {
  return updatePersonalWeek(week, `actual/${entry}`, "PUT", input);
}

export function withdrawWeekActual(week: string, entry: number, revision: number, requestKey: string) {
  return updatePersonalWeek(week, `actual/${entry}/withdraw`, "POST", { revision, request_key: requestKey });
}

export function saveWeekAdjustment(week: string, revision: number, goal: string) {
  return updatePersonalWeek(week, "adjustment", "POST", { revision, goal });
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const response = await workspaceFetch(path, {
    ...init,
    headers: { "Content-Type": "application/json", ...init?.headers },
  });
  if (!response.ok) throw await responseError(response);
  if (response.status === 204) return undefined as T;
  return response.json() as Promise<T>;
}

function workspaceFetch(path: string, init?: RequestInit): Promise<Response> {
  if (path.startsWith("/personal/")) return localPersonalFetch(path.slice("/personal".length), init);
  return scopedFetch(path, init);
}

async function upload<T>(path: string, form: FormData, headers?: Record<string, string>): Promise<T> {
  const response = await scopedFetch(path, {
    method: "POST",
    headers,
    body: form,
    cache: "no-store",
  });
  if (!response.ok) throw await responseError(response);
  return response.json() as Promise<T>;
}

async function requestText(path: string): Promise<string> {
  const response = await workspaceFetch(path);
  if (!response.ok) throw await responseError(response);
  return response.text();
}

export function importEvidence(userId: string, content: string) {
  return request<EvidenceBatch>("/evidence/text", {
    method: "POST",
    body: JSON.stringify({
      user_id: userId,
      source_type: "self_statement",
      source_name: "career-workspace",
      content,
    }),
  });
}

export function importBilibiliExport(userId: string, file: File) {
  const form = new FormData();
  form.append("user_id", userId);
  form.append("upload", file);
  return upload<{ created_count: number; skipped_count: number; duplicate_count: number }>(
    "/connectors/bilibili/import",
    form,
  );
}

export function importWeiboExport(userId: string, file: File) {
  const form = new FormData();
  form.append("user_id", userId);
  form.append("upload", file);
  return upload<{ created_count: number; skipped_count: number; duplicate_count: number }>(
    "/connectors/weibo/import",
    form,
  );
}

export type SourceSpec = {
  key: string;
  label: string;
  auth_level: "A" | "B" | "T" | "C";
  auth_label: string;
  formats: string[];
  endpoint: string | null;
  available: boolean;
  evidence_kind: string;
  note: string;
};

export function getSourceRegistry() {
  return request<{ sources: SourceSpec[] }>("/connectors/registry");
}

export function importPublicLinks(userId: string, cards: Array<{
  url: string; title: string; note?: string; confirmed: boolean;
}>) {
  return request<{ created_count: number; skipped_count: number; duplicate_count: number }>(
    "/connectors/public-link/import",
    { method: "POST", body: JSON.stringify({ user_id: userId, cards }) },
  );
}

export type GitHubPreview = {
  choices: Array<{ repo: string; name: string; snapshot: string; content: string; visibility: string }>;
  diagnostics: Array<{ repo: string; status: string; message: string }>;
};
export function previewGitHubRepos(userId: string, token: string, repos: string[]) {
  return request<GitHubPreview>("/connectors/github/preview", {
    method: "POST", body: JSON.stringify({ user_id: userId, token, repos }),
  });
}
export function importGitHubRepos(userId: string, token: string, repos: string[], reviewed?: Record<string, string>) {
  return request<{
    created_count: number; skipped_count: number; duplicate_count: number; connector: string;
    source_items_created: number; evidence_chunks_created: number; skipped_sources: number;
    duplicate_sources: number; diagnostics: GitHubPreview["diagnostics"];
  }>(
    "/connectors/github/import",
    { method: "POST", body: JSON.stringify({ user_id: userId, token, repos, reviewed_snapshots: reviewed }) },
  );
}

export function importBrowserCapture(userId: string, file: File) {
  const form = new FormData();
  form.append("user_id", userId);
  form.append("upload", file);
  return upload<{ created_count: number; skipped_count: number; duplicate_count: number }>(
    "/connectors/browser/import",
    form,
  );
}

export type MediaCapabilities = {
  ocr: { available: boolean; missing_dependencies: string[]; language: string };
  asr: { available: boolean; missing_dependencies: string[]; model: string; device: string };
  upload_max_bytes: number;
  processing: "local_only";
};

export function mediaCapabilities(signal?: AbortSignal) {
  return request<MediaCapabilities>("/evidence/capabilities", { signal });
}

export function ocrPreview(file: File) {
  const form = new FormData();
  form.append("upload", file);
  return upload<{
    lines: { text: string; bbox: number[] | null }[];
    text: string;
    warnings: string[];
  }>("/evidence/ocr-preview", form);
}

export function importMedia(userId: string, file: File) {
  const form = new FormData();
  form.append("user_id", userId);
  form.append("source_type", "personal_media");
  form.append("upload", file);
  return upload<{ count: number }>("/evidence/media", form);
}

export function importFile(userId: string, file: File) {
  const form = new FormData();
  form.append("user_id", userId);
  form.append("source_type", "resume");
  form.append("upload", file);
  return upload<EvidenceBatch>("/evidence/file", form);
}

export function rebuildProfile(userId: string) {
  return request<Profile>(`/profiles/${encodeURIComponent(userId)}/rebuild`, { method: "POST" });
}

export function getProfile(userId: string) {
  return request<Profile>(`/profiles/${encodeURIComponent(userId)}`);
}

export function getProfileOverview(userId: string) {
  return request<{
    user_id: string;
    evidence_count: number;
    source_document_count: number;
    readable_evidence_count: number;
    profile_item_count: number;
    confirmed_item_count: number;
    self_report_item_count: number;
    coverage: { supported: number; weak: number; missing: number };
    by_category: Record<string, number>;
    assessments: Array<{
      instrument: string; title: string | null; version: string;
      code: string | null; taken_at: string; note: string;
    }>;
    generated_at: string;
    methodology: string;
  }>(`/profiles/${encodeURIComponent(userId)}/overview`);
}

export function getAgentManifest(userId: string) {
  return request<{
    schema_version: string;
    user_id: string;
    writable_policy: string;
    active_dimensions: string[];
    enabled_dimensions: string[];
    capabilities: Array<{
      name: string;
      endpoint: string;
      requires_scope: string;
      evidence_policy: string;
    }>;
    notes: string[];
  }>(`/profiles/${encodeURIComponent(userId)}/agent-manifest`);
}

export function listEvidence(userId: string, limit = 100) {
  const query = new URLSearchParams({ user_id: userId, limit: String(limit) });
  return request<EvidenceBatch>(`/evidence?${query}`);
}

export function getEvidence(id: string) {
  return request<EvidenceItem>("/evidence/" + encodeURIComponent(id));
}

export type RoleTemplate = {
  role_id: string;
  name: string;
  family: string;
  typical_tasks: string[];
  required_skills: string[];
  nice_to_have: string[];
  entry_evidence: string[];
  growth_path: string[];
  source_note: string;
};

export type Course = {
  course_id: string;
  title: string;
  skill: string;
  level: string;
  format: string;
  provider: string;
  estimated_hours: number;
  cost: string;
  prerequisites: string[];
  url: string;
  license: string;
  language: string;
  last_checked_at: string;
  alternative_ids: string[];
  verification: string;
};

export type RoleSuggestion = {
  role_id: string;
  name: string;
  family: string;
  matched_required: string[];
  matched_nice_to_have: string[];
  gaps: string[];
  evidence_ids: string[];
  reason: string;
  typical_tasks: string[];
  growth_path: string[];
  source_note: string;
  coverage: number;
};

export type SavedJob = {
  id: string;
  title: string;
  jd_text: string;
  source_type: string;
  source_url: string | null;
  notes: string;
  created_at: string;
  revision: string;
};

export type SavedJobComparison = SavedJob & {
  analysis?: { freshness: "missing" | "stale" } | {
    freshness: "current";
    analysis_id: string;
    skill_match_score: number | null;
    unresolved_required: boolean;
    required_unknown_count: number;
    required_gap_count: number;
    qualification_summary: { required_not_met: number; required_unknown: number };
    coverage: NonNullable<JobAnalysis["report"]["match_coverage"]>;
    estimated_hours: number;
    recommendation: string;
  };
};

export type LearningPlanStep = JobAnalysis["learning_path"][number] & {
  priority?: string;
  target_level?: number;
  resources?: Array<{ course_id: string; title: string; url: string; estimated_hours: number; prerequisites: string[] }>;
  verification?: string;
  progress_status?: string;
};

export function getRoles() { return request<RoleTemplate[]>("/catalog/roles"); }
export function getCourses() { return request<Course[]>("/catalog/courses"); }
export function recommendRoles(userId: string, limit = 5) {
  return request<RoleSuggestion[]>("/recommendations/roles", {
    method: "POST", body: JSON.stringify({ user_id: userId, limit }),
  });
}
export function saveJob(payload: {
  user_id: string; title: string; jd_text: string; source_type?: string;
  source_url?: string | null; notes?: string;
}) { return request<SavedJob>("/saved-jobs", { method: "POST", body: JSON.stringify(payload) }); }
export function listSavedJobs(userId: string, q = "", offset = 0, limit = 11) {
  const query = new URLSearchParams({ user_id: userId, q, offset: String(offset), limit: String(limit) });
  return request<SavedJob[]>(`/saved-jobs?${query}`);
}
export function updateSavedJob(userId: string, row: SavedJob) {
  const { id, title, jd_text, source_type, source_url, notes, revision } = row;
  return request<SavedJob>(`/saved-jobs/${encodeURIComponent(id)}`, {
    method: "PUT",
    body: JSON.stringify({ user_id: userId, title, jd_text, source_type, source_url, notes, revision }),
  });
}
export type JobHistoryEntry = {
  id: string; title: string; created_at: string; freshness: "current" | "historical";
};
export function listJobAnalyses(userId: string, q = "", offset = 0) {
  const query = new URLSearchParams({ user_id: userId, q, offset: String(offset) });
  return request<{ items: JobHistoryEntry[]; has_more: boolean }>(`/jobs?${query}`);
}
export function deleteSavedJob(id: string, userId: string) {
  const query = new URLSearchParams({ user_id: userId });
  return request<{ deleted: boolean }>(`/saved-jobs/${encodeURIComponent(id)}?${query}`, { method: "DELETE" });
}
export function compareSavedJobs(userId: string, ids: string[] = []) {
  const query = new URLSearchParams({ user_id: userId });
  for (const id of ids) query.append("ids", id);
  return request<{ count: number; jobs: SavedJobComparison[]; note: string }>(`/saved-jobs/compare?${query}`);
}
export type LearningProgressEntry = {
  id: string;
  skill: string;
  stage: number;
  status: string;
  evidence_ids: string[];
  actual_hours: number;
  note: string;
  revision: number;
};

export type ProgressChanges = Partial<Pick<LearningProgressEntry, "status" | "evidence_ids" | "actual_hours" | "note">>;

export function getLearningPlan(planId: string, userId: string) {
  const query = new URLSearchParams({ user_id: userId });
  return request<{ plan_id: string; items: LearningProgressEntry[] }>(
    `/learning/plans/${encodeURIComponent(planId)}?${query}`,
  );
}
export function updateLearningProgress(planId: string, userId: string, payload:
  ProgressChanges & { skill: string; stage: number; expected_revision: number }) {
  const query = new URLSearchParams({ user_id: userId });
  return request<LearningProgressEntry>(
    `/learning/plans/${encodeURIComponent(planId)}/progress?${query}`,
    { method: "POST", body: JSON.stringify(payload) },
  );
}

export type AssessmentQuestion = { id: string; text: string };

export type AssessmentLicense = {
  items: string;
  license: string;
  attribution: string;
  not_used: string[];
};

export type AssessmentInstrumentSummary = {
  instrument_id: string;
  version: string;
  title: string;
  subtitle: string;
  estimated_minutes: number;
  item_count: number;
  scoring_type: "dichotomy" | "interest" | "trait";
  license_summary: string;
  disclaimer: string;
};

export type AssessmentPole = {
  key: string;
  label: string;
  mean?: number;
  percent?: number;
  answered?: number;
};

export type AssessmentDimension = {
  key: string;
  label: string;
  description: string;
  poles?: Array<{ key: string; label: string }>;
};

export type AssessmentInstrument = AssessmentInstrumentSummary & {
  construct: string;
  response_scale: { min: number; max: number; labels: string[]; prompt: string };
  license: AssessmentLicense;
  dimensions: AssessmentDimension[];
  items: Array<{ id: string; text: string; dimension: string }>;
};

export type AssessmentScore = {
  key?: string;
  dimension?: string;
  label: string;
  letter?: string;
  score?: number;
  mean?: number;
  band?: string;
  strength?: number;
  balanced?: boolean;
  description?: string;
  poles?: AssessmentPole[];
};

export type AssessmentComputed = {
  scoring_type: "dichotomy" | "interest" | "trait";
  code: string | null;
  code_label: string | null;
  scores: AssessmentScore[];
  hints: string[];
  role_hints?: Array<{
    role_id: string; name: string; family: string; riasec: string[];
    match: number; reason: string;
  }>;
  clarity?: number;
  balanced_dimensions?: string[];
  consistency?: { level: string; note: string };
  differentiation?: number;
  completeness: number;
  answered_count: number;
  item_count: number;
  methodology: string;
  disclaimer: string;
  license: AssessmentLicense;
  instrument_title: string;
  instrument_version: string;
};

export type AssessmentSubmission = {
  id: string;
  instrument: string;
  version: string;
  result: AssessmentComputed;
  taken_at: string;
  note: string;
};

export function listAssessmentInstruments() {
  return request<{ instruments: AssessmentInstrumentSummary[]; note: string }>(
    "/assessments/instruments",
  );
}

export function getAssessmentInstrument(instrumentId: string) {
  return request<AssessmentInstrument>(
    `/assessments/instruments/${encodeURIComponent(instrumentId)}`,
  );
}

export function submitInstrumentAssessment(instrumentId: string, payload: {
  user_id: string; answers: Record<string, number>; consent: boolean;
}) {
  return request<AssessmentSubmission>(
    `/assessments/instruments/${encodeURIComponent(instrumentId)}/submit`,
    { method: "POST", body: JSON.stringify(payload) },
  );
}

export type AssessmentResult = {
  id: string;
  instrument: string;
  version: string;
  result: Record<string, unknown>;
  taken_at: string;
  source: string;
};

export type DimensionView = {
  key: string;
  label: string;
  description: string;
  enabled: boolean;
  source: string;
  value: Record<string, unknown> | null;
  evidence_ids: string[];
};

export function getAssessmentQuestions(instrument: string) {
  return request<{ instrument: string; version: string; questions: AssessmentQuestion[]; note: string }>(
    `/assessments/questions/${encodeURIComponent(instrument)}`,
  );
}
export function submitAssessment(instrument: string, payload: {
  user_id: string; instrument: string; answers: Record<string, number>;
  label?: string; consent: boolean;
}) {
  return request<{ id: string; instrument: string; result: Record<string, unknown>; note: string }>(
    `/assessments/${encodeURIComponent(instrument)}/submit`,
    { method: "POST", body: JSON.stringify(payload) },
  );
}
export function listAssessmentResults(userId: string) {
  const query = new URLSearchParams({ user_id: userId });
  return request<AssessmentResult[]>(`/assessments/results?${query}`);
}
export function deleteAssessmentResult(id: string, userId: string) {
  const query = new URLSearchParams({ user_id: userId });
  return request<{ deleted: boolean }>(
    `/assessments/results/${encodeURIComponent(id)}?${query}`, { method: "DELETE" },
  );
}
export function getConstraints(userId: string) {
  const query = new URLSearchParams({ user_id: userId });
  return request<Array<{ kind: string; value: string; strength: number }>>(`/constraints/me?${query}`);
}
export function clearConstraint(userId: string, kind: string) {
  const query = new URLSearchParams({ user_id: userId });
  return request<{ deleted: boolean }>(`/constraints/me/${encodeURIComponent(kind)}?${query}`, { method: "DELETE" });
}
export function putConstraint(payload: {
  user_id: string; kind: string; value: string; strength?: number;
}) { return request<{ kind: string; value: string }>("/constraints/me", { method: "PUT", body: JSON.stringify(payload) }); }
export function getDimensions(userId: string) {
  return request<{ dimensions: DimensionView[]; note: string }>(
    `/profiles/${encodeURIComponent(userId)}/dimensions`,
  );
}
export function putDimension(userId: string, payload: {
  user_id: string; key: string; label: string; description?: string;
  enabled: boolean; value?: Record<string, unknown> | null; evidence_ids?: string[];
}) {
  return request<{ key: string; enabled: boolean }>(
    `/profiles/${encodeURIComponent(userId)}/dimensions`,
    { method: "PUT", body: JSON.stringify(payload) },
  );
}

export type ViewPreferences = {
  mode: string;
  mode_label: string;
  available_modes: Array<{ key: string; label: string }>;
  modules: Record<string, boolean>;
  note: string;
};

export type InterviewStory = {
  id: string;
  key: string;
  title: string;
  situation?: string;
  task?: string;
  action?: string;
  result?: string;
  status: string;
  evidence_ids: string[];
};

export function getViewPreferences(userId: string) {
  return request<ViewPreferences>(
    `/profiles/${encodeURIComponent(userId)}/view-preferences`
  );
}
export function putViewPreferences(userId: string, payload: {
  user_id: string; mode: string; modules: Record<string, boolean>;
}) {
  return request<{ mode: string; mode_label: string; modules: Record<string, boolean> }>(
    `/profiles/${encodeURIComponent(userId)}/view-preferences`,
    { method: "PUT", body: JSON.stringify(payload) },
  );
}
export function getInterviewStories(userId: string) {
  return request<{ stories: InterviewStory[]; note: string }>(
    `/profiles/${encodeURIComponent(userId)}/interview-stories`
  );
}
export type InterviewStoryDraft = Pick<InterviewStory,
  "title" | "situation" | "task" | "action" | "result" | "evidence_ids"> & { notes: string[] };

export function draftInterviewStory(userId: string, entryId: string) {
  return request<InterviewStoryDraft>(
    `/profiles/${encodeURIComponent(userId)}/interview-stories/draft/${encodeURIComponent(entryId)}`,
  );
}

export function createInterviewStory(userId: string, payload: {
  user_id: string; title: string; situation?: string; action?: string;
  task?: string; result?: string; evidence_ids: string[];
}) {
  return request<{ id: string; status: string }>(
    `/profiles/${encodeURIComponent(userId)}/interview-stories`,
    { method: "POST", body: JSON.stringify(payload) },
  );
}
export function deleteInterviewStory(userId: string, storyId: string) {
  return request<{ deleted: boolean }>(
    `/profiles/${encodeURIComponent(userId)}/interview-stories/${encodeURIComponent(storyId)}`,
    { method: "DELETE" },
  );
}

export function proposeProfileUpdate(userId: string, message: string) {
  return request<ProfileProposal>(`/profiles/${encodeURIComponent(userId)}/proposals`, {
    method: "POST",
    body: JSON.stringify({ message }),
  });
}

export function listPendingProfileUpdates(userId: string) {
  return request<ProfileProposal[]>(`/profiles/${encodeURIComponent(userId)}/proposals?status=pending`);
}

export function decideProfileUpdate(proposalId: string, approve: boolean) {
  return request<ProfileProposal>(`/profiles/proposals/${proposalId}/decision`, {
    method: "POST",
    body: JSON.stringify({ approve }),
  });
}

export function analyzeJob(userId: string, title: string, jdText: string, weeklyHours: number) {
  return request<JobAnalysis>("/jobs/analyze", {
    method: "POST",
    body: JSON.stringify({ user_id: userId, title, jd_text: jdText, weekly_hours: weeklyHours }),
  });
}

export function generateCareerReport(userId: string, jobAnalysisId: string) {
  return request<CareerReport>("/reports", {
    method: "POST",
    body: JSON.stringify({ user_id: userId, job_analysis_id: jobAnalysisId }),
  });
}

export function downloadCareerReport(reportId: string) {
  return requestText(`/reports/${encodeURIComponent(reportId)}/markdown`);
}
export function saveReportRevision(reportId: string, actions: string[], note: string) {
  return request<CareerReport>(`/reports/${encodeURIComponent(reportId)}/revision`, {
    method: "POST", body: JSON.stringify({ action_plan: actions, note }),
  });
}

export type DossierEntry = {
  id: string;
  section: "education" | "project" | "work" | "internship" | "award" | "research"
    | "skill" | "certificate" | "volunteering";
  title: string;
  organization: string;
  role: string;
  period: string;
  status: string;
  url: string | null;
  skills: string[];
  bullets: string[];
  source_refs: string[];
};
export type CareerDossier = {
  revision: number;
  basic_info: { name: string; headline: string; city: string; email: string; phone: string; website: string | null };
  section_states: Partial<Record<DossierEntry["section"], "not_provided" | "none" | "provided">>;
  entries: DossierEntry[];
};
export type DocumentInput = {
  kind: "personal_bio" | "interview_intro" | "resume";
  entry_ids: string[] | null;
  language: "zh-CN" | "en";
  purpose: string;
  max_chars: number;
  analysis_id: string | null;
  polish?: boolean;
};
export type DocumentContent = {
  title: string;
  sections: Array<{ heading: string; lines: string[]; visible: boolean }>;
};
export type CareerDocumentDraft = {
  input: DocumentInput;
  content: DocumentContent;
  dossier_revision: number;
  deletion_epoch: number;
  generation_method: string;
  polish_status?: string;
  polish_suggestions?: Array<{ section: number; index: number; original: string; text: string }>;
};
export type CareerDocumentVersion = {
  id: string;
  document_id: string;
  version: number;
  kind: DocumentInput["kind"];
  dossier_revision: number;
  input_snapshot: DocumentInput;
  content: DocumentContent;
  created_at: string;
};

function careerPath(userId: string) {
  return `/career/${encodeURIComponent(userId)}`;
}
export function getCareerDossier(userId: string) {
  return request<CareerDossier>(`${careerPath(userId)}/dossier`);
}
export function saveCareerDossier(userId: string, value: CareerDossier) {
  const { revision, ...data } = value;
  return request<CareerDossier>(`${careerPath(userId)}/dossier`, {
    method: "PUT", body: JSON.stringify({ ...data, expected_revision: revision }),
  });
}
export function getDossierSourceDraft(userId: string, id: string) {
  return request<DossierEntry>(`${careerPath(userId)}/dossier/source-draft/${encodeURIComponent(id)}`);
}
export function getCareerDocuments(userId: string, offset = 0) {
  return request<CareerDocumentVersion[]>(`${careerPath(userId)}/documents?offset=${offset}`);
}
export function draftCareerDocument(userId: string, input: DocumentInput) {
  return request<CareerDocumentDraft>(`${careerPath(userId)}/documents/draft`, {
    method: "POST", body: JSON.stringify(input),
  });
}
export function saveCareerDocument(
  userId: string, draft: CareerDocumentDraft, key: string, version?: CareerDocumentVersion,
) {
  const { input, content, dossier_revision, deletion_epoch } = draft;
  return request<CareerDocumentVersion>(`${careerPath(userId)}/documents`, {
    method: "POST", body: JSON.stringify({
      input, content, dossier_revision, deletion_epoch, save_key: key,
      document_id: version?.document_id, expected_version: version?.version ?? 0,
    }),
  });
}
export async function downloadCareerDocument(userId: string, id: string, format: "docx" | "md") {
  const response = await scopedFetch(`${careerPath(userId)}/documents/${encodeURIComponent(id)}/download?format=${format}`);
  if (!response.ok) throw await responseError(response);
  return response.blob();
}
export async function deleteCareerDocument(userId: string, id: string) {
  const response = await scopedFetch(`${careerPath(userId)}/documents/${encodeURIComponent(id)}`, { method: "DELETE" });
  if (!response.ok) throw await responseError(response);
}

export function listWikiEvidence(userId: string, offset = 0) {
  const query = new URLSearchParams({ user_id: userId, limit: "50", offset: String(offset) });
  return request<{ items: EvidenceItem[] }>(`/evidence?${query}`);
}

export function getWikiPage(userId: string, slug: string) {
  const query = new URLSearchParams({ user_id: userId });
  return request<WikiPage>(`/wiki/${encodeURIComponent(slug)}?${query}`);
}

export function compileWikiPage(userId: string, slug: string, title: string, evidenceIds: string[]) {
  return request<{ page: WikiPage }>("/wiki/compile", {
    method: "POST",
    body: JSON.stringify({ user_id: userId, slug, title, evidence_ids: evidenceIds }),
  });
}

export function sendChat(
  userId: string, message: string, threadId?: string, jobAnalysisId?: string,
  mode: KnowledgeMode = "rag",
) {
  return request<ChatResult>("/chat", {
    method: "POST",
    body: JSON.stringify({
      user_id: userId,
      message,
      thread_id: threadId ?? null,
      job_analysis_id: jobAnalysisId ?? null,
      mode,
    }),
  });
}

export function runSampleRegression() {
  return request<RegressionResult>("/evaluation/regression/sample", { method: "POST" });
}

export function runBenchmarkRegression() {
  return request<RegressionResult>("/evaluation/regression/benchmark", { method: "POST" });
}

export function getEvaluationRuns() {
  return request<EvaluationRun[]>("/evaluation/runs?limit=1");
}

export function getObservabilitySummary() {
  return request<ObservabilitySummary>("/observability/summary");
}

export function registerOwner(userId: string, registrationSecret: string) {
  return request<AccessTokenCreated>("/auth/register", {
    method: "POST",
    headers: registrationSecret ? { "X-Registration-Secret": registrationSecret } : {},
    body: JSON.stringify({ user_id: userId, name: "owner" }),
  });
}

export function exportUserData(userId: string) {
  return request<Record<string, unknown>>(`/privacy/${encodeURIComponent(userId)}/export`);
}

export function getAuditLog(userId: string) {
  return request<AuditEvent[]>(`/privacy/${encodeURIComponent(userId)}/audit?limit=20`);
}

export function deleteEvidence(evidenceId: string) {
  return request<{ deleted: boolean; removed_profile_items: number }>(
    `/evidence/${encodeURIComponent(evidenceId)}`,
    { method: "DELETE" },
  );
}

export function deleteAccount(userId: string) {
  return request<AccountDeletionResult>(`/privacy/${encodeURIComponent(userId)}`, {
    method: "DELETE",
  });
}

export type AgentSession = {
  id: string;
  user_id: string;
  workspace_id: string;
  title: string;
  head_revision: number;
  history_epoch?: number;
  runtime_generation: number;
  status: string;
  created_at: string;
  updated_at: string;
};

export type AgentMessage = {
  id: string;
  session_id: string;
  run_id: string | null;
  role: "user" | "assistant" | "tool";
  content: string;
  citations: Array<Record<string, unknown>>;
  message_seq: number;
  created_at: string;
};

export type AgentApproval = {
  id: string;
  run_id: string;
  session_id: string | null;
  invocation_id: string;
  tool: string;
  args_digest: string;
  scope: string;
  status: string;
  created_at: string;
};

export type ApprovalPreview = {
  tool: "save_career_note" | "write_workspace_file" | "save_career_report" |
    "save_job_analysis" | "save_profile_proposal" | "update_learning_progress" |
    "save_career_document" | "activate_career_learning";
  target: string;
  content: string;
  expected_version: string | null;
  requires_self_assessment_confirmation?: boolean;
};

export type RuntimeCapabilities = {
  protocol: number;
  agent_runtime_enabled: boolean;
  executor_kinds: string[];
  model_provider: string;
  read_only_tools: string[];
  write_tools: string[];
  tool_ledger: boolean;
  limits: Record<string, number>;
};

export type RuntimeStatus = {
  protocol: number;
  slots: Record<string, number>;
  runs: Record<string, number>;
  pending_approvals: number;
  expired_leases: number;
  heartbeats?: Record<string, {
    healthy: boolean;
    state: "ok" | "stale" | "not_started" | "degraded";
    age_seconds: number | null;
  }>;
  generated_at: string;
};

export function createAgentSession(userId: string, title: string) {
  return request<AgentSession>("/agent/sessions", {
    method: "POST",
    body: JSON.stringify({ user_id: userId, title }),
  });
}

export function listAgentSessions(userId: string) {
  return request<AgentSession[]>(`/agent/sessions?user_id=${encodeURIComponent(userId)}`);
}

export function listAgentMessages(userId: string, sessionId: string, options: {
  after?: number; before?: number; latest?: boolean; limit?: number; signal?: AbortSignal;
} = {}) {
  const { after, before, latest, limit, signal } = options;
  const query = new URLSearchParams({ user_id: userId });
  if (after !== undefined) query.set("after_seq", String(after));
  if (before !== undefined) query.set("before_seq", String(before));
  if (latest) query.set("latest", "true");
  if (limit) query.set("limit", String(limit));
  return request<AgentMessage[]>(`/agent/sessions/${encodeURIComponent(sessionId)}/messages?${query}`, { signal });
}

export function submitAgentTurn(
  userId: string, sessionId: string, text: string, idempotencyKey: string,
  personal?: { selection: PersonalAgentSelection; fingerprint: string },
) {
  return request<BackgroundRun>(`/agent/sessions/${encodeURIComponent(sessionId)}/runs`, {
    method: "POST",
    headers: { "Idempotency-Key": idempotencyKey },
    body: JSON.stringify({
      user_id: userId, text, personal_selection: personal?.selection,
      personal_fingerprint: personal?.fingerprint,
    }),
  });
}

export function listAgentApprovals(userId: string) {
  return request<AgentApproval[]>(`/agent/approvals?user_id=${encodeURIComponent(userId)}`);
}

export function previewAgentApproval(userId: string, id: string) {
  const query = new URLSearchParams({ user_id: userId });
  return request<ApprovalPreview>("/agent/approvals/" + encodeURIComponent(id) + "/preview?" + query);
}

export function decideAgentApproval(userId: string, approval: AgentApproval, approve: boolean,
  confirmSelfAssessment = false) {
  return request<Record<string, unknown>>(
    "/agent/approvals/" + encodeURIComponent(approval.run_id) + "/decision",
    { method: "POST", body: JSON.stringify({ user_id: userId, approve, approval_id: approval.id,
      confirm_self_assessment: confirmSelfAssessment }) },
  );
}

export function getRuntimeCapabilities(userId: string) {
  return request<RuntimeCapabilities>(`/runtime/capabilities?user_id=${encodeURIComponent(userId)}`);
}

export function getRuntimeStatus(userId: string) {
  return request<RuntimeStatus>(`/runtime/status?user_id=${encodeURIComponent(userId)}`);
}

export type DesktopModelProvider = "demo" | "openai_compatible" | "local";
export type DesktopModelSettings = {
  provider: DesktopModelProvider;
  base_url: string;
  model: string;
};

export function getDesktopModel(signal?: AbortSignal) {
  return request<DesktopModelSettings & { active_provider: string; active_model: string }>(
    "/desktop/model", { signal },
  );
}

export function saveDesktopModel(settings: DesktopModelSettings, key: string) {
  return request<{ restart_required: boolean }>("/desktop/model", {
    method: "PUT", body: JSON.stringify({ ...settings, api_key: key }),
  });
}

export type AgentNotification = {
  fact_key: string;
  kind: "approval_pending" | "run_failed" | "task_failed" | "schedule_skipped" | "schedule_failed";
  title: string;
  detail: string;
  ref_id: string | null;
  created_at: string | null;
  read: boolean;
};

export type AgentSchedule = {
  id: string;
  name: string;
  state: string;
  interval_seconds: number;
  misfire_policy: string;
  role_id: string | null;
  next_due: number;
  last_occurrence: number | null;
};

export type AgentSearchResult = {
  sessions: { id: string; title: string; status: string }[];
  tasks: { id: string; title: string; status: string; team_id: string }[];
  roles: { id: string; name: string; version: number; state: string }[];
  schedules: { id: string; name: string; state: string; next_due: number }[];
};

export function listAgentNotifications(userId: string) {
  return request<AgentNotification[]>(
    `/agent/notifications?user_id=${encodeURIComponent(userId)}`,
  );
}

export function markAgentNotificationsRead(userId: string, factKeys: string[]) {
  return request<{ added: number }>("/agent/notifications/read", {
    method: "POST",
    body: JSON.stringify({ user_id: userId, fact_keys: factKeys }),
  });
}

export function listAgentSchedules(userId: string) {
  return request<AgentSchedule[]>(`/agent/schedules?user_id=${encodeURIComponent(userId)}`);
}

export function searchAgentFacts(userId: string, query: string) {
  const params = new URLSearchParams({ user_id: userId, q: query });
  return request<AgentSearchResult>(`/agent/search?${params}`);
}

export type AgentTask = {
  id: string;
  team_id: string;
  parent_id: string | null;
  owner_task_id?: string | null;
  role: string;
  title: string;
  status: string;
  budget: Record<string, unknown>;
  result: Record<string, unknown>;
  run_id: string | null;
  error: string | null;
};

export type FileEffect = {
  id: string;
  run_id: string;
  path: string;
  content: string | null;
  before_version: string | null;
  expected_version: string | null;
  actual_version: string | null;
};

export function listFileEffects(userId: string) {
  const params = new URLSearchParams({ user_id: userId });
  return request<{ id: string; run_id: string }[]>(`/agent/file-effects?${params}`);
}

export function inspectFileEffect(userId: string, id: string) {
  const params = new URLSearchParams({ user_id: userId });
  return request<FileEffect>(`/agent/file-effects/${encodeURIComponent(id)}?${params}`);
}

export function decideFileEffect(userId: string, id: string, confirm: boolean) {
  return request<FileEffect>(`/agent/file-effects/${encodeURIComponent(id)}/decision`, {
    method: "POST", body: JSON.stringify({ user_id: userId, confirm }),
  });
}

export function listTeamTasks(userId: string, teamId: string) {
  const params = new URLSearchParams({ user_id: userId });
  return request<AgentTask[]>(
    `/agent/teams/${encodeURIComponent(teamId)}/tasks?${params}`,
  );
}

export function cancelAgentTask(userId: string, taskId: string) {
  const params = new URLSearchParams({ user_id: userId });
  return request<AgentTask>(
    `/agent/tasks/${encodeURIComponent(taskId)}/cancel?${params}`,
    { method: "POST" },
  );
}

export function retryAgentTask(userId: string, taskId: string) {
  return request<{ team_id: string; parent_task_id: string }>(
    `/agent/tasks/${encodeURIComponent(taskId)}/retry`,
    { method: "POST", body: JSON.stringify({ user_id: userId }) },
  );
}

// S3 目标、决策与共享资源账本
export type GoalMilestone = {
  id: string; stage: string; title: string; due_date: string | null;
  expected_outcome: string; actual_outcome: string;
};
export type PersonalGoal = {
  id: string; revision: number; title: string; domain: string; priority: number;
  success_criteria: string; target_date: string | null; status: string;
  created_at: string; milestones: GoalMilestone[];
};
export type PersonalDecision = {
  id: string; revision: number; question: string; options: string[]; criteria: string[];
  assumptions: string; selected_option: string | null; rationale: string;
  decided_at: string | null; created_at: string;
  followups: { request_key: string; choice: string; observed_on: string; outcome: string; learning: string }[];
};
export type DecisionCandidate = {
  decision_id: string; revision: number; question: string; options: string[];
  criteria: string[]; selected_option: string | null; rationale: string;
  provider: string; model: string; fallback: boolean; fallback_reason: string | null;
};
export type PlanAction = {
  id: string; title: string; goal_ids: string[]; planned_minutes: number;
  week_start: string; depends_on: string[]; due_date: string | null;
  expected_outcome: string; milestone_id?: string | null;
  origin: string; actual_minutes: number; unknown_entries: number; completed: boolean;
};
export type PlanRevisions = {
  capacity_revision: number; ledger_revision: number; goal_revisions: Record<string, number>;
};
export type PersonalPlan = {
  id: string; logical_key: string; week_start: string; week_end: string; time_zone: string;
  revision: number; status: string;
  feasibility: string; goal_ids: string[]; actions: PlanAction[]; can_record_history: boolean;
  capacity_minutes: number | null; spent_minutes: number; reserved_minutes: number;
  available_minutes: number | null; ledger_revision: number; capacity_revision: number;
  input_revision_set: PlanRevisions; conflicts: string[]; needs_replan: boolean;
  created_at: string;
};

export function listGoals(signal?: AbortSignal) {
  return request<PersonalGoal[]>("/personal/goals", { signal });
}
export function createGoal(input: {
  request_key: string; title: string; domain: string; priority: number;
  success_criteria?: string; target_date?: string | null; status?: string;
}) {
  return request<PersonalGoal>("/personal/goals", {
    method: "POST", body: JSON.stringify(input),
  });
}
export function updateGoal(id: string, input: {
  revision: number; title?: string; domain?: string; priority?: number;
  success_criteria?: string; target_date?: string | null; status?: string; milestones?: GoalMilestone[];
}) {
  return request<PersonalGoal>(`/personal/goals/${id}`, {
    method: "PATCH", body: JSON.stringify(input),
  });
}
export function deleteGoal(id: string, revision: number) {
  return request<void>(`/personal/goals/${id}?revision=${revision}`, { method: "DELETE" });
}
export function listDecisions(signal?: AbortSignal) {
  return request<PersonalDecision[]>("/personal/decisions", { signal });
}
export function deleteDecision(id: string, revision: number) {
  return request<void>(`/personal/decisions/${encodeURIComponent(id)}?revision=${revision}`, {
    method: "DELETE",
  });
}
export function readDecisionCandidateCapability(signal?: AbortSignal) {
  return request<{ offline_demo: boolean; task_consent?: boolean }>(
    "/personal/decisions/candidate-capability", { signal },
  );
}
export type DecisionModelPreview = {
  decision_id: string; decision_revision: number; fingerprint: string;
  target: {
    provider: string; model: string; endpoint: string; policy_version: string;
    max_input_bytes: number; max_output_tokens: number;
  };
  question: string; options: string[]; criteria: string[]; assumptions: string;
};
type DecisionModelTask = { id: string; status: string; expires_at: string };

export function previewDecisionModel(id: string, signal?: AbortSignal) {
  return request<DecisionModelPreview>(
    `/personal/decisions/${encodeURIComponent(id)}/model-preview`, { signal },
  );
}
export function authorizeDecisionModel(id: string, requestKey: string, fingerprint: string, signal?: AbortSignal) {
  return request<DecisionModelTask>(`/personal/decisions/${encodeURIComponent(id)}/model-tasks`, {
    method: "POST", body: JSON.stringify({ request_key: requestKey, fingerprint, confirmed: true }), signal,
  });
}
export function runDecisionModel(id: string, signal?: AbortSignal) {
  return request<DecisionCandidate>(`/personal/decision-model-tasks/${encodeURIComponent(id)}/run`, {
    method: "POST", signal,
  });
}
export function revokeDecisionModel(id: string) {
  return request<DecisionModelTask>(`/personal/decision-model-tasks/${encodeURIComponent(id)}/revoke`, {
    method: "POST",
  });
}
export function createDecision(input: {
  request_key: string; question: string; options: string[];
  criteria?: string[]; assumptions?: string;
}) {
  return request<PersonalDecision>("/personal/decisions", {
    method: "POST", body: JSON.stringify(input),
  });
}
export function chooseDecision(id: string, input: {
  revision: number; selected_option: string; rationale?: string;
}) {
  return request<PersonalDecision>(`/personal/decisions/${id}/choice`, {
    method: "POST", body: JSON.stringify(input),
  });
}
export function recordDecisionFollowup(id: string, input: {
  request_key: string; revision: number; observed_on: string; outcome: string; learning: string;
}) {
  return request<PersonalDecision>(`/personal/decisions/${id}/followups`, {
    method: "POST", body: JSON.stringify(input),
  });
}
export function proposeDecisionCandidate(id: string) {
  return request<DecisionCandidate>(`/personal/decisions/${id}/candidate`, { method: "POST" });
}
export function activateCareerLearningToWeek(input: {
  user_id: string; request_key: string; learning_id: string; goal_id: string;
  title: string; planned_minutes: number; week_start: string; revisions: PlanRevisions;
}) {
  return request<PersonalPlan>(
    `/learning/plans/${encodeURIComponent(input.learning_id)}/activate-to-week`,
    { method: "POST", body: JSON.stringify(input) },
  );
}
export type InterviewQuestion = {
  id: string; prompt: string; answer: string | null; skipped: boolean;
  answered_at: string | null; status?: string; origin?: string;
  answer_revision?: number | null; finding_id?: string | null;
  binding?: Record<string, unknown>; state_history?: Record<string, unknown>[];
};
export type PersonalInterview = {
  id: string; topic: string; status: string; revision: number;
  questions: InterviewQuestion[]; answered_count: number; skipped_count: number;
  remaining_count: number; created_at: string; updated_at: string;
  question_contract?: string;
};
export function listInterviews(signal?: AbortSignal) {
  return request<PersonalInterview[]>("/personal/interviews", { signal });
}
export function createInterview(input: {
  request_key: string; topic: string; questions: string[]; candidate_ids?: string[];
}) {
  return request<PersonalInterview>("/personal/interviews", {
    method: "POST", body: JSON.stringify(input),
  });
}
export function withdrawInterviewQuestion(
  id: string, questionId: string, revision: number,
) {
  return request<PersonalInterview>(
    `/personal/interviews/${id}/questions/${encodeURIComponent(questionId)}?revision=${revision}`,
    { method: "DELETE" },
  );
}
export function answerInterview(
  id: string,
  input: { request_key: string; revision: number; question_id: string; answer?: string; skipped?: boolean },
) {
  return request<PersonalInterview>(`/personal/interviews/${id}/answer`, {
    method: "POST", body: JSON.stringify(input),
  });
}
export function changeInterviewStatus(
  id: string, input: { revision: number; status: "active" | "paused" | "completed" },
) {
  return request<PersonalInterview>(`/personal/interviews/${id}/status`, {
    method: "POST", body: JSON.stringify(input),
  });
}
export function deleteInterview(id: string, revision: number) {
  return request<void>(`/personal/interviews/${encodeURIComponent(id)}?revision=${revision}`, {
    method: "DELETE",
  });
}

export type PersonalRankingOperation = "personal_embedding" | "personal_rerank";

export type PersonalModelSelection =
  | { operation: "interview_followup" | "interview_extract"; source_id: string; question_ids: string[] }
  | { operation: "import_extract"; source_id: string; message_ids: string[] }
  | { operation: "record_extract"; source_id: string; revision: number }
  | { operation: "plan_options"; week: string; goal_ids: string[]; plan_id?: string;
    claim_ids?: string[]; claim_versions?: Record<string, number>; decision_ids?: string[]; career_entry_ids?: string[] }
  | { operation: "personal_briefing"; week: string; record_ids: string[]; goal_ids: string[];
    claim_ids?: string[]; claim_versions?: Record<string, number>; decision_ids?: string[]; career_entry_ids?: string[];
    question?: string; history_ids?: string[] }
  | { operation: PersonalRankingOperation; query: string; record_ids: string[] }
  | { operation: "review_analysis"; source_id: string }
  | { operation: "manual_analysis"; week: string; claim_ids?: string[];
    claim_versions?: Record<string, number>; record_ids?: string[]; goal_ids?: string[];
    decision_ids?: string[]; career_entry_ids?: string[] }
  | { operation: "stage_plan_analysis"; week: string; horizon_weeks: number; goal_ids: string[];
    claim_ids?: string[]; claim_versions?: Record<string, number>; decision_ids?: string[];
    record_ids?: string[] }
  | { operation: "decision_analysis"; week: string; decision_id: string; claim_ids?: string[];
    claim_versions?: Record<string, number>; record_ids?: string[] };

export type PersonalModelPreview = {
  fingerprint: string;
  purpose: string;
  inputs: Record<string, unknown>;
  target: DecisionModelPreview["target"];
  max_response_bytes?: number | null;
};

export type FollowupCandidate = { question: string; reason: string };
export type ModelReview = { observations: string[]; next_steps: string[] };
type PersonalBriefSummary = {
  observations: { text: string; source_ids: string[] }[];
  next_steps: string[];
};
export type PersonalBrief = PersonalBriefSummary & {
  history?: { question: string | null; answer: PersonalBriefSummary }[];
};
export type ExtractedCandidate = {
  source_id: string; quote: string; text: string; kind: string; uncertainty: string;
};
export type ModelExtraction = { candidates: ExtractedCandidate[] };
export type ManualAnalysisResult = {
  facts: { text: string; source_id: string; source_type: string; label?: string }[];
  insights: { text: string; kind: "observation" | "hypothesis" | "suggestion";
    source_ids: string[]; rationale: string; uncertainty: string;
    suggested_action?: string | null }[];
  unknowns: string[];
};
export type StagePlanResult = {
  horizon_weeks: number; week?: string; revisions?: PlanRevisions;
  adopted_option?: number | null; adopted_title?: string | null;
  adopted_plan_id?: string | null; adopted_week?: string | null; adopted_at?: string | null;
  feasibility?: Record<string, string>; unknowns: string[];
  options: {
    title: string; focus: string;
    milestones: { title: string; due_week?: string | null; outcome: string }[];
    tradeoff: string; assumptions: string[]; risks: string[];
    first_week_actions: { title: string; goal_id: string; minutes: number;
      expected_outcome?: string; depends_on?: string[]; due_date?: string | null }[];
    unknowns: string[]; feasibility?: string; conflicts?: string[];
  }[];
};
export type PlanningOptions = {
  week: string;
  revisions: PlanRevisions;
  pinned_actions: PlanActionInput[];
  options: {
    title: string; assumptions: string[]; tradeoff: string; feasibility: string;
    conflicts: string[]; total_minutes: number;
    actions: { title: string; goal_id: string; minutes: number;
      expected_outcome?: string; depends_on?: string[]; due_date?: string | null }[];
  }[];
};

export function personalModelCapability(signal?: AbortSignal) {
  return request<{ available: boolean; ranking: PersonalRankingOperation[] }>(
    "/personal/model-tasks/capability", { signal },
  );
}

export function previewPersonalModel(selection: PersonalModelSelection, signal: AbortSignal) {
  return request<PersonalModelPreview>("/personal/model-tasks/preview", {
    method: "POST", body: JSON.stringify(selection), signal,
  });
}

export function authorizePersonalModel(
  selection: PersonalModelSelection, fingerprint: string, requestKey: string, signal: AbortSignal,
) {
  return request<{ id: string }>("/personal/model-tasks", {
    method: "POST",
    body: JSON.stringify({ selection, fingerprint, request_key: requestKey, confirmed: true }),
    signal,
  });
}

export function runPersonalModel<T>(id: string, signal: AbortSignal) {
  return request<{ result: T; usage: Record<string, number> }>(`/personal/model-tasks/${id}/run`, {
    method: "POST", signal,
  });
}

export type PersonalModelRecovery<T> = {
  status: string;
  selection?: PersonalModelSelection;
  result?: T;
  plan_id?: string;
  plan_week?: string;
  adopted_candidates?: AdoptedExtractionCandidate[];
};

export function recoverPersonalModel<T>(id: string, signal: AbortSignal) {
  return request<PersonalModelRecovery<T>>(`/personal/model-tasks/${id}`, { signal });
}

export async function streamPersonalModel(id: string, signal: AbortSignal, onStatus: (status: string) => void) {
  const response = await scopedFetch(`/personal/model-tasks/${id}/stream`, {
    headers: { Accept: "text/event-stream" }, signal, cache: "no-store",
  });
  if (!response.ok) throw await responseError(response);
  if (!response.body) throw new Error("模型任务进度不可用。");
  await readRunEvents(response.body, (value) => {
    const event = value as { run_id: string; event_type: string; data: { status?: unknown } };
    if (event.run_id === id && event.event_type === "model.status" && typeof event.data.status === "string") {
      onStatus(event.data.status);
    }
  });
}

export function revokePersonalModel(id: string) {
  return request<unknown>(`/personal/model-tasks/${id}/revoke`, { method: "POST" });
}

export function adoptModelFollowup(id: string, result: FollowupCandidate) {
  return request<PersonalInterview>(`/personal/model-tasks/${id}/followup`, {
    method: "POST", body: JSON.stringify(result),
  });
}

export function adoptModelPlan(id: string, result: PlanningOptions, option: number) {
  return request<PersonalPlan>(`/personal/model-tasks/${id}/plan`, {
    method: "POST", body: JSON.stringify({ result, option }),
  });
}

export function adoptModelReview(id: string, result: ModelReview) {
  return request<PersonalArtifact>(`/personal/model-tasks/${id}/review-report`, {
    method: "POST", body: JSON.stringify({ result }),
  });
}

export function adoptModelManualAnalysis(id: string, result: ManualAnalysisResult) {
  return request<PersonalArtifact>(`/personal/model-tasks/${id}/manual-analysis`, {
    method: "POST", body: JSON.stringify({ result }),
  });
}

export function adoptModelStagePlan(id: string, result: StagePlanResult, option: number) {
  return request<{ artifact: PersonalArtifact; plan: PersonalPlan }>(
    `/personal/model-tasks/${id}/stage-plan`,
    { method: "POST", body: JSON.stringify({ result, option }) },
  );
}

export type DecisionAnalysisResult = {
  paths: { title: string; benefits?: string; costs?: string; preconditions?: string[];
    risks?: string[]; reversibility?: string; opportunity_cost?: string;
    missing_info?: string[]; next_step?: string }[];
  unknowns: string[];
  recommendation?: string;
};

export function adoptModelDecisionAnalysis(id: string, result: DecisionAnalysisResult) {
  return request<PersonalArtifact>(`/personal/model-tasks/${id}/decision-analysis`, {
    method: "POST", body: JSON.stringify({ result }),
  });
}

export type ExtractionApproval = {
  index: number; text: string; event_date?: string; decision_options?: string[];
  claim?: {
    subject_key?: string; kind: string; valid_from?: string; valid_to?: string;
    date_precision: string; privacy_scope: string; allowed_purposes: ClaimPurpose[];
  };
  career_section?: string; career_title?: string; week?: string; capacity_minutes?: number;
  week_goal?: string; time_zone?: string;
};

export type AdoptedExtractionCandidate = { index: number; id: string; kind: string };

export function adoptModelExtraction(
  id: string, result: ModelExtraction, selected: ExtractionApproval[],
) {
  return request<AdoptedExtractionCandidate[]>(`/personal/model-tasks/${id}/extraction`, {
    method: "POST", body: JSON.stringify({ result, selected }),
  });
}

export function listModelImportMessages(batchId: string, offset: number, signal: AbortSignal,
  filters: { branch?: string; query?: string; since?: string; until?: string;
    onlyUnprocessed?: boolean } = {}) {
  const params = new URLSearchParams({ offset: String(offset) });
  if (filters.branch) params.set("branch", filters.branch);
  if (filters.query) params.set("query", filters.query);
  if (filters.since) params.set("since", filters.since);
  if (filters.until) params.set("until", filters.until);
  if (filters.onlyUnprocessed) params.set("only_unprocessed", "true");
  return request<{
    items: { id: string; content: string; occurred_at: string | null;
      role: string; branch: string; identity: string }[];
    total: number;
    next_offset: number | null;
    summary: { total: number; processed: number; unprocessed: number; filtered: number;
      adopted: number; analyzed: number; pending: number; failed: number };
  }>(`/personal/model-imports/${encodeURIComponent(batchId)}/messages?${params}`, { signal });
}

export function listPlans(week?: string, signal?: AbortSignal) {
  const query = week ? `?week=${encodeURIComponent(week)}` : "";
  return request<PersonalPlan[]>(`/personal/plans${query}`, { signal });
}
export function readPlan(id: string) {
  return request<PersonalPlan>(`/personal/plans/${id}`);
}
export function readLedger(week: string) {
  return request<{
    week_start: string; revision: number; capacity_revision: number; capacity_minutes: number | null;
    reserved_minutes: number; spent_minutes: number; available_minutes: number | null;
    day_minutes?: Record<string, number>;
    needs_replan: boolean; plan_count: number;
  }>(`/personal/plans/ledger/${week}`);
}
export type PlanActionInput = Omit<PlanAction, "id" | "actual_minutes" | "unknown_entries" | "completed"> & {
  id?: string | null;
};
export function savePlanDraft(input: {
  request_key: string; week_start: string; goal_ids: string[];
  actions: PlanActionInput[];
  revisions: PlanRevisions; replaces?: string[];
}) {
  return request<PersonalPlan>("/personal/plans", {
    method: "POST", body: JSON.stringify(input),
  });
}
export function updatePlanDraft(input: {
  plan_id: string; revision: number; goal_ids: string[];
  actions: PlanActionInput[];
  revisions: PlanRevisions;
}) {
  return request<PersonalPlan>("/personal/plans/draft", {
    method: "PATCH", body: JSON.stringify(input),
  });
}
export function activatePlan(id: string, input: {
  plan_id: string; revision: number; revisions: PlanRevisions; replaces?: string[];
}) {
  return request<PersonalPlan>(`/personal/plans/${id}/activate`, {
    method: "POST", body: JSON.stringify(input),
  });
}
export function changePlanStatus(id: string, input: {
  plan_id: string; revision: number; status: "paused" | "active" | "cancelled";
  revisions: PlanRevisions;
}) {
  return request<PersonalPlan>(`/personal/plans/${id}/status`, {
    method: "POST", body: JSON.stringify(input),
  });
}
export function logPlanProgress(id: string, input: {
  plan_id: string; revision: number; request_key: string; action_id: string;
  occurred_on: string; actual_minutes: number | null; outcome: string;
  completed: boolean; revisions: PlanRevisions; historical?: boolean;
}) {
  return request<PersonalPlan>(`/personal/plans/${id}/progress`, {
    method: "POST", body: JSON.stringify(input),
  });
}
export type PlanProgressFields = {
  occurred_on: string; actual_minutes: number | null; outcome: string; completed: boolean;
};
export type PlanProgressEntry = PlanProgressFields & {
  id: string; plan_id: string; action_id: string; action_title: string;
  revision: number; withdrawn: boolean;
};
export function listPlanProgress(planId: string, offset = 0, signal?: AbortSignal) {
  return request<PlanProgressEntry[]>(`/personal/plans/${planId}/progress?limit=31&offset=${offset}`, { signal });
}
export function amendPlanProgress(planId: string, logId: string, input: {
  request_key: string; revision: number; ledger_revision: number; entry: PlanProgressFields | null;
}) {
  return request<PlanProgressEntry>(`/personal/plans/${planId}/progress/${logId}`, {
    method: "PATCH", body: JSON.stringify(input),
  });
}
export function adoptLearning(id: string, input: {
  request_key: string; plan_id: string; revision: number; learning_id: string;
  goal_id: string; title: string; planned_minutes: number; week_start: string;
  revisions: PlanRevisions;
}) {
  return request<PersonalPlan>(`/personal/plans/${id}/adopt-learning`, {
    method: "POST", body: JSON.stringify(input),
  });
}

// S4 复盘、产物与迁移
export type PeriodicReview = {
  id: string; revision: number; period_type: string; period_start: string;
  period_end: string; time_zone: string; input_snapshot: Record<string, unknown>;
  summary: Record<string, number | boolean>; findings: string; next_adjustment: string;
  status: string; created_at: string;
};
export type PersonalArtifact = {
  id: string; artifact_type: string; title: string; version: number;
  content: { markdown?: string; sections?: string; structured?: Record<string, unknown> };
  input_manifest: Record<string, unknown> & {
    inputs?: { type: string; id: string; revision?: number; label?: string }[];
    generated_at?: string; model_assisted?: boolean;
  };
  source_refs: string[];
  privacy_scope: string; status: string; created_at: string;
};
export type MigrationBatch = {
  id: string; status: string; source_schema_version: string; source_hash: string;
  summary: Record<string, unknown>; mapping: Record<string, unknown>; created_at: string;
};

export function listReviews() {
  return request<PeriodicReview[]>("/personal/reviews");
}
export function readReviewFreshness(id: string) {
  return request<{ stale: boolean; changed: string[] }>(`/personal/reviews/${id}/freshness`);
}
export type PersonalReviewSchedule = {
  id: string; period_type: "week" | "month" | "year";
  period_start: string; status: "active" | "paused";
  model_authorized_until?: string | null;
  latest_model_status?: string | null;
};
export function listReviewSchedules(signal?: AbortSignal) {
  return request<PersonalReviewSchedule[]>("/personal/reviews/schedules", { signal });
}
export function saveReviewSchedule(input: Omit<PersonalReviewSchedule, "id">) {
  return request<PersonalReviewSchedule>("/personal/reviews/schedules", {
    method: "POST", body: JSON.stringify(input),
  });
}
export type ReviewScheduleModelPreview = {
  fingerprint: string; target: DecisionModelPreview["target"]; days: number;
  fields: string[]; next_period: string;
};
export function previewReviewScheduleModel(id: string, days: number) {
  return request<ReviewScheduleModelPreview>(`/personal/reviews/schedules/${id}/model-consent?days=${days}`);
}
export function saveReviewScheduleModel(id: string, preview: ReviewScheduleModelPreview) {
  return request<{ authorized_until: string }>(`/personal/reviews/schedules/${id}/model-consent?days=${preview.days}`, {
    method: "POST", body: JSON.stringify({
      request_key: crypto.randomUUID(), fingerprint: preview.fingerprint, confirmed: true,
    }),
  });
}
export function revokeReviewScheduleModel(id: string) {
  return request<{ authorized_until: null }>(`/personal/reviews/schedules/${id}/model-consent`, {
    method: "DELETE",
  });
}
export function createReview(input: {
  request_key: string; period_type: "week" | "month" | "year"; period_start: string;
  findings: string; next_adjustment?: string; status?: string;
}) {
  return request<PeriodicReview>("/personal/reviews", {
    method: "POST", body: JSON.stringify(input),
  });
}
export function reviseReview(id: string, input: {
  request_key: string; findings: string; next_adjustment?: string; status?: string;
}) {
  return request<PeriodicReview>(`/personal/reviews/${id}/revision`, {
    method: "POST", body: JSON.stringify(input),
  });
}
export function listArtifacts() {
  return request<PersonalArtifact[]>("/personal/artifacts");
}
export type PersonalTimelineKind =
  | "record" | "claim" | "target" | "decision" | "progress" | "week_progress" | "review" | "career";
export type PersonalTimelineItem = {
  id: string; kind: PersonalTimelineKind; day: string | null; text: string;
  source_id: string; week: string | null;
  time_basis?: "planned" | "recorded";
  period_label?: string | null;
  source_refs?: string[];
};
export function listPersonalTimeline(query: URLSearchParams, signal?: AbortSignal) {
  return request<{ items: PersonalTimelineItem[]; next_cursor: string | null }>(
    `/personal/timeline?${query}`, { signal },
  );
}
export type ContextSelection = {
  claim_ids: string[]; goal_ids: string[]; decision_ids: string[]; review_id: string | null;
  claim_versions?: Record<string, number>;
};
export function previewContextPack(selection: ContextSelection) {
  return request<{ markdown: string; preview_hash: string }>("/personal/artifacts/context-preview", {
    method: "POST", body: JSON.stringify(selection),
  });
}
export function generateArtifact(input: {
  request_key: string; artifact_type: string; title: string;
  review_id?: string | null; privacy_scope?: string;
  context_selection?: ContextSelection; preview_hash?: string;
}) {
  return request<PersonalArtifact>("/personal/artifacts", {
    method: "POST", body: JSON.stringify(input),
  });
}
export function editArtifact(id: string, input: { content: { markdown: string }; title?: string }) {
  return request<PersonalArtifact>(`/personal/artifacts/${id}`, {
    method: "PATCH", body: JSON.stringify(input),
  });
}
export function exportArtifactText(id: string, format: "md" | "json" = "md") {
  return requestText(`/personal/artifacts/${id}/export?format=${format}`);
}
export function deleteArtifact(id: string) {
  return request<void>(`/personal/artifacts/${id}`, { method: "DELETE" });
}
export function previewMigration(input: {
  request_key: string; schema_version: string; payload: Record<string, unknown>;
}) {
  return request<MigrationBatch>("/personal/migrations/preview", {
    method: "POST", body: JSON.stringify(input),
  });
}
export function listMigrations() {
  return request<MigrationBatch[]>("/personal/migrations");
}
export function commitMigration(id: string) {
  return request<MigrationBatch>(`/personal/migrations/${id}/commit`, { method: "POST" });
}

export async function personalArchiveRequest<T>(path: string, options?: RequestInit) {
  const response = await localPersonalFetch(path, options);
  return response.status === 204 ? undefined as T : response.json() as Promise<T>;
}

export async function personalArchivePost<T>(path: string, body: unknown) {
  return personalArchiveRequest<T>(path, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });
}
