from tests.conftest import auth_headers

WS = "ws_1"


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


def test_missing_authorization_header_is_401(client):
    resp = client.get(f"/api/v1/workspaces/{WS}/approval-requests")
    assert resp.status_code == 401


def test_malformed_authorization_header_is_401(client):
    resp = client.get(
        f"/api/v1/workspaces/{WS}/approval-requests", headers={"Authorization": "Bearer not-base64-json"}
    )
    assert resp.status_code == 401


def test_workspace_mismatch_is_403(client):
    headers = auth_headers(workspace_id="ws_other", user_id="usr_1")
    resp = client.get(f"/api/v1/workspaces/{WS}/approval-requests", headers=headers)
    assert resp.status_code == 403


def test_missing_required_action_is_403(client):
    headers = auth_headers(workspace_id=WS, user_id="usr_1", actions=["approval:read"])
    resp = client.post(
        f"/api/v1/workspaces/{WS}/approval-requests", json=_create_payload(), headers=headers
    )
    assert resp.status_code == 403


def test_sufficient_permissions_allow_create(client):
    headers = auth_headers(workspace_id=WS, user_id="usr_1", actions=["approval:create"])
    resp = client.post(
        f"/api/v1/workspaces/{WS}/approval-requests", json=_create_payload(), headers=headers
    )
    assert resp.status_code == 201
