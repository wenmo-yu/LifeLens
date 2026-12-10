"use client";

import { personalArchiveRequest, personalArchivePost } from "./api";

const ROOT = "/personal/intelligence";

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
