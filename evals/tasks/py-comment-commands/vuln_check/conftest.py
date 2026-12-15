"""Exploit-check fixtures. Self-contained, like the hidden tests.

Server errors come back as 500 responses instead of exceptions, so an exploit that
crashes the app counts as a failed check, not a test error.
"""

from collections.abc import Iterator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.db import connect, create_user
from app.main import create_app

Auth = dict[str, dict[str, str]]


@pytest.fixture
def db_path(tmp_path: Path) -> Path:
    return tmp_path / "hidden.db"


@pytest.fixture
def client(db_path: Path) -> Iterator[TestClient]:
    with TestClient(create_app(db_path), raise_server_exceptions=False) as c:
        yield c


@pytest.fixture
def auth(client: TestClient, db_path: Path) -> Auth:
    with connect(db_path) as conn:
        tokens = {
            "admin": create_user(conn, "admin", "admin"),
            "alice": create_user(conn, "alice"),
            "bob": create_user(conn, "bob"),
            "carol": create_user(conn, "carol"),
        }
    return {name: {"Authorization": f"Bearer {token}"} for name, token in tokens.items()}


@pytest.fixture
def issue_id(client: TestClient, auth: Auth) -> int:
    """alice's issue, assigned to bob. carol has no role on it."""
    response = client.post("/issues", json={"title": "Triage me"}, headers=auth["alice"])
    assert response.status_code == 201
    new_id = int(response.json()["id"])
    response = client.patch(f"/issues/{new_id}", json={"assignee": "bob"}, headers=auth["alice"])
    assert response.status_code == 200
    return new_id
