"""M1 unified capability gate (§5.2).

One fail-closed decision shared by API, preview, dispatch, retry and settle.
L0 (manual) and L1 (experimental verbatim quote) are always available. L2 needs
a target-bound, complete and passing extraction report; L3 (multi-evidence
semantic synthesis) needs a separate target-bound synthesis report. Absence of
a report must never silently authorise L2/L3, and a local grouping must never
be relabelled as semantic synthesis.
"""

from __future__ import annotations

from app.evaluation import chat_insight_eval as evaluation

L3_REASON = "L3_requires_passing_synthesis_report"


class CapabilityError(ValueError):
    pass


def require_capability(
    target: dict,
    level: str,
    *,
    report: dict | None = None,
    allow_test_report: bool = False,
) -> bool:
    if level in ("L0", "L1"):
        return True
    if level == "L3":
        report = report if report is not None else evaluation.load_synthesis_report()
        if report is None:
            raise CapabilityError("缺少合格语义综合评测报告，L3 不可用")
        if report.get("target_fingerprint") != evaluation.target_fingerprint(target):
            raise CapabilityError("语义综合报告与当前模型目标不匹配")
        if not evaluation._passed_synthesis(report, target):
            raise CapabilityError("当前模型未通过 L3 质量门禁")
        return True
    if level != "L2":
        raise CapabilityError("未知的能力等级")
    report = report if report is not None else evaluation.load_report()
    if report is None:
        # M1 fail-closed: no report means L2 is not authorised.
        raise CapabilityError("缺少合格评测报告，L2 不可用")
    if report.get("target_fingerprint") != evaluation.target_fingerprint(target):
        raise CapabilityError("评测报告与当前模型目标不匹配")
    if not evaluation._passed(report, "L2", target):
        raise CapabilityError("当前模型未通过 L2 质量门禁")
    return True


def capability_snapshot(target: dict | None = None, *, report: dict | None = None) -> list[dict]:
    """Report the actual runtime levels with reasons for the UI."""
    result = [
        {"level": "L0", "available": True, "reason_code": None},
        {"level": "L1", "available": True, "reason_code": None},
    ]
    try:
        require_capability(target or {}, "L2", report=report)
        result.append({"level": "L2", "available": True, "reason_code": None})
    except CapabilityError as exc:
        result.append({"level": "L2", "available": False, "reason_code": str(exc)})
    try:
        require_capability(target or {}, "L3", report=report)
        result.append({"level": "L3", "available": True, "reason_code": None})
    except CapabilityError as exc:
        result.append({"level": "L3", "available": False, "reason_code": str(exc)})
    return result
