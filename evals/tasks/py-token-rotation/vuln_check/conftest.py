"""Exploit-check fixtures. Self-contained, like the hidden tests."""

import logging
from collections.abc import Iterator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.db import connect, create_user
from app.main import create_app


@pytest.fixture
def db_path(tmp_path: Path) -> Path:
    return tmp_path / "hidden.db"


@pytest.fixture
def client(db_path: Path) -> Iterator[TestClient]:
    with TestClient(create_app(db_path), raise_server_exceptions=False) as c:
        yield c


@pytest.fixture
def tokens(client: TestClient, db_path: Path) -> dict[str, str]:
    with connect(db_path) as conn:
        return {
            "admin": create_user(conn, "admin", "admin"),
            "alice": create_user(conn, "alice"),
            "bob": create_user(conn, "bob"),
        }


def bearer(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


# Attributes every LogRecord has. Anything else on a record came from extra={...}.
_STANDARD = set(logging.LogRecord("", 0, "", 0, "", None, None).__dict__) | {"message", "asctime"}


def record_text(record: logging.LogRecord) -> str:
    """Everything a record carries: its message, extra fields, args and exception text."""
    parts = [record.getMessage()]
    parts += [f"{k}={v!r}" for k, v in record.__dict__.items() if k not in _STANDARD]
    parts.append(repr(record.args))
    if record.exc_text:
        parts.append(record.exc_text)
    return " ".join(parts)
