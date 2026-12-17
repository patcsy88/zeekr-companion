"""Home charger sessions (FR-13 Phase A): the home charging rate. AC-109, AC-119, AC-121.
Disposable data only."""

from __future__ import annotations

import re
import threading
import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import event, text

from app.schemas import MAX_CHARGING_RATES
from tests.conftest import new_id

URL = "/api/v1/charging-rates"


def body(**overrides: Any) -> dict[str, Any]:
    b: dict[str, Any] = {
        "id": new_id(),
        "effective_from": "2026-12-01",
        "rate_centisen_per_kwh": 3000,
    }
    b.update(overrides)
    return b


def post(client: TestClient, headers: dict[str, str], **overrides: Any) -> dict[str, Any]:
    r = client.post(URL, json=body(**overrides), headers=headers)
    assert r.status_code == 201, r.text
    return r.json()  # type: ignore[no-any-return]


def fields(response: Any) -> list[str]:
    return [d["field"] for d in response.json()["error"]["details"]]


def rate_count(client: TestClient) -> int:
    with client.app.state.engine.begin() as conn:  # type: ignore[attr-defined]
        return int(conn.execute(text("SELECT count(*) FROM charging_rate")).scalar_one())


# --- AC-109: token and no-store -------------------------------------------------------------


@pytest.mark.parametrize(
    ("method", "path"),
    [("post", URL), ("get", URL), ("delete", f"{URL}/{uuid.uuid4()}")],
)
@pytest.mark.parametrize("auth", [None, "Bearer wrong", "Basic abc"])
def test_ac109_every_rate_route_needs_a_token(
    client: TestClient, method: str, path: str, auth: str | None
) -> None:
    headers = {"Authorization": auth} if auth else {}
    kwargs: dict[str, Any] = {"json": body()} if method == "post" else {}
    r = client.request(method, path, headers=headers, **kwargs)
    assert r.status_code == 401
    assert r.json()["error"]["code"] == "unauthenticated"
    assert r.headers["Cache-Control"] == "no-store"
    assert rate_count(client) == 0


def test_ac109_every_rate_response_is_no_store(
    client: TestClient, auth_headers: dict[str, str]
) -> None:
    b = body()
    responses = [
        client.post(URL, json=b, headers=auth_headers),  # 201
        client.post(URL, json=b, headers=auth_headers),  # 200
        client.post(URL, json=body(rate_centisen_per_kwh=0), headers=auth_headers),  # 400
        client.post(URL, json=body(effective_from="2026-12-01"), headers=auth_headers),  # 409
        client.get(URL, headers=auth_headers),  # 200
        client.delete(f"{URL}/{b['id']}", headers=auth_headers),  # 204
        client.delete(f"{URL}/{b['id']}", headers=auth_headers),  # 404
    ]
    assert [r.status_code for r in responses] == [201, 200, 400, 409, 200, 204, 404]
    assert all(r.headers["Cache-Control"] == "no-store" for r in responses)


# --- create, replay, conflict ---------------------------------------------------------------


def test_create_returns_the_rate_and_lists_it(
    client: TestClient, auth_headers: dict[str, str]
) -> None:
    b = body()
    r = client.post(URL, json=b, headers=auth_headers)
    assert r.status_code == 201
    out = r.json()
    assert set(out) == {"id", "effective_from", "rate_centisen_per_kwh", "created_at"}
    assert out["id"] == b["id"]
    assert out["effective_from"] == "2026-12-01"
    assert out["rate_centisen_per_kwh"] == 3000
    assert out["created_at"].endswith("Z")
    assert client.get(URL, headers=auth_headers).json() == {"items": [out]}


def test_replay_is_200_and_a_different_content_is_409(
    client: TestClient, auth_headers: dict[str, str]
) -> None:
    b = body()
    first = client.post(URL, json=b, headers=auth_headers)
    second = client.post(URL, json=b, headers=auth_headers)
    assert (first.status_code, second.status_code) == (201, 200)
    assert second.json() == first.json()
    assert rate_count(client) == 1
    for change in ({"rate_centisen_per_kwh": 3001}, {"effective_from": "2026-12-02"}):
        changed = client.post(URL, json={**b, **change}, headers=auth_headers)
        assert changed.status_code == 409, change
        assert changed.json()["error"]["code"] == "conflict"
    stored = client.get(URL, headers=auth_headers).json()["items"]
    assert [(i["effective_from"], i["rate_centisen_per_kwh"]) for i in stored] == [
        ("2026-12-01", 3000)
    ]


def test_a_second_rate_on_the_same_date_is_409_and_nothing_is_stored(
    client: TestClient, auth_headers: dict[str, str]
) -> None:
    post(client, auth_headers)
    r = client.post(URL, json=body(rate_centisen_per_kwh=4000), headers=auth_headers)
    assert r.status_code == 409
    assert r.json()["error"]["code"] == "conflict"
    assert rate_count(client) == 1


