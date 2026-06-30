"""
Audit trail helper.

Every successful mutation in this service must leave exactly one AuditLog
row recording who did what, and the before/after status. ``details`` is
restricted to a small, explicit allow-list of business fields so secrets,
tokens or raw provider payloads can never accidentally leak into the trail.
"""
from app.models import AuditLog

_ALLOWED_DETAIL_KEYS = {"comment", "reason", "source_type", "source_id"}


def _sanitize(details: dict | None) -> dict:
    if not details:
        return {}
    return {k: v for k, v in details.items() if k in _ALLOWED_DETAIL_KEYS and v is not None}


def record_audit(
    *,
    workspace_id: str,
    approval_request_id: str,
    actor_user_id: str,
    action: str,
    from_status: str | None,
    to_status: str,
    details: dict | None = None,
) -> AuditLog:
    return AuditLog(
        workspace_id=workspace_id,
        approval_request_id=approval_request_id,
        actor_user_id=actor_user_id,
        action=action,
        from_status=from_status,
        to_status=to_status,
        details=_sanitize(details),
    )
