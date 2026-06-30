from sqlalchemy import func
from sqlalchemy.orm import Session

from app.audit import record_audit
from app.events import stage_event
from app.models import FINAL_STATUSES, ApprovalRequest, ApprovalStatus
from app.schemas import ApprovalRequestCreate


class NotFoundError(Exception):
    pass


class AlreadyFinalError(Exception):
    """Raised when trying to decide/cancel a request that already reached a final state."""

    def __init__(self, current_status: ApprovalStatus):
        self.current_status = current_status
        super().__init__(f"approval request is already {current_status.value}")


def create_approval_request(
    db: Session, *, workspace_id: str, actor_user_id: str, payload: ApprovalRequestCreate
) -> ApprovalRequest:
    request = ApprovalRequest(
        workspace_id=workspace_id,
        source_type=payload.source_type,
        source_id=payload.source_id,
        title=payload.title,
        description=payload.description,
        reviewer_user_ids=payload.reviewer_user_ids,
        status=ApprovalStatus.pending,
        created_by=actor_user_id,
    )
    db.add(request)
    db.flush()  # assigns request.id

    db.add(
        record_audit(
            workspace_id=workspace_id,
            approval_request_id=request.id,
            actor_user_id=actor_user_id,
            action="created",
            from_status=None,
            to_status=ApprovalStatus.pending.value,
            details={"source_type": request.source_type.value, "source_id": request.source_id},
        )
    )
    stage_event(db, request=request, event_type="approval_request.created")

    db.commit()
    db.refresh(request)
    return request


def get_approval_request(db: Session, *, workspace_id: str, request_id: str) -> ApprovalRequest:
    request = (
        db.query(ApprovalRequest)
        .filter(ApprovalRequest.id == request_id, ApprovalRequest.workspace_id == workspace_id)
        .one_or_none()
    )
    if request is None:
        raise NotFoundError(request_id)
    return request


def list_approval_requests(
    db: Session,
    *,
    workspace_id: str,
    status_filter: ApprovalStatus | None,
    limit: int,
    offset: int,
) -> tuple[list[ApprovalRequest], int]:
    query = db.query(ApprovalRequest).filter(ApprovalRequest.workspace_id == workspace_id)
    if status_filter is not None:
        query = query.filter(ApprovalRequest.status == status_filter)

    total = query.with_entities(func.count(ApprovalRequest.id)).scalar() or 0
    items = (
        query.order_by(ApprovalRequest.created_at.desc()).offset(offset).limit(limit).all()
    )
    return items, total


def _transition(
    db: Session,
    *,
    workspace_id: str,
    request_id: str,
    actor_user_id: str,
    target_status: ApprovalStatus,
    action: str,
    event_type: str,
    details: dict | None,
    apply_fields,
) -> ApprovalRequest:
    request = get_approval_request(db, workspace_id=workspace_id, request_id=request_id)

    if request.status in FINAL_STATUSES:
        # A request can never leave a final state - including being moved to
        # the *same* final state again via a different call. Idempotent
        # retries of the exact same decision call are instead handled by the
        # Idempotency-Key layer, one level up.
        raise AlreadyFinalError(request.status)

    from_status = request.status.value
    apply_fields(request, actor_user_id)
    request.status = target_status
    request.version += 1

    db.add(
        record_audit(
            workspace_id=workspace_id,
            approval_request_id=request.id,
            actor_user_id=actor_user_id,
            action=action,
            from_status=from_status,
            to_status=target_status.value,
            details=details,
        )
    )
    stage_event(db, request=request, event_type=event_type, extra=details)

    db.commit()
    db.refresh(request)
    return request


def approve_request(
    db: Session, *, workspace_id: str, request_id: str, actor_user_id: str, comment: str | None
) -> ApprovalRequest:
    def apply_fields(request: ApprovalRequest, actor: str) -> None:
        request.decided_by = actor
        from datetime import datetime, timezone

        request.decided_at = datetime.now(timezone.utc)
        request.decision_comment = comment

    return _transition(
        db,
        workspace_id=workspace_id,
        request_id=request_id,
        actor_user_id=actor_user_id,
        target_status=ApprovalStatus.approved,
        action="approved",
        event_type="approval_request.approved",
        details={"comment": comment} if comment else None,
        apply_fields=apply_fields,
    )


def reject_request(
    db: Session, *, workspace_id: str, request_id: str, actor_user_id: str, reason: str
) -> ApprovalRequest:
    def apply_fields(request: ApprovalRequest, actor: str) -> None:
        request.decided_by = actor
        from datetime import datetime, timezone

        request.decided_at = datetime.now(timezone.utc)
        request.decision_reason = reason

    return _transition(
        db,
        workspace_id=workspace_id,
        request_id=request_id,
        actor_user_id=actor_user_id,
        target_status=ApprovalStatus.rejected,
        action="rejected",
        event_type="approval_request.rejected",
        details={"reason": reason},
        apply_fields=apply_fields,
    )


def cancel_request(
    db: Session, *, workspace_id: str, request_id: str, actor_user_id: str, reason: str
) -> ApprovalRequest:
    def apply_fields(request: ApprovalRequest, actor: str) -> None:
        request.decided_by = actor
        from datetime import datetime, timezone

        request.decided_at = datetime.now(timezone.utc)
        request.decision_reason = reason

    return _transition(
        db,
        workspace_id=workspace_id,
        request_id=request_id,
        actor_user_id=actor_user_id,
        target_status=ApprovalStatus.cancelled,
        action="cancelled",
        event_type="approval_request.cancelled",
        details={"reason": reason},
        apply_fields=apply_fields,
    )
