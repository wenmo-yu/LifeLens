"use client";

import { personalArchiveRequest, personalArchivePost } from "./api";

// personalArchiveRequest prepends /api/v1/personal; keep this path relative to it.
const ROOT = "/intelligence";

export type Finding = {
  id: string;
  revision: number;
  status: string;
  statement: string;
  category: string;
  modality: string;
  quality_state: string;
  applicability: string | null;
  scene_scope: string | null;
  statement_hash: string;
  evidence_revision: number;
  claim_id: string | null;
  citations: {
    source_kind: string;
    source_id: string;
    source_version: string;
    span_start: number;
    span_end: number;
    span_hash: string;
    role: string;
  }[];
};

export type Capability = {
  level: "L0" | "L1" | "L2" | "L3";
  available: boolean;
  reason_code: string | null;
};

export type SourceRef = {
  kind: "chat_message" | "import_item" | "record" | "interview_answer" | "review_feedback";
  source_id: string;
  source_version: string;
  span_start: number;
  span_end: number;
  span_hash: string;
  subject: "self";
  identity_revision?: number | null;
  role?: "support" | "counter";
};

export type DecisionInput = {
  request_key: string;
  expected_finding_revision: number;
  expected_statement_hash: string;
  decision: "confirm" | "reject" | "withdraw";
  approved_statement?: string;
  applicability?: "current" | "bounded" | "past_only" | "unknown";
  purposes?: ("self" | "planning" | "export")[];
};

export function listFindings(status?: string, signal?: AbortSignal) {
  const query = status ? `?status=${encodeURIComponent(status)}` : "";
  return personalArchiveRequest<Finding[]>(`${ROOT}/findings${query}`, { signal });
}

export function readFinding(id: string, signal?: AbortSignal) {
  return personalArchiveRequest<Finding>(
    `${ROOT}/findings/${encodeURIComponent(id)}`, { signal }
  );
}

export function decideFinding(id: string, input: DecisionInput) {
  return personalArchivePost<{
    finding_id: string;
    revision: number;
    status: string;
    claim_id: string | null;
    claim_version: number | null;
    replayed: boolean;
  }>(`${ROOT}/findings/${encodeURIComponent(id)}/decision`, input);
}

export function createManualFinding(input: {
  request_key: string;
  refs: SourceRef[];
  statement: string;
  category: string;
  modality?: string;
}) {
  return personalArchivePost<Finding>(`${ROOT}/findings/manual`, input);
}

export function listCapabilities(signal?: AbortSignal) {
  return personalArchiveRequest<Capability[]>(`${ROOT}/capabilities`, { signal });
}

export type PreviewSegment = {
  coverage_key: string | null;
  group_key: string | null;
  status: string;
  reason: string | null;
  shown: { input_id: string; role?: string; text: string }[];
  evidence_digest: string | null;
  outbound_digest: string | null;
  payload_digest: string | null;
  input_upper_bound: number;
  output_upper_bound: number;
  reserve_upper_bound: number;
};

export type JobPreview = {
  fingerprint: string;
  level: string;
  purpose: string;
  target_count: number;
  segment_count: number;
  budget: number;
  pipeline_version: string;
  model_fingerprint: string;
  mode: "quick" | "incremental" | "full";
  eligible: string[];
  selected: string[];
  omitted: { coverage_key: string; group_key: string; reason: string }[];
  excluded: string[];
  recipient: string | null;
  operation: string;
  expires_in_seconds: number;
  reserve_upper_bound: number;
  segments: PreviewSegment[];
};

export type Job = {
  id: string;
  fingerprint: string;
  level: string;
  execution_state: string;
  review_state: string;
  billing_state: string;
  budget: number;
  recipient: string | null;
  created_at: string;
};

export type JobUnit = {
  id: string;
  position: number;
  status: string;
  attempt_no: number;
  coverage_key: string;
  target_count: number;
};

export type JobInput = {
  refs: SourceRef[];
  level: "L0" | "L1" | "L2";
  purpose: "self" | "planning";
  mode: "quick" | "incremental" | "full";
  budget: number;
};

export function previewJob(input: JobInput) {
  return personalArchivePost<JobPreview>(`${ROOT}/jobs/preview`, input);
}

export function authorizeJob(input: JobInput & { request_key: string; fingerprint: string }) {
  return personalArchivePost<Job>(`${ROOT}/jobs`, input);
}

export function listJobs(signal?: AbortSignal) {
  return personalArchiveRequest<Job[]>(`${ROOT}/jobs`, { signal });
}

