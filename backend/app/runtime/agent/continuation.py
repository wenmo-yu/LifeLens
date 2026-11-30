"""One durable continuation per run, including a reader for older run rows."""


def read(payload: dict) -> dict:
    current = payload.get("continuation")
    if isinstance(current, dict):
        return current
    if tool := payload.get("pending_tool"):
        return {"kind": "waiting_approval", "tool": tool, "round": payload.get("pending_turn")}
    if approval_id := payload.get("approval_requested"):
        return {"kind": "waiting_approval", "tool": {"approval_id": approval_id}}
    if experts := payload.get("pending_delegation"):
        return {"kind": "waiting_experts", **experts}
    if checkpoint := payload.get("runner_checkpoint"):
        return {"kind": "model_checkpoint", "checkpoint": checkpoint}
    return {}


def replace(payload: dict, continuation: dict) -> dict:
    state = dict(payload)
    for key in (
        "pending_tool", "pending_turn", "pending_delegation", "approval_requested",
        "runner_checkpoint", "model_inflight",
    ):
        state.pop(key, None)
    state["continuation"] = continuation
    return state
