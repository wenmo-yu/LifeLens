"""Shared error -> HTTP mapping (E3).

One semantic mapping for permission, version conflict, needs-authorisation and
withdrawn states across old and new APIs. Business routes delegate their local
``_error`` here so a given domain error yields the same status everywhere.
"""

from fastapi import HTTPException

# Errors that mean "the caller must explicitly authorise/re-authorise" rather
# than a generic conflict. Services raise ValueError with one of these reasons;
# the mapping keeps the UI state consistent across endpoints.
_NEEDS_AUTH_MARKERS = (
    "reauthorize", "重新授权", "重新预览并授权", "需授权", "未授权",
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