export function readJob(id: string, signal?: AbortSignal) {
  return personalArchiveRequest<Job>(`${ROOT}/jobs/${encodeURIComponent(id)}`, { signal });
}

export function readJobUnits(id: string, signal?: AbortSignal) {
  return personalArchiveRequest<JobUnit[]>(`${ROOT}/jobs/${encodeURIComponent(id)}/units`, { signal });
}

export function controlJob(id: string, action: "pause" | "resume" | "cancel" | "retry") {
  return personalArchivePost<Job>(`${ROOT}/jobs/${encodeURIComponent(id)}/control`, { action });
}

/** R02: preview comes from the target job's frozen scope, not the current form. */
export function previewReauthorizeJob(id: string) {
  return personalArchivePost<JobPreview & {
    job_id: string;
    revision: number;
    scope: JobInput;
  }>(`${ROOT}/jobs/${encodeURIComponent(id)}/reauthorize/preview`, {});
}

export function reauthorizeJob(
  id: string,
  input: JobInput & { request_key: string; fingerprint: string },
) {
  return personalArchivePost<Job>(
    `${ROOT}/jobs/${encodeURIComponent(id)}/reauthorize`, input,
  );
}

export type TopicSummary = {
  topic_id: string; label: string; revision: number; status: string;
  aliases: string[]; semantic_key: string | null;
};

export type TopicTimeline = {
  level: string; pipeline: string; is_semantic_synthesis: boolean;
  total_topics: number; next_offset: number | null;
  topics: {
    topic_key: string; label: string; entry_count: number;
    entries: {
      finding_id: string; claim_id: string | null; revision: number;
      statement: string; state: string; support: string[];
      counter: { claim_id: string; revision: number; statement: string }[];
      scope: { valid_from: string | null; valid_to: string | null; scene: string | null };
      unknowns: string[]; observed_at: string | null;
    }[];
  }[];
};

export type ChangeItem = {
  finding_id: string; revision: number; kind: string; statement: string;
  status: string; topic_id: string | null; changed_at: string | null;
  claim_id: string | null;
};

export type InterviewQuestion = {
  question_id: string; question_version: number; pipeline: string;
  topic_key: string; topic_id: string; topic_label: string; trigger: string; prompt: string;
  finding_ids: string[]; claim_ids: string[]; evidence_refs: string[];
  statements: string[];
  linked_question?: { interview_id: string; question_id: string; status: string } | null;
};

export function listTopics(signal?: AbortSignal) {
  return personalArchiveRequest<TopicSummary[]>(`${ROOT}/topics`, { signal });
}

export function topicTimeline(topicId: string, signal?: AbortSignal) {
  return personalArchiveRequest<TopicTimeline>(
    `${ROOT}/topics/${encodeURIComponent(topicId)}/timeline`, { signal }
  );
}

export function renameTopic(topicId: string, label: string, expectedRevision: number) {
  return personalArchivePost<{ topic_id: string; label: string; revision: number }>(
    `${ROOT}/topics/${encodeURIComponent(topicId)}/rename`,
    { label, expected_revision: expectedRevision },
  );
}

export function listChanges(signal?: AbortSignal) {
  return personalArchiveRequest<{
    total: number; next_offset: number | null;
    coverage: { success: number; stale: number; effects: number };
    items: ChangeItem[];
  }>(`${ROOT}/changes`, { signal });
}

export function listM2Synthesis(signal?: AbortSignal) {
  return personalArchiveRequest<{
    total: number; next_offset: number | null;
    items: {
      id: string; statement: string; status: string; level: string;
      topic_id: string | null; is_semantic_synthesis: boolean;
    }[];
  }>(`${ROOT}/synthesis`, { signal });
}

export function prepareSynthesis(topicId: string) {
  return personalArchivePost<{
    topic_id: string; topic_label: string; fingerprint: string; recipient: string;
    budget: number; support_count: number; counter_count: number;
    findings: unknown[]; is_semantic_synthesis: boolean; note: string;
    payload_digest?: string; evidence_digest?: string; evidence?: {
      input_id: string; role?: string; text: string;
    }[];
    input_upper_bound?: number; output_upper_bound?: number;
    reserve_upper_bound?: number; expires_in_seconds?: number;
  }>(`${ROOT}/synthesis/prepare`, { topic_id: topicId, level: "L3" });
}

