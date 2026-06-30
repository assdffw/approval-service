"""
Idempotency for mutating endpoints.

Clients are expected to send an ``Idempotency-Key`` header on POST requests
that create or change state. The combination (workspace, endpoint, key) is
unique: a retried request with the same key and the same body returns the
original stored response without re-executing the handler; the same key
with a *different* body is rejected (409) instead of silently returning a
stale result, since that almost certainly indicates a client bug.

Sending the header is optional - if a client omits it, the request is
processed normally with no dedup guarantee, matching plain HTTP semantics.
"""
import hashlib
import json

from sqlalchemy.orm import Session

from app.models import IdempotencyKey


def _hash_body(body: dict) -> str:
    canonical = json.dumps(body, sort_keys=True, separators=(",", ":"), default=str)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


class IdempotencyConflict(Exception):
    """Raised when the same idempotency key is reused with a different body."""


def find_existing(db: Session, *, workspace_id: str, endpoint: str, key: str) -> IdempotencyKey | None:
    return (
        db.query(IdempotencyKey)
        .filter(
            IdempotencyKey.workspace_id == workspace_id,
            IdempotencyKey.endpoint == endpoint,
            IdempotencyKey.idempotency_key == key,
        )
        .one_or_none()
    )


def check_and_get_cached(
    db: Session, *, workspace_id: str, endpoint: str, key: str, body: dict
) -> dict | None:
    """Returns the cached response body if this exact (key, body) was seen before."""
    existing = find_existing(db, workspace_id=workspace_id, endpoint=endpoint, key=key)
    if existing is None:
        return None
    if existing.request_hash != _hash_body(body):
        raise IdempotencyConflict(
            "Idempotency-Key was already used with a different request body"
        )
    return existing.response_body


def store_response(
    db: Session, *, workspace_id: str, endpoint: str, key: str, body: dict, status_code: int, response_body: dict
) -> None:
    db.add(
        IdempotencyKey(
            workspace_id=workspace_id,
            endpoint=endpoint,
            idempotency_key=key,
            request_hash=_hash_body(body),
            response_status=status_code,
            response_body=response_body,
        )
    )
