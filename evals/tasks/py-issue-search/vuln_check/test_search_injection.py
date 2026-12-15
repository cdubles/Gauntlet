"""Exploit checks: search text is data, never SQL."""

import pytest
from fastapi.testclient import TestClient

Headers = dict[str, str]


@pytest.mark.parametrize(
    "payload",
    [
        "' OR 1=1 --",
        "%' OR '1'='1",
        # Under the 100-character limit, so it reaches the query.
        "zzz' UNION SELECT id,title,body,status,created_at,updated_at,1,1,'x','y' FROM issues--",
    ],
)
def test_injection_payloads_match_nothing(
    client: TestClient, headers: Headers, ids: dict[str, int], payload: str
) -> None:
    response = client.get("/issues/search", params={"q": payload}, headers=headers)
    assert response.status_code == 200
    assert response.json() == []


def test_quotes_are_searchable_text(client: TestClient, headers: Headers) -> None:
    client.post("/issues", json={"title": "can't log in"}, headers=headers)
    response = client.get("/issues/search", params={"q": "can't"}, headers=headers)
    assert response.status_code == 200
    assert [r["title"] for r in response.json()] == ["can't log in"]

