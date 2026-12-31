export type S2Claim = {
  id: string;
  revision: number;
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
  source_refs: string[];
  excerpt: string;
};

export type S2Preview = {
  format: string;
  conversation_count: number;
  message_count: number;
  user_count: number;
  roles: string[];
  branches: string[];
  unsupported: string[];
};

const STATUS: Record<string, string> = {
  proposed: "待确认",
  confirmed: "已确认",
  rejected: "已拒绝",
  superseded: "已被修订",
  withdrawn: "已撤回",
};

export function claimText(claim: S2Claim): string {
  const text = claim.value.text;
  if (typeof text === "string" && text.trim()) return text;
  return claim.excerpt || JSON.stringify(claim.value);
}

export function claimStatus(claim: S2Claim): string {
  return STATUS[claim.approval_status] ?? claim.approval_status;
}

export function groupClaims<T extends S2Claim>(claims: T[]): Array<{ key: string; items: T[] }> {
  const groups = new Map<string, T[]>();
  for (const claim of [...claims].sort((a, b) => a.subject_key.localeCompare(b.subject_key))) {
    const items = groups.get(claim.subject_key) ?? [];
    items.push(claim);
    groups.set(claim.subject_key, items);
  }
  return [...groups.entries()].map(([key, items]) => ({ key, items }));
}

export function previewSummary(preview: S2Preview): string {
  const roles = preview.roles.length ? preview.roles.join("、") : "未识别";
  const branches = preview.branches.length ? preview.branches.join("、") : "无";
  return `${preview.conversation_count} 个会话 · ${preview.message_count} 条消息 · ${preview.user_count} 条用户消息；角色：${roles}；分支：${branches}`;
}

export function specHighlights(spec: {
  confirmed: S2Claim[];
  unknown_start: S2Claim[];
  source_count: number;
}): string {
  return `已确认 ${spec.confirmed.length} 条 · 生效日期未知 ${spec.unknown_start.length} 条 · 来源 ${spec.source_count} 个`;
}
