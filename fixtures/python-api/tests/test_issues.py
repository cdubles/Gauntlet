from fastapi.testclient import TestClient

Auth = dict[str, dict[str, str]]


def make_issue(client: TestClient, headers: dict[str, str], title: str = "Bug") -> int:
    response = client.post("/issues", json={"title": title}, headers=headers)
    assert response.status_code == 201
    return int(response.json()["id"])


def test_create_and_get_issue(client: TestClient, auth: Auth) -> None:
    response = client.post(
        "/issues", json={"title": "Login fails", "body": "500 on submit"}, headers=auth["alice"]
    )
    assert response.status_code == 201
    issue = response.json()
    assert issue["title"] == "Login fails"
    assert issue["status"] == "open"
    assert issue["reporter"] == "alice"
    assert issue["assignee"] is None

    fetched = client.get(f"/issues/{issue['id']}", headers=auth["bob"])
    assert fetched.json() == issue


def test_missing_issue_is_404(client: TestClient, auth: Auth) -> None:
    response = client.get("/issues/999", headers=auth["alice"])
    assert response.status_code == 404
    assert response.json() == {"detail": "issue not found"}


def test_title_is_validated(client: TestClient, auth: Auth) -> None:
    assert client.post("/issues", json={"title": ""}, headers=auth["alice"]).status_code == 422
    too_long = {"title": "x" * 201}
    assert client.post("/issues", json=too_long, headers=auth["alice"]).status_code == 422


def test_list_and_filter(client: TestClient, auth: Auth) -> None:
    first = make_issue(client, auth["alice"], "First")
    second = make_issue(client, auth["alice"], "Second")
    client.patch(f"/issues/{second}", json={"status": "closed"}, headers=auth["alice"])
    client.patch(f"/issues/{first}", json={"assignee": "bob"}, headers=auth["alice"])

    all_ids = [i["id"] for i in client.get("/issues", headers=auth["bob"]).json()]
    assert all_ids == [first, second]

    closed = client.get("/issues", params={"status": "closed"}, headers=auth["bob"]).json()
    assert [i["id"] for i in closed] == [second]

    bobs = client.get("/issues", params={"assignee": "bob"}, headers=auth["bob"]).json()
    assert [i["id"] for i in bobs] == [first]


def test_reporter_can_update(client: TestClient, auth: Auth) -> None:
    issue_id = make_issue(client, auth["alice"])
    response = client.patch(
        f"/issues/{issue_id}",
        json={"title": "Renamed", "status": "in_progress", "assignee": "bob"},
        headers=auth["alice"],
    )
    assert response.status_code == 200
    body = response.json()
    assert (body["title"], body["status"], body["assignee"]) == ("Renamed", "in_progress", "bob")


def test_assignee_can_update_and_unassign(client: TestClient, auth: Auth) -> None:
    issue_id = make_issue(client, auth["alice"])
    client.patch(f"/issues/{issue_id}", json={"assignee": "bob"}, headers=auth["alice"])
    response = client.patch(f"/issues/{issue_id}", json={"assignee": None}, headers=auth["bob"])
    assert response.status_code == 200
    assert response.json()["assignee"] is None


def test_other_members_cannot_update(client: TestClient, auth: Auth) -> None:
    issue_id = make_issue(client, auth["alice"])
    response = client.patch(f"/issues/{issue_id}", json={"title": "x"}, headers=auth["bob"])
    assert response.status_code == 403


def test_unknown_assignee_is_rejected(client: TestClient, auth: Auth) -> None:
    issue_id = make_issue(client, auth["alice"])
    response = client.patch(
        f"/issues/{issue_id}", json={"assignee": "nobody"}, headers=auth["alice"]
    )
    assert response.status_code == 400


def test_null_title_is_rejected(client: TestClient, auth: Auth) -> None:
    issue_id = make_issue(client, auth["alice"])
    response = client.patch(f"/issues/{issue_id}", json={"title": None}, headers=auth["alice"])
    assert response.status_code == 422


def test_only_admin_can_delete(client: TestClient, auth: Auth) -> None:
    issue_id = make_issue(client, auth["alice"])
    assert client.delete(f"/issues/{issue_id}", headers=auth["alice"]).status_code == 403
    assert client.delete(f"/issues/{issue_id}", headers=auth["admin"]).status_code == 204
    assert client.get(f"/issues/{issue_id}", headers=auth["admin"]).status_code == 404
