// R02: an authorisation may only submit the exact preview the user reviewed.
// The session is immutable: selection, recipient, purpose, budget and request
// key are frozen together, and a stale/out-of-order response is discarded.

export type PreviewScope = {
  refs: readonly unknown[];
  level: string;
  purpose: string;
  mode: string;
  budget: number;
  topicId?: string | null;
};

export type ImmutablePreview<TInput, TPreview> = {
  id: string;
  scopeKey: string;
  requestKey: string;
  fingerprint: string;
  input: TInput;
  preview: TPreview;
  recipient: string | null;
  previewedAt: number;
  jobId: string | null;
  revision: number | null;
};

/** Stable, order-independent identity of the scope a preview was built from. */
export function scopeKey(scope: PreviewScope): string {
  const refs = [...scope.refs].map((ref) => JSON.stringify(ref)).sort();
  return JSON.stringify({
    refs,
    level: scope.level,
    purpose: scope.purpose,
    mode: scope.mode,
    budget: scope.budget,
    topicId: scope.topicId ?? null,
  });
}

export function createImmutablePreview<TInput extends PreviewScope, TPreview>(
  input: TInput,
  preview: TPreview,
  requestKey: string,
  id: string,
  now: number = Date.now(),
  extra: { fingerprint: string; recipient?: string | null; jobId?: string | null; revision?: number | null } = {
    fingerprint: "",
  },
): ImmutablePreview<TInput, TPreview> {
  return {
    id,
    scopeKey: scopeKey(input),
    requestKey,
    fingerprint: extra.fingerprint,
    input,
    preview,
    recipient: extra.recipient ?? null,
    previewedAt: now,
    jobId: extra.jobId ?? null,
    revision: extra.revision ?? null,
  };
}

/**
 * A preview is submit-able only when the current selection still matches the
 * frozen scope, the server actually returned a fingerprint, and the short
 * authorisation window has not elapsed. Nothing is recomputed on submit.
 */
export function isPreviewUsable<TInput extends PreviewScope, TPreview>(
  session: ImmutablePreview<TInput, TPreview> | null,
  current: PreviewScope,
  now: number = Date.now(),
  ttlMs: number = 14 * 60 * 1000,
): boolean {
  if (!session) return false;
  if (!session.fingerprint || !session.requestKey) return false;
  if (session.scopeKey !== scopeKey(current)) return false;
  return now - session.previewedAt < ttlMs && now >= session.previewedAt - 60_000;
}

/** Late responses from an older preview request must never replace the panel. */
export function isFreshResponse(responseSeq: number, currentSeq: number): boolean {
  return responseSeq === currentSeq;
}
