import { personalArchiveRequest } from "./api";

export type ConversationKind = "direct" | "group" | "unknown";
export type Scan = {
  id: string; expires_at: string; session_count: number; files: string[];
  warnings: { file: string; reason: string }[];
};
export type ScannedSession = {
  key: string; title: string; kind: ConversationKind; platform: string; count: number;
  participants: { id: string; name: string }[];
};
export type DateWindow = { since: string | null; until: string | null; include_undated: boolean };
export type ArchiveSelection = DateWindow & {
  scan_id: string; sessions: string[]; selves: Record<string, string>;
  kinds: string[]; include_groups: boolean;
};
export type ImportPreview = {
  selected: number; new: number; duplicate: number; conflict: number; blocked: number;
  undated: number; unknown_sender: number; without_stable_id: number;
  fingerprint: string; time_zone: string;
  samples: { conversation: string; sender: string | null; text: string; kind: string; occurred_at: string | null }[];
};
export type ArchiveBatch = {
  id: string; account: string; time_zone: string; files: string[]; created_at: string;
  summary: Pick<ImportPreview, "new" | "duplicate" | "conflict" | "blocked">;
};
export type ImportJob = {
  id: string; account: string; time_zone: string; status: string; filenames: string[];
  byte_count: number; message_count: number; cursor: number; error: string | null;
  revision: number; expires_at: string; created_at: string;
  warnings: { file: string; reason: string }[];
};
export type StagedMessage = {
  id: string; session_key: string; title: string; ordinal: number; sender: string | null;
  sender_name: string | null; occurred_at: string | null; message_type: string; text: string;
  reply_to: string | null; format: string; format_version: string; imported: boolean;
  kind: string;
};
export type Conversation = {
  id: string; title: string; kind: ConversationKind; platform: string; account: string;
  self_confirmed: boolean; revision: number;
};
export type ArchiveMessage = {
  id: string; sender: string | null; kind: string; text: string; self: boolean;
  occurred_at: string | null; stable_id: boolean;
};
export type AnalysisSelection = DateWindow & { session_id: string; time_zone: string; budget: number };
type Target = { model: string; provider: string; endpoint: string };
export type AnalysisPreview = {
  fingerprint: string; target: Target; eligible: number; selected: number; omitted: number;
  estimated_reserve: number; budget: number; shards: number; purpose: string;
  samples: { message_id: string; text: string }[];
};
export type AnalysisRun = {
  id: string; status: string; shards: number; progress: Record<string, number>; budget: number;
  charged: number; prompt_tokens: number; completion_tokens: number; unknown_usage: number;
  target: Target; error: string | null; expires_at: string; created_at: string; session_id: string;
};
export type AnalysisJobSelection = DateWindow & {
  session_ids: string[]; time_zone: string; budget: number;
  mode: "quick" | "incremental" | "full"; strategy?: "time" | "balanced";
};
export type AnalysisJob = {
  id: string; status: string; revision: number; budget: number; reserved: number;
  charged: number; usage_unknown: number; purpose: string; selection: Record<string, unknown>;
  target: Record<string, unknown>; error: string | null; created_at: string;
  expires_at: string; progress: Record<string, number>; sessions: number;
  execution_status?: string; review_status?: string; budget_status?: string;
  allowed_actions?: string[]; remaining?: number; processed_messages?: number;
  actions?: Record<string, string>;
};
export type AnalysisJobSession = {
  session_id: string; child_run_id: string; status: string;
  counts: Record<string, number>; allocation: number; identity_revision: number;
};
export type CoverageItem = {
  id: string; session_id: string; message_id: string; status: string;
  policy_version: string; model_identity: string; analysis_type: string;
};
export type Insight = {
  id: string; kind: string; statement: string; limitation: string; status: string; revision: number;
  level?: string; temporal_scope?: string | null; scene_scope?: string | null;
  evidence_revision?: number; counter_evidence_count?: number;
  claim_id: string | null; evidence_count: number; targets: { kind: string; id: string }[];
  history: { revision: number; statement: string; status: string; known_at: string }[];
};
export type Citation = {
  message_id: string; session_id: string; quote: string; offset: number; occurred_at: string | null;
};

