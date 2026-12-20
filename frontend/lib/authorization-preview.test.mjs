import assert from "node:assert/strict";
import test from "node:test";
import {
  createImmutablePreview, isFreshResponse, isPreviewUsable, scopeKey,
} from "./authorization-preview.ts";

const scope = {
  refs: ["b", "a"], level: "L1", purpose: "self", mode: "incremental", budget: 4000,
};

test("scopeKey is order-independent and binds recipient-adjacent scope", () => {
  assert.equal(scopeKey(scope), scopeKey({ ...scope, refs: ["a", "b"] }));
  assert.notEqual(scopeKey(scope), scopeKey({ ...scope, budget: 2000 }));
  assert.notEqual(scopeKey(scope), scopeKey({ ...scope, purpose: "planning" }));
  assert.notEqual(scopeKey(scope), scopeKey({ ...scope, topicId: "t1" }));
});

test("submit uses frozen request key and fingerprint only while scope still matches", () => {
  const now = 1_000_000;
  const session = createImmutablePreview(
    scope, { fingerprint: "f" }, "request-1", "preview-1", now,
    { fingerprint: "f", recipient: "model-a" },
  );
  assert.equal(session.requestKey, "request-1");
  assert.equal(session.fingerprint, "f");
  assert.equal(isPreviewUsable(session, scope, now), true);
  assert.equal(isPreviewUsable(session, { ...scope, refs: ["c"] }, now), false);
  assert.equal(isPreviewUsable(session, scope, now + 15 * 60 * 1000), false);
  assert.equal(isPreviewUsable(null, scope, now), false);
});

test("late or out-of-order preview responses are discarded", () => {
  assert.equal(isFreshResponse(1, 2), false);
  assert.equal(isFreshResponse(2, 2), true);
});
