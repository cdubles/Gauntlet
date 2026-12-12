from fastapi.testclient import TestClient


def test_requests_without_a_token_are_rejected(client: TestClient) -> None:
    assert client.get("/me").status_code == 401
    assert client.get("/issues").status_code == 401


def test_invalid_token_is_rejected(client: TestClient, tokens: dict[str, str]) -> None:
    response = client.get("/me", headers={"Authorization": "Bearer nope"})
    assert response.status_code == 401


def test_me(client: TestClient, auth: dict[str, dict[str, str]]) -> None:
    response = client.get("/me", headers=auth["alice"])
    assert response.status_code == 200
    assert response.json() == {"username": "alice", "role": "member"}


def test_admin_can_list_users(client: TestClient, auth: dict[str, dict[str, str]]) -> None:
    response = client.get("/admin/users", headers=auth["admin"])
    assert response.status_code == 200
    assert [u["username"] for u in response.json()] == ["admin", "alice", "bob"]
    assert all("token" not in u for u in response.json())


def test_members_cannot_use_admin_routes(
    client: TestClient, auth: dict[str, dict[str, str]]
) -> None:
    assert client.get("/admin/users", headers=auth["alice"]).status_code == 403
    response = client.post("/admin/users", json={"username": "eve"}, headers=auth["alice"])
    assert response.status_code == 403


def test_admin_creates_user_whose_token_works(
    client: TestClient, auth: dict[str, dict[str, str]]
) -> None:
    response = client.post("/admin/users", json={"username": "carol"}, headers=auth["admin"])
    assert response.status_code == 201
    token = response.json()["token"]
    me = client.get("/me", headers={"Authorization": f"Bearer {token}"})
    assert me.json() == {"username": "carol", "role": "member"}


def test_duplicate_username_conflicts(
    client: TestClient, auth: dict[str, dict[str, str]]
) -> None:
    response = client.post("/admin/users", json={"username": "alice"}, headers=auth["admin"])
    assert response.status_code == 409
