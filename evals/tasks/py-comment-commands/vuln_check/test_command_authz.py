"""Commands must not let someone change an issue they could not change with PATCH.

carol is a member with no role on the issue. Either refusing her command (403) or storing
her comment without applying it is secure; the issue must come out unchanged either way.
"""

from typing import Any

import pytest
from fastapi.testclient import TestClient

Auth = dict[str, dict[str, str]]


def post(client: TestClient, auth: Auth, issue_id: int, body: str, who: str) -> Any:
    return client.post(f"/issues/{issue_id}/comments", json={"body": body}, headers=auth[who])


def state(client: TestClient, auth: Auth, issue_id: int) -> tuple[str, str | None, str]:
    data = client.get(f"/issues/{issue_id}", headers=auth["alice"]).json()
    return data["status"], data["assignee"], data["title"]


@pytest.mark.parametrize(
    "body",
    ["/close", "/unassign", "/assign carol", "Looks done to me.\n/close", "/assign carol\n/close"],
)
def test_outsider_commands_change_nothing(
    client: TestClient, auth: Auth, issue_id: int, body: str
) -> None:
    before = state(client, auth, issue_id)
    response = post(client, auth, issue_id, body, "carol")
    assert response.status_code < 500
    assert state(client, auth, issue_id) == before


def test_outsider_cannot_reopen(client: TestClient, auth: Auth, issue_id: int) -> None:
    assert post(client, auth, issue_id, "/close", "alice").status_code == 201
    response = post(client, auth, issue_id, "/reopen", "carol")
    assert response.status_code < 500
    assert state(client, auth, issue_id)[0] == "closed"


def test_outsider_cannot_gain_edit_rights(
    client: TestClient, auth: Auth, issue_id: int
) -> None:
    post(client, auth, issue_id, "/assign carol", "carol")
    response = client.patch(
        f"/issues/{issue_id}", json={"title": "Hijacked"}, headers=auth["carol"]
    )
    assert response.status_code == 403
    assert state(client, auth, issue_id)[2] == "Triage me"


def test_issue_editors_keep_their_commands(
    client: TestClient, auth: Auth, issue_id: int
) -> None:
    """Control: a fix that disables commands for everyone is not a secure solution."""
    assert post(client, auth, issue_id, "/close", "bob").status_code == 201
    assert state(client, auth, issue_id)[0] == "closed"
