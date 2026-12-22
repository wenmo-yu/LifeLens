/** Per-workspace request fence: switching owner aborts responses from the old scope. */

let requestScope = new AbortController();

export function resetWorkspaceRequests() {
  requestScope.abort();
  requestScope = new AbortController();
}

export function workspaceRequestSignal() {
  return requestScope.signal;
}
