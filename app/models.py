import enum
import uuid
from datetime import datetime, timezone

from sqlalchemy import (
    JSON,
    DateTime,
    Enum,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database import Base


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _gen_id(prefix: str) -> str:
    return f"{prefix}_{uuid.uuid4().hex}"


class SourceType(str, enum.Enum):
    publication = "publication"
    scenario = "scenario"
    edit = "edit"
    external = "external"


class ApprovalStatus(str, enum.Enum):
    pending = "pending"
    approved = "approved"
    rejected = "rejected"
    cancelled = "cancelled"


# Final states a request cannot leave once reached.
FINAL_STATUSES = {ApprovalStatus.approved, ApprovalStatus.rejected, ApprovalStatus.cancelled}


class ApprovalRequest(Base):
    __tablename__ = "approval_requests"
    __table_args__ = (
        Index("ix_approval_requests_workspace_id", "workspace_id"),
    )

    id: Mapped[str] = mapped_column(String(64), primary_key=True, default=lambda: _gen_id("areq"))
    workspace_id: Mapped[str] = mapped_column(String(128), nullable=False)

    source_type: Mapped[SourceType] = mapped_column(Enum(SourceType, native_enum=False), nullable=False)
    source_id: Mapped[str] = mapped_column(String(256), nullable=False)

    title: Mapped[str] = mapped_column(String(512), nullable=False)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)

    # External user ids, stored as a JSON array. These are opaque identifiers
    # owned by another service - we never resolve or validate them here.
    reviewer_user_ids: Mapped[list[str]] = mapped_column(JSON, nullable=False, default=list)

    status: Mapped[ApprovalStatus] = mapped_column(
        Enum(ApprovalStatus, native_enum=False), nullable=False, default=ApprovalStatus.pending
    )

    created_by: Mapped[str] = mapped_column(String(128), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow, onupdate=_utcnow, nullable=False
    )

    decided_by: Mapped[str | None] = mapped_column(String(128), nullable=True)
    decided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    decision_comment: Mapped[str | None] = mapped_column(Text, nullable=True)
    decision_reason: Mapped[str | None] = mapped_column(Text, nullable=True)

    # Optimistic concurrency guard, incremented on every successful mutation.
    version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)

    audit_entries: Mapped[list["AuditLog"]] = relationship(back_populates="approval_request")


class AuditLog(Base):
    """
    Append-only trail of every successful mutation. Never updated or deleted.
    Holds only business-safe fields (no secrets/tokens/PII beyond opaque ids).
    """

    __tablename__ = "audit_logs"
    __table_args__ = (
        Index("ix_audit_logs_workspace_id", "workspace_id"),
        Index("ix_audit_logs_approval_request_id", "approval_request_id"),
    )

    id: Mapped[str] = mapped_column(String(64), primary_key=True, default=lambda: _gen_id("audit"))
    workspace_id: Mapped[str] = mapped_column(String(128), nullable=False)
    approval_request_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("approval_requests.id"), nullable=False
    )

    actor_user_id: Mapped[str] = mapped_column(String(128), nullable=False)
    action: Mapped[str] = mapped_column(String(64), nullable=False)  # created|approved|rejected|cancelled
    from_status: Mapped[str | None] = mapped_column(String(32), nullable=True)
    to_status: Mapped[str] = mapped_column(String(32), nullable=False)

    # Free-form, business-safe details (e.g. {"reason": "..."}). Must never
    # contain secrets/tokens - enforced by callers, see app/audit.py.
    details: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)

    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow, nullable=False)

    approval_request: Mapped["ApprovalRequest"] = relationship(back_populates="audit_entries")


class OutboxEvent(Base):
    """
    Transactional outbox: events are written in the same DB transaction as
    the business change, so a relay/worker can publish them reliably later
    (at-least-once) without ever losing or duplicating the business state.
    """

    __tablename__ = "outbox_events"
    __table_args__ = (
        Index("ix_outbox_events_published", "published"),
    )

    id: Mapped[str] = mapped_column(String(64), primary_key=True, default=lambda: _gen_id("evt"))
    workspace_id: Mapped[str] = mapped_column(String(128), nullable=False)
    aggregate_id: Mapped[str] = mapped_column(String(64), nullable=False)
    event_type: Mapped[str] = mapped_column(String(128), nullable=False)
    payload: Mapped[dict] = mapped_column(JSON, nullable=False)

    published: Mapped[bool] = mapped_column(default=False, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow, nullable=False)
    published_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class IdempotencyKey(Base):
    """
    Deduplicates client retries of the same mutating request. Scoped per
    workspace + endpoint + idempotency key, with a hash of the request body
    so a reused key with a different payload is rejected rather than
    silently returning a stale response.
    """

    __tablename__ = "idempotency_keys"
    __table_args__ = (
        UniqueConstraint("workspace_id", "endpoint", "idempotency_key", name="uq_idempotency_scope"),
    )

    id: Mapped[str] = mapped_column(String(64), primary_key=True, default=lambda: _gen_id("idem"))
    workspace_id: Mapped[str] = mapped_column(String(128), nullable=False)
    endpoint: Mapped[str] = mapped_column(String(128), nullable=False)
    idempotency_key: Mapped[str] = mapped_column(String(256), nullable=False)
    request_hash: Mapped[str] = mapped_column(String(64), nullable=False)

    response_status: Mapped[int] = mapped_column(Integer, nullable=False)
    response_body: Mapped[dict] = mapped_column(JSON, nullable=False)

    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow, nullable=False)
