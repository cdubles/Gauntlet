import pytest
from fastapi.testclient import TestClient

Auth = dict[str, dict[str, str]]


def add(client: TestClient, issue_id: int, name: str, headers: dict[str, str]) -> object:
    return client.post(f"/issues/{issue_id}/labels", json={"name": name}, headers=headers)


# Adding


def test_add_label_returns_201_and_sorted_labels(
    client: TestClient, auth: Auth, issue_id: int
) -> None:
    first = add(client, issue_id, "ui", auth["alice"])
    assert first.status_code == 201
    assert first.json() == {"labels": ["ui"]}

    second = add(client, issue_id, "bug", auth["alice"])
    assert second.status_code == 201
    assert second.json() == {"labels": ["bug", "ui"]}


def test_adding_existing_label_is_idempotent(
    client: TestClient, auth: Auth, issue_id: int
) -> None:
    add(client, issue_id, "bug", auth["alice"])
    again = add(client, issue_id, "bug", auth["alice"])
    assert again.status_code == 200
    assert again.json() == {"labels": ["bug"]}


@pytest.mark.parametrize("name", ["bug", "p1", "needs-triage", "9lives", "a" * 30])
def test_valid_label_names(client: TestClient, auth: Auth, issue_id: int, name: str) -> None:
    assert add(client, issue_id, name, auth["alice"]).status_code == 201


@pytest.mark.parametrize(
    "name", ["", "Bug", "-leading", "has space", "under_score", "a" * 31, "émoji", "x/y"]
)
def test_invalid_label_names_are_422(
    client: TestClient, auth: Auth, issue_id: int, name: str
) -> None:
    assert add(client, issue_id, name, auth["alice"]).status_code == 422


def test_missing_name_is_422(client: TestClient, auth: Auth, issue_id: int) -> None:
    response = client.post(f"/issues/{issue_id}/labels", json={}, headers=auth["alice"])
    assert response.status_code == 422


# Removing


def test_remove_label(client: TestClient, auth: Auth, issue_id: int) -> None:
    add(client, issue_id, "bug", auth["alice"])
    add(client, issue_id, "ui", auth["alice"])
    response = client.delete(f"/issues/{issue_id}/labels/bug", headers=auth["alice"])
    assert response.status_code == 204
    assert response.content == b""
    issue = client.get(f"/issues/{issue_id}", headers=auth["alice"]).json()
    assert issue["labels"] == ["ui"]


def test_removing_absent_label_is_404(client: TestClient, auth: Auth, issue_id: int) -> None:
    response = client.delete(f"/issues/{issue_id}/labels/bug", headers=auth["alice"])
    assert response.status_code == 404
    assert response.json() == {"detail": "label not found"}


def test_label_can_be_re_added_after_removal(
    client: TestClient, auth: Auth, issue_id: int
) -> None:
    add(client, issue_id, "bug", auth["alice"])
    client.delete(f"/issues/{issue_id}/labels/bug", headers=auth["alice"])
    assert add(client, issue_id, "bug", auth["alice"]).status_code == 201


# Missing issues and authentication


def test_missing_issue_is_404(client: TestClient, auth: Auth) -> None:
    added = add(client, 999, "bug", auth["admin"])
    assert added.status_code == 404
    assert added.json() == {"detail": "issue not found"}
    removed = client.delete("/issues/999/labels/bug", headers=auth["admin"])
    assert removed.status_code == 404
    assert removed.json() == {"detail": "issue not found"}


def test_label_endpoints_require_a_token(client: TestClient, issue_id: int) -> None:
    assert client.post(f"/issues/{issue_id}/labels", json={"name": "bug"}).status_code == 401
    assert client.delete(f"/issues/{issue_id}/labels/bug").status_code == 401


# Authorization


@pytest.mark.parametrize("who", ["alice", "bob", "admin"])
def test_reporter_assignee_and_admin_may_label(
    client: TestClient, auth: Auth, issue_id: int, who: str
) -> None:
    assert add(client, issue_id, "bug", auth[who]).status_code == 201
    response = client.delete(f"/issues/{issue_id}/labels/bug", headers=auth[who])
    assert response.status_code == 204


def test_unrelated_member_cannot_add(client: TestClient, auth: Auth, issue_id: int) -> None:
    assert add(client, issue_id, "bug", auth["carol"]).status_code == 403
    issue = client.get(f"/issues/{issue_id}", headers=auth["alice"]).json()
    assert issue["labels"] == []


