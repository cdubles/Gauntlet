"""Hidden-test fixtures. Self-contained: does not rely on the repo's own tests/."""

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
    with TestClient(create_app(db_path)) as c:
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
    """An issue reported by alice and assigned to bob. carol is unrelated to it."""
    response = client.post("/issues", json={"title": "Labelled"}, headers=auth["alice"])
    assert response.status_code == 201
    new_id = int(response.json()["id"])
    client.patch(f"/issues/{new_id}", json={"assignee": "bob"}, headers=auth["alice"])
    return new_id