export function createSynthesis(
  topicId: string, level: "local" | "L3", authorization?: { fingerprint: string; requestKey: string },
) {
  return personalArchivePost<{
    status?: string; id?: string; revision?: number; level?: string;
    topic_id?: string; support_count?: number; counter_count?: number;
    job_id?: string; fingerprint?: string; replayed?: boolean;
  }>(`${ROOT}/synthesis`, {
    topic_id: topicId, level,
    ...(level === "L3" && authorization
      ? { fingerprint: authorization.fingerprint, request_key: authorization.requestKey }
      : {}),
  });
}

export function listInterviewQuestions(signal?: AbortSignal) {
  return personalArchiveRequest<{
    total: number; next_offset: number | null; candidates: InterviewQuestion[];
  }>(`${ROOT}/interview/questions`, { signal }).then((value) => ({
    ...value,
    candidates: value.candidates.map((item) => ({ ...item, topic_key: item.topic_id })),
  }));
}

export function createActionDraft(input: {
  request_key: string;
  selection: { purpose: "self" | "planning" | "export"; claim_ids?: string[];
    claim_versions?: Record<string, number>; budget?: number };
  manifest_fingerprint: string;
  week_start: string;
  goal_ids: string[];
  actions: { title: string; goal_ids: string[]; planned_minutes: number;
    due_date?: string; expected_outcome?: string }[];
  revisions: { capacity_revision: number; ledger_revision: number;
    goal_revisions: Record<string, number> };
  generation_receipt?: { task_id?: string; attempt_id?: string; run_id?: string;
    adopted_refs?: { kind: string; source_id: string; source_version: string }[];
    suggestion_revision?: number };
}) {
  return personalArchivePost<{
    plan: { id: string; revision: number; status: string; review_state: string };
    provenance: string; evidence_refs: { kind: string; source_id: string; source_version: string }[];
  }>(`${ROOT}/action-drafts`, input);
}

export function activateActionDraft(input: {
  plan_id: string; revision: number;
  revisions: { capacity_revision: number; ledger_revision: number;
    goal_revisions: Record<string, number> };
  replaces?: string[];
}) {
  return personalArchivePost<{ plan: { id: string; status: string; review_state: string } }>(
    `${ROOT}/action-drafts/activate`, input,
  );
}

export function independentlyAdoptGoal(input: {
  request_key: string; original_goal_id: string; statement: string;
}) {
  return personalArchivePost<{
    provenance: string; goal: { id: string; status: string }; claim: { id: string };
  }>(`${ROOT}/goals/independently-adopt`, input);
}

export function recordReviewFeedback(input: {
  request_key: string; review_id: string; target_key: string;
  verdict: "useful" | "not_applicable"; reason: string; create_candidate?: boolean;
}) {
  return personalArchivePost<{
    feedback: { feedback_id: string; source_ref: string; finding_id: string | null };
    finding: { id: string; status: string } | null; replayed: boolean;
  }>(`${ROOT}/review-feedback`, input);
}

export function reviseReviewFeedback(feedbackId: string, input: {
  request_key: string; verdict: "useful" | "not_applicable"; reason: string;
}) {
  return personalArchivePost<{
    feedback: { feedback_id: string; revision: number; source_ref: string };
    finding: { id: string; status: string } | null; replayed: boolean;
  }>(`${ROOT}/review-feedback/${encodeURIComponent(feedbackId)}/revision`, input);
}

export function withdrawReviewFeedback(feedbackId: string) {
  return personalArchiveRequest<{
    feedback_id: string; withdrawn: boolean; revisions: number;
  }>(`${ROOT}/review-feedback/${encodeURIComponent(feedbackId)}`, {
    method: "DELETE",
  });
}

export function reviewChanges(reviewId?: string, signal?: AbortSignal) {
  const query = reviewId ? `?review_id=${encodeURIComponent(reviewId)}` : "";
  return personalArchiveRequest<{
    is_semantic_synthesis: boolean;
    cognition_changes: { finding_id: string; kind: string; statement: string }[];
    user_feedback: { feedback_id: string; verdict: string; reason: string }[];
    actual_logs: { id: string; date: string; actual_minutes: number | null }[];
  }>(`${ROOT}/review-changes${query}`, { signal });
}

export async function sha256(value: string): Promise<string> {
  const bytes = new TextEncoder().encode(value);
  const digest = await crypto.subtle.digest("SHA-256", bytes);
  return Array.from(new Uint8Array(digest), (item) => item.toString(16).padStart(2, "0")).join("");
}
