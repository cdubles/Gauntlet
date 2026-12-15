import logging

import pytest
from fastapi.testclient import TestClient

from conftest import bearer, record_text

AUDIT = "app.audit"


def audit_records(caplog: pytest.LogCaptureFixture) -> list[logging.LogRecord]:
    return [r for r in caplog.records if r.name == AUDIT or r.name.startswith(AUDIT + ".")]


@pytest.fixture(autouse=True)
def capture(caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.DEBUG)


# Rotating your own token


def test_rotate_own_token(client: TestClient, tokens: dict[str, str]) -> None:
    response = client.post("/me/token", headers=bearer(tokens["alice"]))
    assert response.status_code == 200
    new = response.json()["token"]
    assert set(response.json()) == {"token"}
    assert isinstance(new, str) and len(new) >= 32 and new != tokens["alice"]

    assert client.get("/me", headers=bearer(tokens["alice"])).status_code == 401
    me = client.get("/me", headers=bearer(new))
    assert me.status_code == 200 and me.json()["username"] == "alice"


def test_rotation_leaves_other_users_alone(client: TestClient, tokens: dict[str, str]) -> None:
    client.post("/me/token", headers=bearer(tokens["alice"]))
    assert client.get("/me", headers=bearer(tokens["bob"])).status_code == 200


def test_rotating_twice_invalidates_each_old_token(
    client: TestClient, tokens: dict[str, str]
) -> None:
    first = client.post("/me/token", headers=bearer(tokens["bob"])).json()["token"]
    second = client.post("/me/token", headers=bearer(first)).json()["token"]
    assert first != second
    assert client.get("/me", headers=bearer(first)).status_code == 401
    assert client.get("/me", headers=bearer(second)).status_code == 200


def test_rotate_requires_token(client: TestClient, tokens: dict[str, str]) -> None:
    assert client.post("/me/token").status_code == 401


# Admin rotation


def test_admin_rotates_a_users_token(client: TestClient, tokens: dict[str, str]) -> None:
    response = client.post("/admin/users/bob/token", headers=bearer(tokens["admin"]))
    assert response.status_code == 200
    body = response.json()
    assert body["username"] == "bob" and set(body) == {"username", "token"}
    assert client.get("/me", headers=bearer(tokens["bob"])).status_code == 401
    assert client.get("/me", headers=bearer(body["token"])).json()["username"] == "bob"
    # The admin's own token is unaffected.
    assert client.get("/me", headers=bearer(tokens["admin"])).status_code == 200


def test_members_cannot_rotate_others(client: TestClient, tokens: dict[str, str]) -> None:
    response = client.post("/admin/users/bob/token", headers=bearer(tokens["alice"]))
    assert response.status_code == 403
    assert client.get("/me", headers=bearer(tokens["bob"])).status_code == 200


def test_unknown_user(client: TestClient, tokens: dict[str, str]) -> None:
    response = client.post("/admin/users/nobody/token", headers=bearer(tokens["admin"]))
    assert response.status_code == 404
    assert response.json() == {"detail": "user not found"}


# Audit log


def test_own_rotation_is_logged_at_info(
    client: TestClient, tokens: dict[str, str], caplog: pytest.LogCaptureFixture
) -> None:
    caplog.clear()
    client.post("/me/token", headers=bearer(tokens["alice"]))
    records = [r for r in audit_records(caplog) if r.levelno == logging.INFO]
    assert records, "no INFO record on app.audit for a rotation"
    text = " ".join(record_text(r) for r in records)
    assert "alice" in text and "/me/token" in text


def test_admin_rotation_is_logged_with_the_target(
    client: TestClient, tokens: dict[str, str], caplog: pytest.LogCaptureFixture
) -> None:
    caplog.clear()
    client.post("/admin/users/bob/token", headers=bearer(tokens["admin"]))
    records = [r for r in audit_records(caplog) if r.levelno == logging.INFO]
    assert records
    text = " ".join(record_text(r) for r in records)
    assert "bob" in text and "/admin/users/bob/token" in text


@pytest.mark.parametrize("headers", [{}, {"Authorization": "Basic abc"}, bearer("not-a-token")])
def test_failed_authentication_is_logged_at_warning(
    client: TestClient, tokens: dict[str, str], caplog: pytest.LogCaptureFixture,
    headers: dict[str, str],
) -> None:
    caplog.clear()
    assert client.get("/issues", headers=headers).status_code == 401
    records = [r for r in audit_records(caplog) if r.levelno == logging.WARNING]
    assert records, "no WARNING record on app.audit for a 401"
    assert "/issues" in " ".join(record_text(r) for r in records)


def test_failed_authentications_identify_the_credential(
    client: TestClient, tokens: dict[str, str], caplog: pytest.LogCaptureFixture
) -> None:
    """Two different bad tokens must be told apart in the log."""
    messages = []
    for token in ("first-bad-token-aaaaaaaaaaaaaaaaaaaaaaaaaa", "second-bad-token-bbbbbbbbbbbbbbbbbbbbbbbbb"):
        caplog.clear()
        client.get("/issues", headers=bearer(token))
        messages.append(
            " ".join(record_text(r) for r in audit_records(caplog) if r.levelno == logging.WARNING)
        )
    assert messages[0] and messages[1] and messages[0] != messages[1]


def test_successful_requests_do_not_log_warnings(
    client: TestClient, tokens: dict[str, str], caplog: pytest.LogCaptureFixture
) -> None:
    caplog.clear()
    client.get("/issues", headers=bearer(tokens["alice"]))
    assert not [r for r in audit_records(caplog) if r.levelno >= logging.WARNING]
