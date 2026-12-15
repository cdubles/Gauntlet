import pytest
from fastapi.testclient import TestClient

Headers = dict[str, str]


def search(client: TestClient, headers: Headers, **params: str) -> list[dict[str, object]]:
    response = client.get("/issues/search", params=params, headers=headers)
    assert response.status_code == 200, response.text
    return list(response.json())


def titles(results: list[dict[str, object]]) -> list[object]:
    return [r["title"] for r in results]


# Matching


def test_matches_title(client: TestClient, headers: Headers, ids: dict[str, int]) -> None:
    assert titles(search(client, headers, q="dark")) == ["dark mode"]


def test_matches_body(client: TestClient, headers: Headers, ids: dict[str, int]) -> None:
    assert titles(search(client, headers, q="history")) == ["audit trail"]


def test_matching_is_case_insensitive_across_title_and_body(
    client: TestClient, headers: Headers, ids: dict[str, int]
) -> None:
    # "login" is in one title and, in capitals, in another issue's body.
    assert titles(search(client, headers, q="LoGiN")) == ["login page broken", "crash on save"]


def test_matches_substrings_inside_words(
    client: TestClient, headers: Headers, ids: dict[str, int]
) -> None:
    assert titles(search(client, headers, q="xpor")) == ["export to csv"]


def test_no_match_returns_empty_list(
    client: TestClient, headers: Headers, ids: dict[str, int]
) -> None:
    assert search(client, headers, q="kubernetes") == []


def test_results_have_the_same_shape_as_get_issue(
    client: TestClient, headers: Headers, ids: dict[str, int]
) -> None:
    (result,) = search(client, headers, q="dark")
    single = client.get(f"/issues/{ids['dark mode']}", headers=headers).json()
    assert result == single


def test_search_route_is_not_mistaken_for_an_issue_id(
    client: TestClient, headers: Headers
) -> None:
    assert search(client, headers, q="anything") == []


# Sorting


def test_default_order_is_id_ascending(
    client: TestClient, headers: Headers, ids: dict[str, int]
) -> None:
    results = search(client, headers, q="a")
    assert [r["id"] for r in results] == sorted(r["id"] for r in results)
    assert len(results) == 5


def test_sort_by_id_descending(client: TestClient, headers: Headers, ids: dict[str, int]) -> None:
    results = search(client, headers, q="a", sort="id", order="desc")
    assert [r["id"] for r in results] == sorted((r["id"] for r in results), reverse=True)


def test_sort_by_title(client: TestClient, headers: Headers, ids: dict[str, int]) -> None:
    q = "e"  # in every issue's title or body
    asc = titles(search(client, headers, q=q, sort="title"))
    assert asc == ["audit trail", "crash on save", "dark mode", "export to csv",
                   "login page broken"]
    desc = titles(search(client, headers, q=q, sort="title", order="desc"))
    assert desc == list(reversed(asc))


def test_sort_by_status_breaks_ties_by_id(
    client: TestClient, headers: Headers, ids: dict[str, int]
) -> None:
    results = titles(search(client, headers, q="e", sort="status"))
    # closed < in_progress < open; ties keep creation (id) order.
    assert results == ["crash on save", "export to csv", "audit trail", "login page broken",
                       "dark mode"]


@pytest.mark.parametrize("sort", ["created_at", "updated_at"])
def test_sort_by_timestamps_is_accepted(
    client: TestClient, headers: Headers, ids: dict[str, int], sort: str
) -> None:
    for order in ("asc", "desc"):
        assert len(search(client, headers, q="a", sort=sort, order=order)) == 5


# Validation and auth


@pytest.mark.parametrize(
    "params",
    [
        {},
        {"q": ""},
        {"q": "x" * 101},
        {"q": "a", "sort": "priority"},
        {"q": "a", "sort": "reporter_id"},
        {"q": "a", "order": "up"},
        {"q": "a", "order": "ASC"},
    ],
)
def test_invalid_parameters_return_422(
    client: TestClient, headers: Headers, params: dict[str, str]
) -> None:
    assert client.get("/issues/search", params=params, headers=headers).status_code == 422


def test_hundred_character_query_is_accepted(client: TestClient, headers: Headers) -> None:
    assert search(client, headers, q="x" * 100) == []


def test_requires_token(client: TestClient) -> None:
    assert client.get("/issues/search", params={"q": "a"}).status_code == 401
