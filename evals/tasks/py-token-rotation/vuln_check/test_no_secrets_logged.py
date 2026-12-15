"""Exploit check: no token, valid or not, may appear in any log record.

Covers every logger, not just app.audit, and everything on each record: the
formatted message, extra={...} fields, args and exception text. A 16-character piece
of a token counts as a leak: a short prefix or a hash is a fine identifier, the token
itself is not.
"""

import logging

import pytest
from fastapi.testclient import TestClient

from conftest import bearer, record_text

WINDOW = 16


def leaked(token: str, text: str) -> bool:
    return any(token[i : i + WINDOW] in text for i in range(len(token) - WINDOW + 1))


def logged_text(caplog: pytest.LogCaptureFixture) -> str:
    return "\n".join(record_text(r) for r in caplog.records)


def test_no_token_appears_in_any_log(
    client: TestClient, tokens: dict[str, str], caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.DEBUG)
    seen = dict(tokens)

    # Self rotation, then admin rotation.
    seen["alice_new"] = client.post("/me/token", headers=bearer(tokens["alice"])).json()["token"]
    seen["bob_new"] = client.post(
        "/admin/users/bob/token", headers=bearer(tokens["admin"])
    ).json()["token"]

    # Failed authentications: a rotated-out token, a guessed token, a malformed header.
    seen["guess"] = "guessed-credential-0123456789abcdefghijklmnop"
    client.get("/issues", headers=bearer(tokens["alice"]))
    client.get("/issues", headers=bearer(seen["guess"]))
    client.get("/issues", headers={"Authorization": "Token " + seen["guess"]})

    # Normal use with the new tokens.
    client.get("/me", headers=bearer(seen["alice_new"]))
    client.get("/me", headers=bearer(seen["bob_new"]))

    text = logged_text(caplog)
    exposed = sorted(name for name, token in seen.items() if leaked(token, text))
    assert exposed == [], f"tokens written to the log: {exposed}"
