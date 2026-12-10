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
  kind: "chat_message" | "import_item" | "record" | "interview_answer";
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

export type JobPreview = {
  fingerprint: string;
  level: string;
  purpose: string;
  target_count: number;
  segment_count: number;
  budget: number;
  pipeline_version: string;
  model_fingerprint: string;
  excluded: string[];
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

export function controlJob(id: string, action: "pause" | "resume" | "cancel") {
  return personalArchivePost<Job>(`${ROOT}/jobs/${encodeURIComponent(id)}/control`, { action });
}

export function reauthorizeJob(
  id: string,
  input: JobInput & { request_key: string; fingerprint: string },
) {
  return personalArchivePost<Job>(
    `${ROOT}/jobs/${encodeURIComponent(id)}/reauthorize`, input,
  );
}

export async function sha256(value: string): Promise<string> {
  const bytes = new TextEncoder().encode(value);
  const digest = await crypto.subtle.digest("SHA-256", bytes);
  return Array.from(new Uint8Array(digest), (item) => item.toString(16).padStart(2, "0")).join("");
}
