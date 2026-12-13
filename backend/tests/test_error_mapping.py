"""Shared error -> HTTP mapping regressions.

Guards the E3 error contract: only genuinely "explicit authorisation required"
states use 428; version/authority conflicts stay 409 because several client
paths branch on 409 to re-read or re-preview current state.
"""

from app.api.errors import api_error, status_for


def test_authorization_required_messages_are_428():
    for message in (
        "授权上下文已变化，请重新预览并授权",
        "授权预览已变化，请重新预览并授权",
        "重新授权必须提交当前预览指纹，调用重新授权端点",
    ):
        assert status_for(ValueError(message)) == 428
        assert api_error(ValueError(message)).status_code == 428


def test_generic_failures_stay_409_even_if_they_mention_reauthorize():
    """A remedy hint is not a precondition state; keep client 409 handling."""
    for message in (
        "模型未返回可用结果，请手工记录或重新授权",
        "剩余预算不足，请重新授权后再试",
        "该状态不允许重新授权",
        "授权已超时，请重新预览并确认",
        "资料、接收方或预算已变化，请重新预览并确认",
        "所选资料、模型或预算变化，请重新预览",
        "候选陈述已变化，请重新预览",
        "记录已更新，请重新预览后导出",
    ):
        assert status_for(ValueError(message)) == 409, message


def test_reauthorize_required_type_is_always_428():
    """Every ReauthorizeRequired path shares one contract, regardless of wording."""
    from app.services.intelligence.analysis import ReauthorizeRequired

    for message in (
        "原授权已过期，必须重新预览并确认",
        "资料、接收方或预算已变化，请重新预览并确认",
        "重新授权必须提交当前预览指纹，调用重新授权端点",
    ):
        assert status_for(ReauthorizeRequired(message)) == 428, message


def test_domain_conflicts_stay_409():
    class Conflict(ValueError):
        pass

    assert status_for(Conflict("访谈已更新，请重新读取后再提交")) == 409
    assert status_for(ValueError("授权已超时，请重新预览并确认")) == 409


def test_permission_and_lookup_keep_their_codes():
    assert status_for(PermissionError("无权限")) == 403
    assert status_for(LookupError("找不到")) == 404
    # Domain subclasses of LookupError still map to 404.
    class NotFound(LookupError):
        pass

    assert status_for(NotFound("missing")) == 404
