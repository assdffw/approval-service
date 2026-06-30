"""
Local auth stub.

There is no real identity provider for this service - workspaces, users and
the resulting permissions all live in other services. For local running and
tests we accept the caller's identity as a base64-encoded JSON object inside
a standard ``Authorization: Bearer <token>`` header, e.g.:

    {"workspaceId": "ws_1", "userId": "usr_1", "actions": ["approval:read", "approval:create"]}

A real deployment would swap this single dependency (``get_auth_context``)
for one that validates a signed JWT / introspects a token against the
platform's auth service - nothing else in the codebase needs to change.

The token is never logged and never echoed back in responses.
"""
import base64
import binascii
import json
from dataclasses import dataclass
from enum import Enum

from fastapi import Header, HTTPException, status


class Action(str, Enum):
    read = "approval:read"
    create = "approval:create"
    decide = "approval:decide"
    cancel = "approval:cancel"


@dataclass(frozen=True)
class AuthContext:
    workspace_id: str
    user_id: str
    actions: frozenset[str]

    def require(self, action: Action) -> None:
        if action.value not in self.actions:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=f"missing required permission: {action.value}",
            )

    def require_workspace(self, workspace_id_from_path: str) -> None:
        # The identity's workspace must match the workspace in the URL.
        # This is what guarantees cross-workspace isolation: a token minted
        # for ws_1 can never read or mutate data under ws_2, even if the
        # caller crafts a request with someone else's workspace id in the path.
        if self.workspace_id != workspace_id_from_path:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="token workspace does not match requested workspace",
            )


def get_auth_context(authorization: str | None = Header(default=None)) -> AuthContext:
    if not authorization or not authorization.lower().startswith("bearer "):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="missing or malformed Authorization header",
            headers={"WWW-Authenticate": "Bearer"},
        )

    raw_token = authorization.split(" ", 1)[1].strip()
    try:
        decoded = base64.urlsafe_b64decode(_pad(raw_token)).decode("utf-8")
        payload = json.loads(decoded)
    except (binascii.Error, ValueError, UnicodeDecodeError):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="invalid token")

    workspace_id = payload.get("workspaceId") or payload.get("workspace_id")
    user_id = payload.get("userId") or payload.get("user_id")
    actions = payload.get("actions") or []

    if not workspace_id or not user_id or not isinstance(actions, list):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="invalid token payload")

    return AuthContext(workspace_id=workspace_id, user_id=user_id, actions=frozenset(actions))


def _pad(token: str) -> str:
    missing = len(token) % 4
    if missing:
        token += "=" * (4 - missing)
    return token
