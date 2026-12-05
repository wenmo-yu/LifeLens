import assert from "node:assert/strict";
import test from "node:test";
import { selectionKey, previewStillValid } from "./agent-preview.ts";

test("selectionKey is stable across order and duplicates", () => {
  const a = selectionKey({ purpose: "self", record_ids: ["b", "a", "a"] });
  const b = selectionKey({ record_ids: ["a", "b"], purpose: "self" });
  assert.equal(a, b);
});

test("selectionKey changes when purpose, ids or ledger change", () => {
  const base = { purpose: "self", record_ids: ["a"], ledger_week: "2026-11-23" };
  assert.notEqual(selectionKey(base), selectionKey({ ...base, purpose: "planning" }));
  assert.notEqual(selectionKey(base), selectionKey({ ...base, record_ids: ["b"] }));
  assert.notEqual(selectionKey(base), selectionKey({ ...base, ledger_week: "2026-11-30" }));
  assert.notEqual(
    selectionKey({ claim_ids: ["a"], claim_versions: { a: 1 } }),
    selectionKey({ claim_ids: ["a"], claim_versions: { a: 2 } }),
  );
});

test("preview expires on session, account, selection change or TTL", () => {
  const now = 1_000_000;
  const current = { sessionId: "s1", userId: "u1", selection: { record_ids: ["a"] } };
  const preview = {
    sessionId: "s1", userId: "u1", selectionKey: selectionKey(current.selection), createdAt: now,
  };
  assert.equal(previewStillValid(preview, current, now), true);
  assert.equal(previewStillValid(preview, { ...current, sessionId: "s2" }, now), false);
  assert.equal(previewStillValid(preview, { ...current, userId: "u2" }, now), false);
  assert.equal(
    previewStillValid(preview, { ...current, selection: { record_ids: ["b"] } }, now), false,
  );
  assert.equal(previewStillValid(preview, current, now + 15 * 60 * 1000), false);
});
