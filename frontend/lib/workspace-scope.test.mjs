import assert from "node:assert/strict";
import test from "node:test";
import { resetWorkspaceRequests, workspaceRequestSignal } from "./workspace-scope.ts";

test("workspace switch aborts the previous request and opens a clean scope", async () => {
  resetWorkspaceRequests();
  const oldSignal = workspaceRequestSignal();
  let aborted = false;
  oldSignal.addEventListener("abort", () => { aborted = true; }, { once: true });
  const staleRequest = new Promise((resolve, reject) => {
    const timer = setTimeout(() => resolve("stale response"), 400);
    oldSignal.addEventListener("abort", () => {
      clearTimeout(timer);
      reject(new DOMException("workspace switched", "AbortError"));
    }, { once: true });
  });
  assert.equal(oldSignal.aborted, false);

  resetWorkspaceRequests(); // same path used by token change / server switch
  assert.equal(aborted, true, "in-flight request must be fenced");
  await assert.rejects(staleRequest, { name: "AbortError" });

  const newSignal = workspaceRequestSignal();
  assert.equal(newSignal.aborted, false, "the new workspace keeps a usable scope");
  assert.notEqual(newSignal, oldSignal);
  await new Promise((resolve) => setTimeout(resolve, 450));
  assert.equal(oldSignal.aborted, true, "late response cannot re-enter the old scope");
});