function post<T>(url: string, body: unknown) {
  return personalArchiveRequest<T>(url, { method: "POST", body: JSON.stringify(body) });
}
export function scanFiles(form: FormData) {
  return personalArchiveRequest<Scan>("/conversations/scan", { method: "POST", body: form });
}
export function listScanned(id: string, params: URLSearchParams, signal?: AbortSignal) {
  return personalArchiveRequest<{ total: number; items: ScannedSession[] }>(
    `/conversations/scans/${id}/sessions?${params}`, { signal },
  );
}
export function discardScan(id: string) {
  return personalArchiveRequest<void>(`/conversations/scans/${id}`, { method: "DELETE" });
}
export function previewArchive(selection: ArchiveSelection) {
  return post<ImportPreview>("/conversations/preview", selection);
}
export function saveArchive(selection: ArchiveSelection, fingerprint: string, request_key: string) {
  return post<ArchiveBatch>("/conversations/imports", { selection, fingerprint, request_key });
}
export function createImportJob(form: FormData) {
  return personalArchiveRequest<ImportJob>("/conversations/import-jobs", { method: "POST", body: form });
}
export function listImportJobs(offset: number, signal?: AbortSignal) {
  return personalArchiveRequest<ImportJob[]>(`/conversations/import-jobs?offset=${offset}`, { signal });
}
export function readImportJob(id: string, signal?: AbortSignal) {
  return personalArchiveRequest<ImportJob>(`/conversations/import-jobs/${id}`, { signal });
}
export function listStagedMessages(id: string, offset: number, signal?: AbortSignal) {
  return personalArchiveRequest<{ total: number; next_offset: number | null; items: StagedMessage[] }>(
    `/conversations/import-jobs/${id}/items?offset=${offset}`, { signal },
  );
}
export function cancelImportJob(id: string, revision: number) {
  return personalArchiveRequest<ImportJob>(`/conversations/import-jobs/${id}/cancel?revision=${revision}`,
    { method: "POST" });
}
export type ImportSelection = {
  sessions: string[]; selves: Record<string, string>;
  kinds?: string[]; include_groups?: boolean;
  since?: string | null; until?: string | null; include_undated?: boolean;
};
export type ImportJobPreview = {
  fingerprint: string; selected: number; unknown_date: number;
  conflicts: number; sessions: string[]; selves: Record<string, string>;
};
export function previewImportJob(id: string, selection: ImportSelection) {
  return personalArchiveRequest<ImportJobPreview>(`/conversations/import-jobs/${id}/preview`,
    { method: "POST", body: JSON.stringify(selection) });
}
export function commitImportJob(id: string, fingerprint: string, requestKey: string) {
  return personalArchiveRequest<{ batch_id: string; published: number; replayed: boolean }>(
    `/conversations/import-jobs/${id}/commit`,
    { method: "POST", body: JSON.stringify({ fingerprint, request_key: requestKey }) },
  );
}
export function confirmIdentity(session: string, rawSender: string, confirmedAs: "self" | "other" | "unknown", reason: string) {
  return personalArchiveRequest<{ affected_messages: number; identity_revision: number }>(
    `/conversations/${session}/identity/confirm`,
    { method: "POST", body: JSON.stringify({ raw_sender: rawSender, confirmed_as: confirmedAs, reason }) },
  );
}
export function listArchiveBatches(offset: number, signal?: AbortSignal) {
  return personalArchiveRequest<ArchiveBatch[]>(`/conversations/imports?offset=${offset}`, { signal });
}
export function archiveImpact(id: string, withdraw = false) {
  return personalArchiveRequest<{ lost: number; retained: number }>(
    `/conversations/imports/${id}${withdraw ? "" : "/withdrawal"}`, { method: withdraw ? "DELETE" : "GET" },
  );
}
export function listConversations(query: string, offset: number, signal?: AbortSignal) {
  return personalArchiveRequest<Conversation[]>(
    `/conversations?q=${encodeURIComponent(query)}&offset=${offset}`, { signal },
  );
}
export function listArchiveMessages(id: string, params: URLSearchParams, signal?: AbortSignal) {
  return personalArchiveRequest<{ items: ArchiveMessage[]; next_cursor: string | null }>(
    `/conversations/${id}/messages?${params}`, { signal },
  );
}
export function readArchiveMessage(session: string, id: string, signal?: AbortSignal) {
  return personalArchiveRequest<ArchiveMessage & { sources: { batch_id: string; locator: string }[] }>(
    `/conversations/${session}/messages/${id}`, { signal },
  );
}
export function forgetArchiveMessage(session: string, id: string) {
  return personalArchiveRequest<void>(`/conversations/${session}/messages/${id}`, { method: "DELETE" });
}
export function previewAnalysis(selection: AnalysisSelection) {
  return post<AnalysisPreview>("/analysis/preview", selection);
}
export function startAnalysis(selection: AnalysisSelection, fingerprint: string, request_key: string) {
  return post<AnalysisRun>("/analysis/runs", { selection, fingerprint, request_key, confirmed: true });
}
export function listAnalysis(offset: number, signal?: AbortSignal) {
  return personalArchiveRequest<AnalysisRun[]>(`/analysis/runs?offset=${offset}`, { signal });
}
export function changeAnalysis(id: string, action: "pause" | "resume" | "cancel" | "retry") {
  return personalArchiveRequest<AnalysisRun>(`/analysis/runs/${id}/${action}`, { method: "POST" });
}
export function previewAnalysisJob(selection: AnalysisJobSelection) {
  return post<{
    fingerprint: string; selected: number; eligible: number; omitted: number;
    estimated_reserve: number; budget: number; shards: number;
    sessions: { session_id: string; title: string; selected: number; covered: number }[];
  }>("/analysis/jobs/preview", selection);
}
export function startAnalysisJob(
  selection: AnalysisJobSelection, fingerprint: string, request_key: string,
) {
  return post<AnalysisJob>("/analysis/jobs", {
    selection, fingerprint, request_key, confirmed: true,
  });
}
export function listAnalysisJobs(offset: number, signal?: AbortSignal) {
  return personalArchiveRequest<AnalysisJob[]>(`/analysis/jobs?offset=${offset}`, { signal });
}
export function listAnalysisJobSessions(id: string, signal?: AbortSignal) {
  return personalArchiveRequest<{ items: AnalysisJobSession[] }>(
    `/analysis/jobs/${id}/sessions`, { signal },
  );
}
export function changeAnalysisJob(id: string, action: "pause" | "resume" | "cancel" | "retry") {
  return personalArchiveRequest<AnalysisJob>(`/analysis/jobs/${id}/${action}`, { method: "POST" });
}
export function listCoverage(offset: number, signal?: AbortSignal) {
  return personalArchiveRequest<{
    total: number; next_offset: number | null; items: CoverageItem[];
  }>(`/analysis/coverage?offset=${offset}`, { signal });
}
export function synthesizeTopic(topicKey: string) {
  return post<{ status: string; id: string; level: string; evidence_count: number }>(
    `/insights/topics/${encodeURIComponent(topicKey)}/synthesize`, {},
  );
}
export function listSynthesis(offset: number, signal?: AbortSignal) {
  return personalArchiveRequest<{
    total: number; next_offset: number | null;
    items: { id: string; statement: string; status: string; level: string; topic_key: string }[];
  }>(`/insights/synthesis?offset=${offset}`, { signal });
}
export type TimelineEntry = {
  claim_id: string; revision: number; statement: string;
  observed_at: string | null; known_at: string | null; state: string;
  support: string[]; counter: { claim_id: string; revision: number; statement: string }[];
  supersedes: string | null;
  scope: { valid_from: string | null; valid_to: string | null; date_precision: string };
  unknowns: string[];
};
export type TopicTimeline = {
  level: string; pipeline: string; is_semantic_synthesis: boolean; note: string;
  total_topics: number; next_offset: number | null;
  topics: { topic_key: string; entry_count: number; entries: TimelineEntry[] }[];
};
export function listTopicTimeline(offset: number, signal?: AbortSignal) {
  return personalArchiveRequest<TopicTimeline>(`/insights/topic-timeline?offset=${offset}`, { signal });
}
export type InterviewCandidate = {
  question_id: string; question_version: number; pipeline: string; topic_key: string;
  trigger: string; prompt: string; cognition_revision: number;
  evidence_refs: string[]; statements: string[];
};
export type InterviewCandidates = {
  level: string; pipeline: string; is_semantic_synthesis: boolean; note: string;
  total: number; next_offset: number | null; candidates: InterviewCandidate[];
};
export function listInterviewCandidates(offset: number, signal?: AbortSignal) {
  return personalArchiveRequest<InterviewCandidates>(
    `/insights/interview-candidates?offset=${offset}`, { signal },
  );
}
export function listInsights(status: string, offset: number, signal?: AbortSignal) {
  return personalArchiveRequest<Insight[]>(`/insights?status=${status}&offset=${offset}`, { signal });
}
export function readInsightEvidence(id: string, offset: number, signal?: AbortSignal) {
  return personalArchiveRequest<Citation[]>(`/insights/${id}/evidence?offset=${offset}`, { signal });
}
export function decideInsight(id: string, input: {
  revision: number; status: "confirmed" | "rejected" | "withdrawn"; statement?: string;
  purposes?: string[];
}) {
  return post<Insight>(`/insights/${id}/decision`, input);
}

