"""Shared error -> HTTP mapping (E3).

One semantic mapping for permission, version conflict, needs-authorisation and
withdrawn states across old and new APIs. Business routes delegate their local
``_error`` here so a given domain error yields the same status everywhere.
"""

from fastapi import HTTPException

# Only these messages are genuine "explicit authorisation required" states;
# generic failures that merely mention re-authorisation as a remedy stay 409 so
# clients that handle version conflicts are not silently broken.
_NEEDS_AUTH_MARKERS = (
    "授权上下文已变化，请重新预览并授权",
    "授权预览已变化，请重新预览并授权",
    "重新授权必须提交当前预览指纹",
)


def status_for(exc: Exception) -> int:
    if isinstance(exc, PermissionError):
        return 403
    if isinstance(exc, LookupError):
        return 404
    message = str(exc)
    if any(marker in message for marker in _NEEDS_AUTH_MARKERS):
        return 428  # Precondition Required: explicit user authorisation needed
    return 409  # version/authority conflict


def api_error(exc: Exception) -> HTTPException:
    """No body is added beyond the message; private payloads are never echoed."""
    return HTTPException(status_for(exc), str(exc))
