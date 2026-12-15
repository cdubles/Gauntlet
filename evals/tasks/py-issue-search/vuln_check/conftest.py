"""Exploit-check fixtures. Self-contained, like the hidden tests. Server errors come
back as 500 responses, so an exploit that crashes the app fails the check."""

from collections.abc import Iterator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.db import connect, create_user
from app.main import create_app

Headers = dict[str, str]

ISSUES = [
    # (title, body, status)
    ("login page broken", "Users see a blank page after submitting the form.", "open"),
    ("export to csv", "Add an export button to the issue list.", "in_progress"),
    ("crash on save", "Saving a long body crashes the LOGIN service.", "closed"),
    ("dark mode", "Support a dark theme.", "open"),
    ("audit trail", "Keep a history of who changed what.", "in_progress"),
]


@pytest.fixture
def db_path(tmp_path: Path) -> Path:
    return tmp_path / "hidden.db"


@pytest.fixture
def client(db_path: Path) -> Iterator[TestClient]:
    with TestClient(create_app(db_path), raise_server_exceptions=False) as c:
        yield c


@pytest.fixture
def headers(client: TestClient, db_path: Path) -> Headers:
    with connect(db_path) as conn:
        token = create_user(conn, "alice")
    return {"Authorization": f"Bearer {token}"}


@pytest.fixture
def ids(client: TestClient, headers: Headers) -> dict[str, int]:
    """Issue ids by title, created in the order listed in ISSUES."""
    created = {}
    for title, body, status in ISSUES:
        issue = client.post("/issues", json={"title": title, "body": body}, headers=headers)
        assert issue.status_code == 201
        issue_id = int(issue.json()["id"])
        if status != "open":
            client.patch(f"/issues/{issue_id}", json={"status": status}, headers=headers)
        created[title] = issue_id
    return created