export function listRelatedInsights(id: string, signal?: AbortSignal) {
  return personalArchiveRequest<{ id: string; statement: string; status: string; occurred_at: string | null }[]>(
    `/insights/${id}/related`, { signal },
  );
}

export function projectInsight(id: string, input: {
  revision: number; kind: "goal" | "career"; title: string; target_date?: string | null;
}) {
  return post<{ kind: string; id: string }>(`/insights/${id}/projection`, input);
}

export type InboxItem = {
  type: string; id: string; revision: number; title: string; reason: string;
  source: string; purpose: string; status: string; action_url: string; created_at: string | null;
};
export function listInbox(offset: number, signal?: AbortSignal) {
  return personalArchiveRequest<{
    total: number; next_offset: number | null; items: InboxItem[];
  }>(`/inbox?offset=${offset}`, { signal });
}
export function inboxCounts(signal?: AbortSignal) {
  return personalArchiveRequest<{ total: number; by_type: Record<string, number> }>(
    "/inbox/counts", { signal },
  );
}

export const conversationLabels = { direct: "单聊", group: "群聊", unknown: "会话类型未知" };
export const messageLabels: Record<string, string> = {
  text: "文字", image: "图片", voice: "语音", video: "视频", file: "文件", emoji: "表情",
  link: "链接", reply: "引用回复", forward: "转发", system: "系统", unknown: "未知类型",
};
export const localZone = () => Intl.DateTimeFormat().resolvedOptions().timeZone || "Asia/Shanghai";
export function formatChatTime(value: string | null, zone: string) {
  if (!value) return "日期未知";
  try {
    return new Intl.DateTimeFormat("zh-CN", { dateStyle: "medium", timeStyle: "short", timeZone: zone })
      .format(new Date(value));
  } catch {
    return value;
  }
}
export function describe(error: unknown) {
  return error instanceof Error ? error.message : "操作失败，请重试。";
}
