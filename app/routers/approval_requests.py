import logging

from fastapi import APIRouter, Depends, Header, HTTPException, Query, Response, status
from sqlalchemy.orm import Session

from app import crud
from app.auth import Action, AuthContext, get_auth_context
from app.database import get_db
from app.events import publish_pending_events
from app.idempotency import IdempotencyConflict, check_and_get_cached, store_response
from app.models import ApprovalStatus
from app.schemas import (
    ApprovalRequestCreate,
    ApprovalRequestList,
    ApprovalRequestOut,
    ApproveDecision,
    CancelDecision,
    RejectDecision,
)

logger = logging.getLogger("approval_service.api")

router = APIRouter(prefix="/api/v1/workspaces/{workspace_id}/approval-requests", tags=["approval-requests"])


def _check_workspace(auth: AuthContext, workspace_id: str) -> None:
    auth.require_workspace(workspace_id)


def _apply_idempotency(
    db: Session,
    *,
    workspace_id: str,
    endpoint: str,
    idempotency_key: str | None,
    request_body: dict,
):
    """Returns a cached (status_code, body) tuple if this call was already
    performed before, or None if the caller should proceed normally."""
    if not idempotency_key:
        return None
    try:
        cached = check_and_get_cached(
            db, workspace_id=workspace_id, endpoint=endpoint, key=idempotency_key, body=request_body
        )
    except IdempotencyConflict as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc
    return cached


def _store_idempotent_response(
    db: Session,
    *,
    workspace_id: str,
    endpoint: str,
    idempotency_key: str | None,
    request_body: dict,
    status_code: int,
    response_body: dict,
) -> None:
    if not idempotency_key:
        return
    store_response(
        db,
        workspace_id=workspace_id,
        endpoint=endpoint,
        key=idempotency_key,
        body=request_body,
        status_code=status_code,
        response_body=response_body,
    )
    db.commit()


@router.post("", response_model=ApprovalRequestOut, status_code=status.HTTP_201_CREATED)
def create_approval_request(
    workspace_id: str,
    payload: ApprovalRequestCreate,
    response: Response,
    db: Session = Depends(get_db),
    auth: AuthContext = Depends(get_auth_context),
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
) -> ApprovalRequestOut:
    _check_workspace(auth, workspace_id)
    auth.require(Action.create)

    request_body = payload.model_dump(by_alias=True, mode="json")
    cached = _apply_idempotency(
        db, workspace_id=workspace_id, endpoint="create", idempotency_key=idempotency_key, request_body=request_body
    )
    if cached is not None:
        response.status_code = status.HTTP_201_CREATED
        return ApprovalRequestOut.model_validate(cached)

    created = crud.create_approval_request(
        db, workspace_id=workspace_id, actor_user_id=auth.user_id, payload=payload
    )
    publish_pending_events(db)
    db.commit()

    out = ApprovalRequestOut.model_validate(created)
    _store_idempotent_response(
        db,
        workspace_id=workspace_id,
        endpoint="create",
        idempotency_key=idempotency_key,
        request_body=request_body,
        status_code=status.HTTP_201_CREATED,
        response_body=out.model_dump(by_alias=True, mode="json"),
    )
    return out


@router.get("", response_model=ApprovalRequestList)
def list_approval_requests(
    workspace_id: str,
    db: Session = Depends(get_db),
    auth: AuthContext = Depends(get_auth_context),
    status_filter: ApprovalStatus | None = Query(default=None, alias="status"),
    limit: int = Query(default=20, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
) -> ApprovalRequestList:
    _check_workspace(auth, workspace_id)
    auth.require(Action.read)

    items, total = crud.list_approval_requests(
        db, workspace_id=workspace_id, status_filter=status_filter, limit=limit, offset=offset
    )
    return ApprovalRequestList(
        items=[ApprovalRequestOut.model_validate(i) for i in items], total=total, limit=limit, offset=offset
    )


@router.get("/{request_id}", response_model=ApprovalRequestOut)
def get_approval_request(
    workspace_id: str,
    request_id: str,
    db: Session = Depends(get_db),
    auth: AuthContext = Depends(get_auth_context),
) -> ApprovalRequestOut:
    _check_workspace(auth, workspace_id)
    auth.require(Action.read)

    try:
        req = crud.get_approval_request(db, workspace_id=workspace_id, request_id=request_id)
    except crud.NotFoundError:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="approval request not found")
    return ApprovalRequestOut.model_validate(req)


