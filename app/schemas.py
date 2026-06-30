from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.models import ApprovalStatus, SourceType


class ApprovalRequestCreate(BaseModel):
    source_type: SourceType = Field(alias="sourceType")
    source_id: str = Field(alias="sourceId", min_length=1, max_length=256)
    title: str = Field(min_length=1, max_length=512)
    description: str | None = Field(default=None, max_length=4000)
    reviewer_user_ids: list[str] = Field(alias="reviewerUserIds", default_factory=list)

    model_config = ConfigDict(populate_by_name=True)

    @field_validator("reviewer_user_ids")
    @classmethod
    def reviewers_not_empty_strings(cls, v: list[str]) -> list[str]:
        cleaned = [x.strip() for x in v if x and x.strip()]
        return cleaned


class ApproveDecision(BaseModel):
    comment: str | None = Field(default=None, max_length=4000)


class RejectDecision(BaseModel):
    reason: str = Field(min_length=1, max_length=4000)


class CancelDecision(BaseModel):
    reason: str = Field(min_length=1, max_length=4000)


class ApprovalRequestOut(BaseModel):
    id: str
    workspace_id: str = Field(alias="workspaceId")
    source_type: SourceType = Field(alias="sourceType")
    source_id: str = Field(alias="sourceId")
    title: str
    description: str | None = None
    reviewer_user_ids: list[str] = Field(alias="reviewerUserIds")
    status: ApprovalStatus
    created_by: str = Field(alias="createdBy")
    created_at: datetime = Field(alias="createdAt")
    updated_at: datetime = Field(alias="updatedAt")
    decided_by: str | None = Field(default=None, alias="decidedBy")
    decided_at: datetime | None = Field(default=None, alias="decidedAt")
    decision_comment: str | None = Field(default=None, alias="decisionComment")
    decision_reason: str | None = Field(default=None, alias="decisionReason")
    version: int

    # populate_by_name=True lets this model be built both ways:
    #  - from ORM objects via from_attributes (attribute names: workspace_id, ...)
    #  - from a cached idempotent response dict that already uses the camelCase
    #    aliases (workspaceId, ...)
    model_config = ConfigDict(from_attributes=True, populate_by_name=True)


class ApprovalRequestList(BaseModel):
    items: list[ApprovalRequestOut]
    total: int
    limit: int
    offset: int


class ErrorResponse(BaseModel):
    error: str
    message: str
    request_id: str | None = Field(default=None, serialization_alias="requestId")