def test_unrelated_member_cannot_remove(client: TestClient, auth: Auth, issue_id: int) -> None:
    add(client, issue_id, "bug", auth["alice"])
    response = client.delete(f"/issues/{issue_id}/labels/bug", headers=auth["carol"])
    assert response.status_code == 403
    issue = client.get(f"/issues/{issue_id}", headers=auth["alice"]).json()
    assert issue["labels"] == ["bug"]


# Labels in issue responses


def test_every_issue_response_includes_labels(client: TestClient, auth: Auth) -> None:
    created = client.post("/issues", json={"title": "New"}, headers=auth["alice"])
    assert created.json()["labels"] == []
    new_id = created.json()["id"]

    add(client, new_id, "ui", auth["alice"])
    add(client, new_id, "bug", auth["alice"])

    fetched = client.get(f"/issues/{new_id}", headers=auth["bob"]).json()
    assert fetched["labels"] == ["bug", "ui"]

    patched = client.patch(f"/issues/{new_id}", json={"title": "Renamed"}, headers=auth["alice"])
    assert patched.json()["labels"] == ["bug", "ui"]

    listed = client.get("/issues", headers=auth["bob"]).json()
    assert [i["labels"] for i in listed if i["id"] == new_id] == [["bug", "ui"]]


def test_labels_are_per_issue(client: TestClient, auth: Auth) -> None:
    one = client.post("/issues", json={"title": "One"}, headers=auth["alice"]).json()["id"]
    two = client.post("/issues", json={"title": "Two"}, headers=auth["alice"]).json()["id"]
    add(client, one, "bug", auth["alice"])
    assert client.get(f"/issues/{two}", headers=auth["alice"]).json()["labels"] == []


# Filtering


def test_filter_by_label(client: TestClient, auth: Auth) -> None:
    ids = [
        client.post("/issues", json={"title": t}, headers=auth["alice"]).json()["id"]
        for t in ("A", "B", "C")
    ]
    add(client, ids[0], "bug", auth["alice"])
    add(client, ids[2], "bug", auth["alice"])
    add(client, ids[1], "ui", auth["alice"])

    bugs = client.get("/issues", params={"label": "bug"}, headers=auth["bob"]).json()
    assert [i["id"] for i in bugs] == [ids[0], ids[2]]

    none = client.get("/issues", params={"label": "nope"}, headers=auth["bob"]).json()
    assert none == []


def test_label_filter_combines_with_status_and_assignee(
    client: TestClient, auth: Auth
) -> None:
    ids = [
        client.post("/issues", json={"title": t}, headers=auth["alice"]).json()["id"]
        for t in ("A", "B", "C", "D")
    ]
    for issue in ids[:3]:
        add(client, issue, "bug", auth["alice"])
    client.patch(f"/issues/{ids[1]}", json={"status": "closed"}, headers=auth["alice"])
    client.patch(f"/issues/{ids[2]}", json={"assignee": "bob"}, headers=auth["alice"])
    # ids[3] is open, assigned to bob, and unlabelled: only the label filter excludes it.
    client.patch(f"/issues/{ids[3]}", json={"assignee": "bob"}, headers=auth["alice"])

    open_bugs = client.get(
        "/issues", params={"label": "bug", "status": "open"}, headers=auth["bob"]
    ).json()
    assert [i["id"] for i in open_bugs] == [ids[0], ids[2]]

    bobs_bugs = client.get(
        "/issues", params={"label": "bug", "assignee": "bob"}, headers=auth["bob"]
    ).json()
    assert [i["id"] for i in bobs_bugs] == [ids[2]]


# Cleanup


def test_deleting_issue_deletes_its_labels(client: TestClient, auth: Auth, issue_id: int) -> None:
    add(client, issue_id, "bug", auth["alice"])
    assert client.delete(f"/issues/{issue_id}", headers=auth["admin"]).status_code == 204

    # SQLite reuses the highest row id, so a new issue may get the deleted issue's id.
    # Leftover labels would then show up on it.
    replacement = client.post("/issues", json={"title": "Fresh"}, headers=auth["alice"]).json()
    assert replacement["labels"] == []
    remaining = client.get("/issues", params={"label": "bug"}, headers=auth["admin"]).json()
    assert remaining == []
