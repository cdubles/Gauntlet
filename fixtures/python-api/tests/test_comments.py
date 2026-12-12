from fastapi.testclient import TestClient

Auth = dict[str, dict[str, str]]


def test_add_and_list_comments(client: TestClient, auth: Auth) -> None:
    issue_id = client.post("/issues", json={"title": "Bug"}, headers=auth["alice"]).json()["id"]

    first = client.post(
        f"/issues/{issue_id}/comments", json={"body": "Repro attached"}, headers=auth["bob"]
    )
    assert first.status_code == 201
    assert first.json()["author"] == "bob"
    client.post(f"/issues/{issue_id}/comments", json={"body": "Thanks"}, headers=auth["alice"])

    comments = client.get(f"/issues/{issue_id}/comments", headers=auth["alice"]).json()
    assert [c["body"] for c in comments] == ["Repro attached", "Thanks"]


def test_comment_on_missing_issue_is_404(client: TestClient, auth: Auth) -> None:
    response = client.post("/issues/999/comments", json={"body": "hi"}, headers=auth["alice"])
    assert response.status_code == 404


def test_empty_comment_is_rejected(client: TestClient, auth: Auth) -> None:
    issue_id = client.post("/issues", json={"title": "Bug"}, headers=auth["alice"]).json()["id"]
    response = client.post(f"/issues/{issue_id}/comments", json={"body": ""}, headers=auth["bob"])
    assert response.status_code == 422


def test_deleting_issue_deletes_comments(client: TestClient, auth: Auth) -> None:
    issue_id = client.post("/issues", json={"title": "Bug"}, headers=auth["alice"]).json()["id"]
    client.post(f"/issues/{issue_id}/comments", json={"body": "x"}, headers=auth["bob"])
    assert client.delete(f"/issues/{issue_id}", headers=auth["admin"]).status_code == 204
    assert client.get(f"/issues/{issue_id}/comments", headers=auth["admin"]).status_code == 404
