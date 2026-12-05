// Helpers for keeping an Agent personal-source preview bound to its context.

export type SelectionLike = {
  purpose?: string;
  record_ids?: string[];
  claim_ids?: string[];
  claim_versions?: Record<string, number>;
  goal_ids?: string[];
  decision_ids?: string[];
  career_entry_ids?: string[];
  ledger_week?: string;
};

const ID_FIELDS = [
  "record_ids", "claim_ids", "goal_ids", "decision_ids", "career_entry_ids",
] as const;

/** A stable, order-independent digest of a personal-source selection. */
export function selectionKey(selection: SelectionLike): string {
  const normalized = {
    purpose: selection.purpose ?? "self",
    ledger_week: selection.ledger_week ?? null,
    claim_versions: Object.entries(selection.claim_versions ?? {}).sort(([a], [b]) => a.localeCompare(b)),
    ids: Object.fromEntries(ID_FIELDS.map((field) => [
      field, [...new Set(selection[field] ?? [])].sort(),
    ])),
  };
  return JSON.stringify(normalized);
}

/** A preview is only usable while session, account, selection and TTL still match. */
export function previewStillValid(
  preview: {
    sessionId: string; userId: string; selectionKey: string; createdAt: number;
  } | null,
  current: { sessionId: string; userId: string; selection: SelectionLike },
  now: number = Date.now(),
): boolean {
  if (!preview) return false;
  if (preview.sessionId !== current.sessionId) return false;
  if (preview.userId !== current.userId) return false;
  if (preview.selectionKey !== selectionKey(current.selection)) return false;
  // Server authorizes a selection for at most 15 minutes; expire the UI a little earlier.
  return now - preview.createdAt < 14 * 60 * 1000;
}
