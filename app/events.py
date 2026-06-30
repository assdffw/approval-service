"""
Outbox-based event publishing.

``stage_event`` writes a row into ``outbox_events`` in the *same* DB
transaction as the business change it describes. This guarantees the event
is never lost (it commits atomically with the state change) and never
recorded without a corresponding state change.

A separate relay (cron job / background worker / CDC reader) is expected to
poll rows where ``published = false`` and publish them to a real broker
(Kafka, SQS, etc), then mark them published. For local development and
tests, ``publish_pending_events`` performs that relay step synchronously and
just logs the event - this keeps the demo runnable without any extra
infrastructure while leaving the production integration point obvious.

Payloads only ever contain ids, statuses and the same business-safe fields
allowed in the audit trail - never tokens, emails or provider payloads.
"""
import logging

from sqlalchemy.orm import Session

from app.models import ApprovalRequest, OutboxEvent

logger = logging.getLogger("approval_service.events")


def stage_event(db: Session, *, request: ApprovalRequest, event_type: str, extra: dict | None = None) -> OutboxEvent:
    payload = {
        "approvalRequestId": request.id,
        "workspaceId": request.workspace_id,
        "sourceType": request.source_type.value,
        "sourceId": request.source_id,
        "status": request.status.value,
        "version": request.version,
    }
    if extra:
        payload.update(extra)

    event = OutboxEvent(
        workspace_id=request.workspace_id,
        aggregate_id=request.id,
        event_type=event_type,
        payload=payload,
    )
    db.add(event)
    return event


def publish_pending_events(db: Session, limit: int = 100) -> int:
    """Best-effort synchronous relay used for local/dev runs and tests."""
    pending = (
        db.query(OutboxEvent)
        .filter(OutboxEvent.published.is_(False))
        .order_by(OutboxEvent.created_at.asc())
        .limit(limit)
        .all()
    )
    for event in pending:
        # In production this is where a producer client would publish to a
        # topic/queue. Locally we just log a structured, secret-free line.
        logger.info(
            "event_published",
            extra={
                "event_id": event.id,
                "event_type": event.event_type,
                "workspace_id": event.workspace_id,
                "aggregate_id": event.aggregate_id,
            },
        )
        event.published = True
    if pending:
        db.flush()
    return len(pending)
