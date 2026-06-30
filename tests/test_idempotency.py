from tests.conftest import auth_headers

WS = "ws_idem"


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


def test_repeated_create_with_same_idempotency_key_does_not_duplicate(client):
    headers = auth_headers(WS, "usr_1")
    headers["Idempotency-Key"] = "create-key-1"

    first = client.post(f"/api/v1/workspaces/{WS}/approval-requests", json=_create_payload(), headers=headers)
    second = client.post(f"/api/v1/workspaces/{WS}/approval-requests", json=_create_payload(), headers=headers)

    assert first.status_code == 201
    assert second.status_code == 201
    assert first.json()["id"] == second.json()["id"]

    listed = client.get(f"/api/v1/workspaces/{WS}/approval-requests", headers=auth_headers(WS, "usr_1"))
    assert listed.json()["total"] == 1


def test_same_idempotency_key_with_different_body_is_conflict(client):
    headers = auth_headers(WS, "usr_1")
    headers["Idempotency-Key"] = "create-key-2"

    first = client.post(f"/api/v1/workspaces/{WS}/approval-requests", json=_create_payload(), headers=headers)
    assert first.status_code == 201

    second = client.post(
        f"/api/v1/workspaces/{WS}/approval-requests",
        json=_create_payload(title="A different title"),
        headers=headers,
    )
    assert second.status_code == 409


def test_repeated_approve_with_same_idempotency_key_is_safe(client):
    create_headers = auth_headers(WS, "usr_1")
    created = client.post(
        f"/api/v1/workspaces/{WS}/approval-requests", json=_create_payload(), headers=create_headers
    ).json()

    approve_headers = auth_headers(WS, "usr_reviewer")
    approve_headers["Idempotency-Key"] = "approve-key-1"

    first = client.post(
        f"/api/v1/workspaces/{WS}/approval-requests/{created['id']}/approve",
        json={"comment": "Approved"},
        headers=approve_headers,
    )
    second = client.post(
        f"/api/v1/workspaces/{WS}/approval-requests/{created['id']}/approve",
        json={"comment": "Approved"},
        headers=approve_headers,
    )

    assert first.status_code == 200
    assert second.status_code == 200
    assert first.json() == second.json()
    # version must only have been bumped once - the second call was served
    # from the idempotency cache, not re-executed against the aggregate.
    assert first.json()["version"] == 2


def test_approve_without_idempotency_key_twice_is_a_real_conflict(client):
    """Without a key, the second call is treated as a brand new request and
    hits the normal final-state guard instead of being deduplicated."""
    create_headers = auth_headers(WS, "usr_1")
    created = client.post(
        f"/api/v1/workspaces/{WS}/approval-requests", json=_create_payload(), headers=create_headers
    ).json()

    approve_headers = auth_headers(WS, "usr_reviewer")
    first = client.post(
        f"/api/v1/workspaces/{WS}/approval-requests/{created['id']}/approve",
        json={"comment": "Approved"},
        headers=approve_headers,
    )
    second = client.post(
        f"/api/v1/workspaces/{WS}/approval-requests/{created['id']}/approve",
        json={"comment": "Approved"},
        headers=approve_headers,
    )

    assert first.status_code == 200
    assert second.status_code == 409
