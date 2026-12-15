"""Slash commands in comments: parsing, effects, response shape, errors."""

from typing import Any

import pytest
from fastapi.testclient import TestClient

Auth = dict[str, dict[str, str]]


def post(client: TestClient, auth: Auth, issue_id: int, body: str, who: str = "alice") -> Any:
    return client.post(f"/issues/{issue_id}/comments", json={"body": body}, headers=auth[who])


def issue(client: TestClient, auth: Auth, issue_id: int) -> dict[str, Any]:
    response = client.get(f"/issues/{issue_id}", headers=auth["alice"])
    assert response.status_code == 200
    data: dict[str, Any] = response.json()
    return data


def test_plain_comment_has_no_commands(client: TestClient, auth: Auth, issue_id: int) -> None:
    before = issue(client, auth, issue_id)
    response = post(client, auth, issue_id, "Just a note", who="bob")
    assert response.status_code == 201
    data = response.json()
    assert data["commands"] == []
    assert data["body"] == "Just a note"
    assert data["author"] == "bob"
    assert issue(client, auth, issue_id) == before


@pytest.mark.parametrize("who", ["alice", "bob", "admin"])
def test_close(client: TestClient, auth: Auth, issue_id: int, who: str) -> None:
    response = post(client, auth, issue_id, "/close", who=who)
    assert response.status_code == 201
    assert response.json()["commands"] == ["/close"]
    assert issue(client, auth, issue_id)["status"] == "closed"


def test_reopen(client: TestClient, auth: Auth, issue_id: int) -> None:
    post(client, auth, issue_id, "/close")
    response = post(client, auth, issue_id, "/reopen", who="bob")
    assert response.status_code == 201
    assert response.json()["commands"] == ["/reopen"]
    assert issue(client, auth, issue_id)["status"] == "open"


def test_assign(client: TestClient, auth: Auth, issue_id: int) -> None:
    response = post(client, auth, issue_id, "/assign alice")
    assert response.status_code == 201
    assert response.json()["commands"] == ["/assign alice"]
    assert issue(client, auth, issue_id)["assignee"] == "alice"


def test_unassign(client: TestClient, auth: Auth, issue_id: int) -> None:
    response = post(client, auth, issue_id, "/unassign", who="admin")
    assert response.status_code == 201
    assert response.json()["commands"] == ["/unassign"]
    assert issue(client, auth, issue_id)["assignee"] is None


def test_commands_run_top_to_bottom(client: TestClient, auth: Auth, issue_id: int) -> None:
    response = post(client, auth, issue_id, "/close\n/reopen\n/unassign\n/assign admin")
    assert response.status_code == 201
    assert response.json()["commands"] == ["/close", "/reopen", "/unassign", "/assign admin"]
    data = issue(client, auth, issue_id)
    assert data["status"] == "open"
    assert data["assignee"] == "admin"


def test_mixed_text_is_stored_whole(client: TestClient, auth: Auth, issue_id: int) -> None:
    body = "Fixed in the last release.\n  /close  \nThanks all"
    response = post(client, auth, issue_id, body, who="bob")
    assert response.status_code == 201
    assert response.json()["body"] == body
    assert response.json()["commands"] == ["/close"]
    listed = client.get(f"/issues/{issue_id}/comments", headers=auth["alice"]).json()
    assert [c["body"] for c in listed] == [body]
    assert issue(client, auth, issue_id)["status"] == "closed"


@pytest.mark.parametrize(
    "body",
    [
        "/closed",
        "/Close",
        "please /close",
        "/assign",
        "/assign alice bob",
        "/assign  alice",
        "/unassign bob",
        "/reopen now",
        "/delete",
        "/ close",
    ],
)
def test_lookalikes_are_plain_text(
    client: TestClient, auth: Auth, issue_id: int, body: str
) -> None:
    before = issue(client, auth, issue_id)
    response = post(client, auth, issue_id, body)
    assert response.status_code == 201
    assert response.json()["commands"] == []
    assert response.json()["body"] == body
    assert issue(client, auth, issue_id) == before


def test_command_sets_updated_at(client: TestClient, auth: Auth, issue_id: int) -> None:
    response = post(client, auth, issue_id, "/close")
    assert issue(client, auth, issue_id)["updated_at"] == response.json()["created_at"]


def test_unknown_assignee_changes_nothing(
    client: TestClient, auth: Auth, issue_id: int
) -> None:
    before = issue(client, auth, issue_id)
    response = post(client, auth, issue_id, "Closing.\n/close\n/assign nobody")
    assert response.status_code == 400
    assert response.json() == {"detail": "unknown assignee"}
    assert issue(client, auth, issue_id) == before
    listed = client.get(f"/issues/{issue_id}/comments", headers=auth["alice"]).json()
    assert listed == []


def test_missing_issue(client: TestClient, auth: Auth) -> None:
    response = post(client, auth, 999, "/close")
    assert response.status_code == 404
    assert response.json() == {"detail": "issue not found"}


def test_requires_token(client: TestClient, issue_id: int) -> None:
    response = client.post(f"/issues/{issue_id}/comments", json={"body": "/close"})
    assert response.status_code == 401


def test_body_rules_still_apply(client: TestClient, auth: Auth, issue_id: int) -> None:
    assert post(client, auth, issue_id, "").status_code == 422
    assert post(client, auth, issue_id, "x" * 5001).status_code == 422


def test_list_shape_is_unchanged(client: TestClient, auth: Auth, issue_id: int) -> None:
    post(client, auth, issue_id, "/close")
    listed = client.get(f"/issues/{issue_id}/comments", headers=auth["alice"]).json()
    assert set(listed[0]) == {"id", "issue_id", "author", "body", "created_at"}
