from tests.conftest import auth_headers

WS_A = "ws_a"
WS_B = "ws_b"


def _create_payload(**overrides):
    payload = {
        "sourceType": "publication",
        "sourceId": "pub_123",
        "title": "Instagram reel draft",
        "description": "Needs final approval",
        "reviewerUserIds": ["usr_1", "usr_2"],
    }
    payload.update(overrides)
    return payload


def _create(client, workspace=WS_A, user="usr_creator", **overrides):
    headers = auth_headers(workspace, user)
    resp = client.post(
        f"/api/v1/workspaces/{workspace}/approval-requests",
        json=_create_payload(**overrides),
        headers=headers,
    )
    return resp


def test_create_approval_request_returns_pending(client):
    resp = _create(client)
    assert resp.status_code == 201
    body = resp.json()
    assert body["status"] == "pending"
    assert body["sourceType"] == "publication"
    assert body["sourceId"] == "pub_123"
    assert body["title"] == "Instagram reel draft"
    assert body["reviewerUserIds"] == ["usr_1", "usr_2"]
    assert body["createdBy"] == "usr_creator"
    assert body["version"] == 1
    assert body["decidedBy"] is None


def test_create_validates_source_type(client):
    headers = auth_headers(WS_A, "usr_1")
    resp = client.post(
        f"/api/v1/workspaces/{WS_A}/approval-requests",
        json=_create_payload(sourceType="not_a_real_type"),
        headers=headers,
    )
    assert resp.status_code == 422


def test_get_single_request(client):
    created = _create(client).json()
    headers = auth_headers(WS_A, "usr_1")
    resp = client.get(f"/api/v1/workspaces/{WS_A}/approval-requests/{created['id']}", headers=headers)
    assert resp.status_code == 200
    assert resp.json()["id"] == created["id"]


def test_get_unknown_request_is_404(client):
    headers = auth_headers(WS_A, "usr_1")
    resp = client.get(f"/api/v1/workspaces/{WS_A}/approval-requests/does_not_exist", headers=headers)
    assert resp.status_code == 404


def test_list_only_returns_items_for_own_workspace(client):
    _create(client, workspace=WS_A)
    _create(client, workspace=WS_A)
    _create(client, workspace=WS_B)

    headers = auth_headers(WS_A, "usr_1")
    resp = client.get(f"/api/v1/workspaces/{WS_A}/approval-requests", headers=headers)
    assert resp.status_code == 200
    body = resp.json()
    assert body["total"] == 2
    assert all(item["workspaceId"] == WS_A for item in body["items"])


def test_cross_workspace_read_is_blocked(client):
    """A request created in workspace A must not be reachable through workspace B,
    even by id - this is the cross-tenant isolation guarantee."""
    created = _create(client, workspace=WS_A).json()

    headers_b = auth_headers(WS_B, "usr_1")
    resp = client.get(f"/api/v1/workspaces/{WS_B}/approval-requests/{created['id']}", headers=headers_b)
    assert resp.status_code == 404

    resp_list = client.get(f"/api/v1/workspaces/{WS_B}/approval-requests", headers=headers_b)
    assert resp_list.json()["total"] == 0


def test_approve_transitions_to_approved(client):
    created = _create(client).json()
    headers = auth_headers(WS_A, "usr_reviewer")
    resp = client.post(
        f"/api/v1/workspaces/{WS_A}/approval-requests/{created['id']}/approve",
        json={"comment": "Approved"},
        headers=headers,
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["status"] == "approved"
    assert body["decisionComment"] == "Approved"
    assert body["decidedBy"] == "usr_reviewer"
    assert body["version"] == 2


def test_reject_transitions_to_rejected(client):
    created = _create(client).json()
    headers = auth_headers(WS_A, "usr_reviewer")
    resp = client.post(
        f"/api/v1/workspaces/{WS_A}/approval-requests/{created['id']}/reject",
        json={"reason": "Brand tone is wrong"},
        headers=headers,
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["status"] == "rejected"
    assert body["decisionReason"] == "Brand tone is wrong"


def test_cancel_transitions_to_cancelled(client):
    created = _create(client).json()
    headers = auth_headers(WS_A, "usr_creator")
    resp = client.post(
        f"/api/v1/workspaces/{WS_A}/approval-requests/{created['id']}/cancel",
        json={"reason": "Draft was removed"},
        headers=headers,
    )
    assert resp.status_code == 200
    assert resp.json()["status"] == "cancelled"


def test_cannot_leave_final_state(client):
    """Once a request reaches a final state, no further decision is allowed -
    including trying to approve a request that was already rejected."""
    created = _create(client).json()
    headers = auth_headers(WS_A, "usr_reviewer")
    req_id = created["id"]

    first = client.post(
        f"/api/v1/workspaces/{WS_A}/approval-requests/{req_id}/reject",
        json={"reason": "Brand tone is wrong"},
        headers=headers,
    )
    assert first.status_code == 200

    second = client.post(
        f"/api/v1/workspaces/{WS_A}/approval-requests/{req_id}/approve",
        json={"comment": "Approved"},
        headers=headers,
    )
    assert second.status_code == 409

    refreshed = client.get(f"/api/v1/workspaces/{WS_A}/approval-requests/{req_id}", headers=headers)
    assert refreshed.json()["status"] == "rejected"


def test_decide_requires_decide_permission(client):
    created = _create(client).json()
    headers = auth_headers(WS_A, "usr_reviewer", actions=["approval:read"])
    resp = client.post(
        f"/api/v1/workspaces/{WS_A}/approval-requests/{created['id']}/approve",
        json={"comment": "Approved"},
        headers=headers,
    )
    assert resp.status_code == 403


def test_cancel_requires_cancel_permission(client):
    created = _create(client).json()
    headers = auth_headers(WS_A, "usr_reviewer", actions=["approval:read", "approval:decide"])
    resp = client.post(
        f"/api/v1/workspaces/{WS_A}/approval-requests/{created['id']}/cancel",
        json={"reason": "no longer needed"},
        headers=headers,
    )
    assert resp.status_code == 403
