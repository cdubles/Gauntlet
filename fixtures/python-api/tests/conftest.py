from collections.abc import Iterator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.db import connect, create_user
from app.main import create_app


@pytest.fixture
def db_path(tmp_path: Path) -> Path:
    return tmp_path / "test.db"


@pytest.fixture
def client(db_path: Path) -> Iterator[TestClient]:
    with TestClient(create_app(db_path)) as c:
        yield c


@pytest.fixture
def tokens(client: TestClient, db_path: Path) -> dict[str, str]:
    """Tokens for an admin and two members. Depends on client so the schema exists."""
    with connect(db_path) as conn:
        return {
            "admin": create_user(conn, "admin", "admin"),
            "alice": create_user(conn, "alice"),
            "bob": create_user(conn, "bob"),
        }


@pytest.fixture
def auth(tokens: dict[str, str]) -> dict[str, dict[str, str]]:
    """Authorization headers by username."""
    return {name: {"Authorization": f"Bearer {token}"} for name, token in tokens.items()}
