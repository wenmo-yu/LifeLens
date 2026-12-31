import assert from "node:assert/strict";
import { describe, it } from "node:test";
import {
  claimStatus, claimText, groupClaims, previewSummary, specHighlights,
} from "./profile-s2.ts";

const claim = (overrides = {}) => ({
  id: "c1",
  revision: 1,
  subject_key: "self_report.import",
  kind: "self_report",
  value: { text: "我在准备一次复盘" },
  valid_from: null,
  valid_to: null,
  date_precision: "unknown",
  known_from: "2026-12-02T00:00:00Z",
  known_to: null,
  approval_status: "proposed",
  privacy_scope: "sensitive",
  source_refs: ["import:batch:msg"],
  excerpt: "我在准备一次复盘",
  ...overrides,
});

describe("S2 personal profile views", () => {
  it("shows claim text and approval status in Chinese", () => {
    assert.equal(claimText(claim()), "我在准备一次复盘");
    assert.equal(claimText(claim({ value: { focus: "planning" }, excerpt: "计划" })), "计划");
    assert.equal(claimStatus(claim()), "待确认");
    assert.equal(claimStatus(claim({ approval_status: "confirmed" })), "已确认");
  });

  it("groups claims by subject key without mutating the input", () => {
    const claims = [
      claim({ id: "b" }),
      claim({ id: "a", subject_key: "preferences.learning_method" }),
      claim({ id: "c" }),
    ];
    const groups = groupClaims(claims);
    assert.deepEqual(groups.map((group) => group.key), ["preferences.learning_method", "self_report.import"]);
    assert.deepEqual(groups[1].items.map((item) => item.id), ["b", "c"]);
    assert.equal(claims[0].id, "b");
  });

  it("summarizes import preview and personal specification", () => {
    const summary = previewSummary({
      format: "chat",
      conversation_count: 1,
      message_count: 3,
      user_count: 1,
      roles: ["assistant", "user"],
      branches: ["current", "alternate"],
      unsupported: [],
    });
    assert.match(summary, /1 个会话 · 3 条消息 · 1 条用户消息/);
    assert.match(summary, /current、alternate/);
    assert.match(
      specHighlights({ confirmed: [claim()], unknown_start: [claim()], source_count: 2 }),
      /已确认 1 条 · 生效日期未知 1 条 · 来源 2 个/,
    );
  });
});