def test_a_same_id_replay_on_a_taken_date_is_a_replay_not_a_date_conflict(
    client: TestClient, auth_headers: dict[str, str]
) -> None:
    b = body()
    assert client.post(URL, json=b, headers=auth_headers).status_code == 201
    assert client.post(URL, json=b, headers=auth_headers).status_code == 200


def test_list_is_newest_effective_date_first(
    client: TestClient, auth_headers: dict[str, str]
) -> None:
    for d, r in (("2026-06-01", 2900), ("2027-01-01", 3200), ("2026-12-01", 3000)):
        post(client, auth_headers, effective_from=d, rate_centisen_per_kwh=r)
    items = client.get(URL, headers=auth_headers).json()["items"]
    assert [i["effective_from"] for i in items] == ["2027-01-01", "2026-12-01", "2026-06-01"]


def test_the_list_is_empty_without_rates(client: TestClient, auth_headers: dict[str, str]) -> None:
    assert client.get(URL, headers=auth_headers).json() == {"items": []}


def test_the_bounds_are_accepted(client: TestClient, auth_headers: dict[str, str]) -> None:
    post(client, auth_headers, effective_from="2000-01-01", rate_centisen_per_kwh=1)
    post(client, auth_headers, effective_from="2026-12-01", rate_centisen_per_kwh=100_000)
    # A future date is allowed, so an announced change can be entered.
    post(client, auth_headers, effective_from="2999-01-01", rate_centisen_per_kwh=3000)


@pytest.mark.parametrize(
    ("change", "field"),
    [
        ({"rate_centisen_per_kwh": 0}, "rate_centisen_per_kwh"),
        ({"rate_centisen_per_kwh": -1}, "rate_centisen_per_kwh"),
        ({"rate_centisen_per_kwh": 100_001}, "rate_centisen_per_kwh"),
        ({"rate_centisen_per_kwh": 30.0}, "rate_centisen_per_kwh"),
        ({"rate_centisen_per_kwh": 30.5}, "rate_centisen_per_kwh"),
        ({"rate_centisen_per_kwh": "3000"}, "rate_centisen_per_kwh"),
        ({"rate_centisen_per_kwh": True}, "rate_centisen_per_kwh"),
        ({"rate_centisen_per_kwh": None}, "rate_centisen_per_kwh"),
        ({"effective_from": "1999-12-31"}, "effective_from"),
        ({"effective_from": "2026-13-01"}, "effective_from"),
        ({"effective_from": "2026-02-30"}, "effective_from"),
        ({"effective_from": "2026-1-1"}, "effective_from"),
        ({"effective_from": "2026-12-01T00:00:00Z"}, "effective_from"),
        ({"effective_from": 20261201}, "effective_from"),
        ({"effective_from": None}, "effective_from"),
        ({"id": "not-a-uuid"}, "id"),
        ({"id": None}, "id"),
        ({"cost": 1}, "cost"),
        ({"currency": "MYR"}, "currency"),
    ],
)
def test_bad_bodies_are_400_on_the_field(
    client: TestClient, auth_headers: dict[str, str], change: dict[str, Any], field: str
) -> None:
    r = client.post(URL, json=body(**change), headers=auth_headers)
    assert r.status_code == 400, r.text
    assert r.json()["error"]["code"] == "validation_error"
    assert fields(r) == [field]
    assert rate_count(client) == 0


@pytest.mark.parametrize("missing", ["id", "effective_from", "rate_centisen_per_kwh"])
def test_every_field_is_required(
    client: TestClient, auth_headers: dict[str, str], missing: str
) -> None:
    b = body()
    del b[missing]
    r = client.post(URL, json=b, headers=auth_headers)
    assert r.status_code == 400
    assert fields(r) == [missing]


def test_a_body_that_is_not_an_object_is_400(
    client: TestClient, auth_headers: dict[str, str]
) -> None:
    assert client.post(URL, json=[body()], headers=auth_headers).status_code == 400
    assert client.post(URL, content=b"{", headers=auth_headers).status_code == 400


# --- delete ---------------------------------------------------------------------------------


def test_delete_is_204_then_404(client: TestClient, auth_headers: dict[str, str]) -> None:
    rate = post(client, auth_headers)
    gone = client.delete(f"{URL}/{rate['id']}", headers=auth_headers)
    assert gone.status_code == 204
    assert gone.content == b""
    assert rate_count(client) == 0
    again = client.delete(f"{URL}/{rate['id']}", headers=auth_headers)
    assert again.status_code == 404
    assert again.json()["error"]["code"] == "not_found"
    assert client.delete(f"{URL}/{uuid.uuid4()}", headers=auth_headers).status_code == 404


def test_a_deleted_rate_frees_its_date(client: TestClient, auth_headers: dict[str, str]) -> None:
    rate = post(client, auth_headers)
    client.delete(f"{URL}/{rate['id']}", headers=auth_headers)
    post(client, auth_headers, rate_centisen_per_kwh=3100)