@router.post("/{request_id}/approve", response_model=ApprovalRequestOut)
def approve(
    workspace_id: str,
    request_id: str,
    payload: ApproveDecision,
    response: Response,
    db: Session = Depends(get_db),
    auth: AuthContext = Depends(get_auth_context),
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
) -> ApprovalRequestOut:
    _check_workspace(auth, workspace_id)
    auth.require(Action.decide)

    endpoint = f"approve:{request_id}"
    request_body = payload.model_dump(mode="json")
    cached = _apply_idempotency(
        db, workspace_id=workspace_id, endpoint=endpoint, idempotency_key=idempotency_key, request_body=request_body
    )
    if cached is not None:
        return ApprovalRequestOut.model_validate(cached)

    try:
        updated = crud.approve_request(
            db, workspace_id=workspace_id, request_id=request_id, actor_user_id=auth.user_id, comment=payload.comment
        )
    except crud.NotFoundError:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="approval request not found")
    except crud.AlreadyFinalError as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"approval request already in final state: {exc.current_status.value}",
        )

    publish_pending_events(db)
    db.commit()

    out = ApprovalRequestOut.model_validate(updated)
    _store_idempotent_response(
        db,
        workspace_id=workspace_id,
        endpoint=endpoint,
        idempotency_key=idempotency_key,
        request_body=request_body,
        status_code=status.HTTP_200_OK,
        response_body=out.model_dump(by_alias=True, mode="json"),
    )
    return out


@router.post("/{request_id}/reject", response_model=ApprovalRequestOut)
def reject(
    workspace_id: str,
    request_id: str,
    payload: RejectDecision,
    db: Session = Depends(get_db),
    auth: AuthContext = Depends(get_auth_context),
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
) -> ApprovalRequestOut:
    _check_workspace(auth, workspace_id)
    auth.require(Action.decide)

    endpoint = f"reject:{request_id}"
    request_body = payload.model_dump(mode="json")
    cached = _apply_idempotency(
        db, workspace_id=workspace_id, endpoint=endpoint, idempotency_key=idempotency_key, request_body=request_body
    )
    if cached is not None:
        return ApprovalRequestOut.model_validate(cached)

    try:
        updated = crud.reject_request(
            db, workspace_id=workspace_id, request_id=request_id, actor_user_id=auth.user_id, reason=payload.reason
        )
    except crud.NotFoundError:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="approval request not found")
    except crud.AlreadyFinalError as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"approval request already in final state: {exc.current_status.value}",
        )

    publish_pending_events(db)
    db.commit()

    out = ApprovalRequestOut.model_validate(updated)
    _store_idempotent_response(
        db,
        workspace_id=workspace_id,
        endpoint=endpoint,
        idempotency_key=idempotency_key,
        request_body=request_body,
        status_code=status.HTTP_200_OK,
        response_body=out.model_dump(by_alias=True, mode="json"),
    )
    return out


@router.post("/{request_id}/cancel", response_model=ApprovalRequestOut)
def cancel(
    workspace_id: str,
    request_id: str,
    payload: CancelDecision,
    db: Session = Depends(get_db),
    auth: AuthContext = Depends(get_auth_context),
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
) -> ApprovalRequestOut:
    _check_workspace(auth, workspace_id)
    auth.require(Action.cancel)

    endpoint = f"cancel:{request_id}"
    request_body = payload.model_dump(mode="json")
    cached = _apply_idempotency(
        db, workspace_id=workspace_id, endpoint=endpoint, idempotency_key=idempotency_key, request_body=request_body
    )
    if cached is not None:
        return ApprovalRequestOut.model_validate(cached)

    try:
        updated = crud.cancel_request(
            db, workspace_id=workspace_id, request_id=request_id, actor_user_id=auth.user_id, reason=payload.reason
        )
    except crud.NotFoundError:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="approval request not found")
    except crud.AlreadyFinalError as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"approval request already in final state: {exc.current_status.value}",
        )

    publish_pending_events(db)
    db.commit()

    out = ApprovalRequestOut.model_validate(updated)
    _store_idempotent_response(
        db,
        workspace_id=workspace_id,
        endpoint=endpoint,
        idempotency_key=idempotency_key,
        request_body=request_body,
        status_code=status.HTTP_200_OK,
        response_body=out.model_dump(by_alias=True, mode="json"),
    )
    return out