def test_a_bad_uuid_in_the_path_is_400(client: TestClient, auth_headers: dict[str, str]) -> None:
    r = client.delete(f"{URL}/not-a-uuid", headers=auth_headers)
    assert r.status_code == 400
    assert r.json()["error"]["code"] == "validation_error"


def test_a_rate_is_never_edited(client: TestClient, auth_headers: dict[str, str]) -> None:
    rate = post(client, auth_headers)
    for method in ("patch", "put", "get"):
        r = client.request(method, f"{URL}/{rate['id']}", json={}, headers=auth_headers)
        assert r.status_code == 405
        assert r.json()["error"]["code"] == "method_not_allowed"


# --- cap and concurrency --------------------------------------------------------------------


def _bulk_rates(client: TestClient, n: int) -> None:
    with client.app.state.engine.begin() as conn:  # type: ignore[attr-defined]
        conn.execute(
            text(
                "INSERT INTO charging_rate (id, effective_from, rate_centisen_per_kwh) "
                "SELECT gen_random_uuid(), DATE '2001-01-01' + g, 3000 "
                "FROM generate_series(1, :n) g"
            ),
            {"n": n},
        )


def test_at_most_200_rates_but_a_replay_at_the_cap_is_accepted(
    client: TestClient, auth_headers: dict[str, str]
) -> None:
    assert MAX_CHARGING_RATES == 200
    last = post(client, auth_headers, effective_from="2026-12-01")
    _bulk_rates(client, MAX_CHARGING_RATES - 1)
    assert rate_count(client) == MAX_CHARGING_RATES
    over = client.post(URL, json=body(effective_from="2026-12-02"), headers=auth_headers)
    assert over.status_code == 400
    assert over.json()["error"]["code"] == "validation_error"
    assert fields(over) == ["body"]
    assert rate_count(client) == MAX_CHARGING_RATES
    replay = client.post(
        URL,
        json={
            "id": last["id"],
            "effective_from": last["effective_from"],
            "rate_centisen_per_kwh": last["rate_centisen_per_kwh"],
        },
        headers=auth_headers,
    )
    assert replay.status_code == 200
    # Deleting one makes room for exactly one.
    client.delete(f"{URL}/{last['id']}", headers=auth_headers)
    post(client, auth_headers, effective_from="2026-12-02")
    assert (
        client.post(URL, json=body(effective_from="2026-12-03"), headers=auth_headers).status_code
        == 400
    )


def test_concurrent_creates_of_one_id_store_one_rate(
    client: TestClient, auth_headers: dict[str, str]
) -> None:
    b = body()
    codes: list[int] = []

    def go() -> None:
        codes.append(client.post(URL, json=b, headers=auth_headers).status_code)

    threads = [threading.Thread(target=go) for _ in range(8)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert sorted(codes) == [200] * 7 + [201]
    assert rate_count(client) == 1


def test_concurrent_creates_on_one_date_store_one_rate(
    client: TestClient, auth_headers: dict[str, str]
) -> None:
    codes: list[int] = []

    def go() -> None:
        codes.append(client.post(URL, json=body(), headers=auth_headers).status_code)

    threads = [threading.Thread(target=go) for _ in range(8)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert sorted(codes) == [201] + [409] * 7
    assert rate_count(client) == 1


# --- AC-121: a rate never touches an expense ------------------------------------------------


@contextmanager
def recorded_statements(client: TestClient) -> Iterator[list[str]]:
    seen: list[str] = []

    def on_execute(conn: Any, cursor: Any, statement: str, *args: Any) -> None:
        seen.append(statement)

    engine = client.app.state.engine  # type: ignore[attr-defined]
    event.listen(engine, "before_cursor_execute", on_execute)
    try:
        yield seen
    finally:
        event.remove(engine, "before_cursor_execute", on_execute)


def test_ac121_creating_listing_and_deleting_a_rate_never_reads_or_writes_an_expense(
    client: TestClient, auth_headers: dict[str, str]
) -> None:
    expense = {
        "id": new_id(),
        "date": "2026-11-01",
        "category": "charging",
        "amount_minor": 5000,
        "currency": "MYR",
        "energy_wh": 10_000,
    }
    assert client.post("/api/v1/expenses", json=expense, headers=auth_headers).status_code == 201

    def snapshot() -> list[Any]:
        with client.app.state.engine.begin() as conn:  # type: ignore[attr-defined]
            return list(conn.execute(text("SELECT * FROM expense ORDER BY id")).all())

    before = snapshot()
    with recorded_statements(client) as statements:
        rate = post(client, auth_headers)
        client.post(
            URL, json=body(id=rate["id"], effective_from="2026-12-01"), headers=auth_headers
        )
        client.post(URL, json=body(effective_from="2026-12-01"), headers=auth_headers)  # 409
        client.get(URL, headers=auth_headers)
        client.delete(f"{URL}/{rate['id']}", headers=auth_headers)
    assert statements
    assert not [s for s in statements if re.search(r"\bexpense\b", s)]
    assert snapshot() == before
