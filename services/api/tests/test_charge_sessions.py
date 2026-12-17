"""Home charger sessions (FR-13 Phase A): AC-109 and AC-114 to AC-122. Disposable data only.

The serial number below is a placeholder, and it is never sent: the API has no field for it.
"""

from __future__ import annotations

import base64
import datetime as dt
import http.client
import importlib
import json
import logging
import pkgutil
import re
import socket
import threading
import urllib.request
import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any

import httpx
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import event, inspect, text

from app import repositories, schemas
from app.adapters.zeekr_live import ZeekrLiveTelemetryProvider
from app.cli.export_openapi import build_schema
from app.clock import today_kl
from app.repositories import charge_sessions as sessions_repo
from app.schemas import MAX_CHARGE_SESSIONS
from app.services import advisory_checks
from app.services.reasoning import Explanation, ModelResult, build_prompt
from app.services.service_records import decode_cursor
from tests.conftest import make_settings, new_id

URL = "/api/v1/charge-sessions"
IMPORT = f"{URL}/import"
SUMMARY = f"{URL}/summary"
RATES = "/api/v1/charging-rates"
EXPENSES = "/api/v1/expenses"
BASE = dt.datetime(2026, 11, 3, 2, 0, tzinfo=dt.UTC)  # 10:00 in Kuala Lumpur


def utc(y: int, m: int, d: int, h: int = 0, mi: int = 0, s: int = 0) -> dt.datetime:
    return dt.datetime(y, m, d, h, mi, s, tzinfo=dt.UTC)


def iso(moment: dt.datetime) -> str:
    return moment.strftime("%Y-%m-%dT%H:%M:%SZ")


def sess(start: dt.datetime, minutes: int = 60, wh: int = 10_000) -> dict[str, Any]:
    return {
        "started_at": iso(start),
        "ended_at": iso(start + dt.timedelta(minutes=minutes)),
        "energy_wh": wh,
    }


def imp(
    client: TestClient, headers: dict[str, str], rows: list[dict[str, Any]], label: str = "Home"
) -> Any:
    return client.post(IMPORT, json={"charger_label": label, "sessions": rows}, headers=headers)


def fields(response: Any) -> list[str]:
    return [d["field"] for d in response.json()["error"]["details"]]


def items(client: TestClient, headers: dict[str, str], query: str = "") -> list[dict[str, Any]]:
    r = client.get(f"{URL}?limit=100{query}", headers=headers)
    assert r.status_code == 200, r.text
    return r.json()["items"]  # type: ignore[no-any-return]


def months(client: TestClient, headers: dict[str, str], query: str = "") -> list[dict[str, Any]]:
    r = client.get(f"{SUMMARY}{query}", headers=headers)
    assert r.status_code == 200, r.text
    return r.json()["months"]  # type: ignore[no-any-return]


def run_sql(client: TestClient, sql: str, **params: Any) -> Any:
    with client.app.state.engine.begin() as conn:  # type: ignore[attr-defined]
        result = conn.execute(text(sql), params)
        return result.all() if result.returns_rows else None


def count(client: TestClient) -> int:
    return int(run_sql(client, "SELECT count(*) FROM charge_session")[0][0])


def seed(
    client: TestClient,
    start: dt.datetime,
    wh: int = 10_000,
    km: int | None = None,
    label: str = "Home",
    minutes: int = 60,
    session_id: str | None = None,
) -> None:
    run_sql(
        client,
        "INSERT INTO charge_session (id, charger_label, started_at, ended_at, energy_wh, "
        "odometer_km_at_start) VALUES (:id, :l, :s, :e, :wh, :km)",
        id=session_id or str(uuid.uuid4()),
        l=label,
        s=start,
        e=start + dt.timedelta(minutes=minutes),
        wh=wh,
        km=km,
    )


def bulk_sessions(client: TestClient, n: int) -> None:
    run_sql(
        client,
        "INSERT INTO charge_session (id, charger_label, started_at, ended_at, energy_wh) "
        "SELECT gen_random_uuid(), 'Bulk', "
        "TIMESTAMPTZ '2001-01-01 00:00:00+00' + make_interval(mins => g), "
        "TIMESTAMPTZ '2001-01-01 00:00:00+00' + make_interval(mins => g), 1 "
        "FROM generate_series(1, :n) g",
        n=n,
    )


def set_rate(client: TestClient, headers: dict[str, str], effective_from: str, rate: int) -> str:
    rate_id = new_id()
    r = client.post(
        RATES,
        json={"id": rate_id, "effective_from": effective_from, "rate_centisen_per_kwh": rate},
        headers=headers,
    )
    assert r.status_code == 201, r.text
    return rate_id


def live_row(client: TestClient, observed_at: dt.datetime, km: int | None) -> None:
    run_sql(
        client,
        "INSERT INTO live_reading (id, observed_at, received_at, odometer_km) "
        "VALUES (gen_random_uuid(), :t, :t, :km)",
        t=observed_at,
        km=km,
    )


def live_on(client: TestClient) -> list[int]:
    """Turns live readings on. The returned list gains an item for every call to the car."""
    calls: list[int] = []

    def source() -> dict[str, Any]:
        calls.append(1)
        return {}

    client.app.state.live_telemetry = ZeekrLiveTelemetryProvider(  # type: ignore[attr-defined]
        source, clock=lambda: 0.0, min_interval_s=300
    )
    return calls


def charging_expense(
    client: TestClient,
    headers: dict[str, str],
    date: str,
    wh: int | None,
    category: str = "charging",
) -> None:
    b: dict[str, Any] = {
        "id": new_id(),
        "date": date,
        "category": category,
        "amount_minor": 5000,
        "currency": "MYR",
    }
    if wh is not None:
        b["energy_wh"] = wh
    assert client.post(EXPENSES, json=b, headers=headers).status_code == 201


# --- AC-109: token and no-store -------------------------------------------------------------

ROUTES = [
    ("post", IMPORT),
    ("get", URL),
    ("get", SUMMARY),
    ("delete", f"{URL}/{uuid.uuid4()}"),
    ("delete", f"{URL}?confirm=delete_all"),
]


@pytest.mark.parametrize(("method", "path"), ROUTES)
@pytest.mark.parametrize("auth", [None, "Bearer wrong", "Basic abc"])
def test_ac109_every_route_needs_a_token(
    client: TestClient, method: str, path: str, auth: str | None
) -> None:
    seed(client, BASE)
    headers = {"Authorization": auth} if auth else {}
    kwargs: dict[str, Any] = {}
    if method == "post":
        kwargs["json"] = {"charger_label": "Home", "sessions": [sess(BASE + dt.timedelta(days=1))]}
    r = client.request(method, path, headers=headers, **kwargs)
    assert r.status_code == 401
    assert r.json()["error"]["code"] == "unauthenticated"
    assert r.headers["Cache-Control"] == "no-store"
    assert count(client) == 1  # nothing imported, nothing deleted


def test_ac109_every_response_is_no_store(client: TestClient, auth_headers: dict[str, str]) -> None:
    gone = str(uuid.uuid4())
    responses = [
        imp(client, auth_headers, [sess(BASE)]),  # 200
        imp(client, auth_headers, []),  # 400
        client.get(URL, headers=auth_headers),  # 200
        client.get(f"{URL}?limit=0", headers=auth_headers),  # 400
        client.get(SUMMARY, headers=auth_headers),  # 200
        client.delete(f"{URL}/{gone}", headers=auth_headers),  # 404
        client.delete(URL, headers=auth_headers),  # 400: no confirm
        client.delete(f"{URL}?confirm=delete_all", headers=auth_headers),  # 200
    ]
    assert [r.status_code for r in responses] == [200, 400, 200, 400, 200, 404, 400, 200]
    assert all(r.headers["Cache-Control"] == "no-store" for r in responses)
    seed(client, BASE)
    first = client.get(URL, headers=auth_headers).json()["items"][0]["id"]
    deleted = client.delete(f"{URL}/{first}", headers=auth_headers)
    assert deleted.status_code == 204
    assert deleted.headers["Cache-Control"] == "no-store"


def test_sessions_are_created_only_by_import_and_never_edited(
    client: TestClient, auth_headers: dict[str, str]
) -> None:
    seed(client, BASE)
    some = str(uuid.uuid4())
    for method, path in (
        ("post", URL),
        ("put", URL),
        ("get", f"{URL}/{some}"),
        ("patch", f"{URL}/{some}"),
        ("put", f"{URL}/{some}"),
        ("get", IMPORT),
        ("delete", IMPORT),
        ("post", SUMMARY),
    ):
        r = client.request(method, path, json={}, headers=auth_headers)
        assert r.status_code in (400, 405), (method, path)
        if r.status_code == 405:
            assert r.json()["error"]["code"] == "method_not_allowed"
    assert count(client) == 1


# --- AC-114: identity, replay, changed ------------------------------------------------------


def test_import_creates_sessions_and_lists_them(
    client: TestClient, auth_headers: dict[str, str]
) -> None:
    r = imp(client, auth_headers, [sess(BASE, 102, 12_345), sess(BASE + dt.timedelta(days=1))])
    assert r.status_code == 200
    assert r.json() == {"created": 2, "unchanged": 0, "changed": [], "without_odometer": 2}
    got = items(client, auth_headers)
    assert [g["started_at"] for g in got] == ["2026-11-04T02:00:00Z", "2026-11-03T02:00:00Z"]
    first = got[1]
    assert first["charger_label"] == "Home"
    assert first["ended_at"] == "2026-11-03T03:42:00Z"
    assert first["energy_wh"] == 12_345
    assert first["odometer_km_at_start"] is None
    assert first["created_at"].endswith("Z")
    uuid.UUID(first["id"])


def test_the_label_is_trimmed(client: TestClient, auth_headers: dict[str, str]) -> None:
    assert imp(client, auth_headers, [sess(BASE)], label="  Home  ").status_code == 200
    assert items(client, auth_headers)[0]["charger_label"] == "Home"
    again = imp(client, auth_headers, [sess(BASE)], label="Home")
    assert again.json()["unchanged"] == 1


def test_ac114_importing_the_same_file_again_creates_nothing(
    client: TestClient, auth_headers: dict[str, str]
) -> None:
    rows = [sess(BASE + dt.timedelta(days=d), wh=1000 + d) for d in range(5)]
    assert imp(client, auth_headers, rows).json()["created"] == 5
    before = run_sql(client, "SELECT id, created_at FROM charge_session ORDER BY id")
    again = imp(client, auth_headers, rows)
    assert again.status_code == 200
    assert again.json() == {"created": 0, "unchanged": 5, "changed": [], "without_odometer": 0}
    assert run_sql(client, "SELECT id, created_at FROM charge_session ORDER BY id") == before


@pytest.mark.parametrize(
    ("end_minutes", "wh", "stored_end", "stored_wh"),
    [(60, 20_000, "2026-11-03T03:00:00Z", 10_000), (90, 10_000, "2026-11-03T03:00:00Z", 10_000)],
)
def test_ac114_a_changed_session_is_reported_and_not_written(
    client: TestClient,
    auth_headers: dict[str, str],
    end_minutes: int,
    wh: int,
    stored_end: str,
    stored_wh: int,
) -> None:
    assert imp(client, auth_headers, [sess(BASE, 60, 10_000)]).status_code == 200
    r = imp(client, auth_headers, [sess(BASE, end_minutes, wh)])
    assert r.status_code == 200
    out = r.json()
    assert (out["created"], out["unchanged"], out["without_odometer"]) == (0, 0, 0)
    received_end = iso(BASE + dt.timedelta(minutes=end_minutes))
    assert out["changed"] == [
        {
            "started_at": "2026-11-03T02:00:00Z",
            "stored_ended_at": stored_end,
            "received_ended_at": received_end,
            "stored_energy_wh": stored_wh,
            "received_energy_wh": wh,
        }
    ]
    kept = items(client, auth_headers)
    assert [(k["ended_at"], k["energy_wh"]) for k in kept] == [(stored_end, stored_wh)]


def test_a_request_can_mix_new_unchanged_and_changed_sessions(
    client: TestClient, auth_headers: dict[str, str]
) -> None:
    day = dt.timedelta(days=1)
    imp(client, auth_headers, [sess(BASE), sess(BASE + day)])
    r = imp(client, auth_headers, [sess(BASE), sess(BASE + day, wh=1), sess(BASE + 2 * day)])
    out = r.json()
    assert (out["created"], out["unchanged"], len(out["changed"]), out["without_odometer"]) == (
        1,
        1,
        1,
        1,
    )
    assert count(client) == 3


def test_the_same_start_under_another_label_is_another_session(
    client: TestClient, auth_headers: dict[str, str]
) -> None:
    imp(client, auth_headers, [sess(BASE)], label="Home")
    r = imp(client, auth_headers, [sess(BASE)], label="Garage")
    assert r.json()["created"] == 1
    assert sorted(i["charger_label"] for i in items(client, auth_headers)) == ["Garage", "Home"]


def test_the_same_instant_written_another_way_is_the_same_session(
    client: TestClient, auth_headers: dict[str, str]
) -> None:
    imp(client, auth_headers, [sess(BASE)])
    row = sess(BASE)
    row["started_at"] = "2026-11-03T02:00:00.000Z"
    row["ended_at"] = "2026-11-03T03:00:00.000Z"
    assert imp(client, auth_headers, [row]).json()["unchanged"] == 1


# --- AC-115: batches, all or nothing --------------------------------------------------------


def test_ac115_a_full_batch_is_under_64_kib_and_accepted(
    client: TestClient, auth_headers: dict[str, str]
) -> None:
    rows = [sess(BASE + dt.timedelta(hours=3 * n), 102, 12_345) for n in range(200)]
    payload = {"charger_label": "x" * 40, "sessions": rows}
    assert len(json.dumps(payload).encode()) < 64 * 1024
    r = client.post(IMPORT, json=payload, headers=auth_headers)
    assert r.status_code == 200
    assert r.json()["created"] == 200


def test_ac115_two_batches_give_the_result_of_one(
    client: TestClient, auth_headers: dict[str, str]
) -> None:
    rows = [sess(BASE + dt.timedelta(days=n), wh=1000 + n) for n in range(6)]
    imp(client, auth_headers, rows[:3])
    imp(client, auth_headers, rows[3:])
    assert [i["energy_wh"] for i in items(client, auth_headers)] == [
        1005,
        1004,
        1003,
        1002,
        1001,
        1000,
    ]
    # A file run again after a failed batch completes with no duplicates.
    again = imp(client, auth_headers, rows)
    assert (again.json()["created"], again.json()["unchanged"]) == (0, 6)


@pytest.mark.parametrize(
    ("change", "field"),
    [
        ({"energy_wh": 0}, "sessions[2].energy_wh"),
        ({"energy_wh": 1_000_001}, "sessions[2].energy_wh"),
        ({"energy_wh": 12.0}, "sessions[2].energy_wh"),
        ({"energy_wh": "1000"}, "sessions[2].energy_wh"),
        ({"energy_wh": True}, "sessions[2].energy_wh"),
        ({"energy_wh": None}, "sessions[2].energy_wh"),
        ({"started_at": 1_762_135_200}, "sessions[2].started_at"),
        ({"started_at": None}, "sessions[2].started_at"),
        ({"started_at": "2026-11-03T02:00:00+00:00"}, "sessions[2].started_at"),
        ({"started_at": "2026-11-03T10:00:00+08:00"}, "sessions[2].started_at"),
        ({"started_at": "2026-11-03 02:00:00Z"}, "sessions[2].started_at"),
        ({"started_at": "2026-11-03T02:00Z"}, "sessions[2].started_at"),
        ({"started_at": "2026-11-03"}, "sessions[2].started_at"),
        ({"started_at": " 2026-11-03T02:00:00Z"}, "sessions[2].started_at"),
        ({"started_at": "2026-02-30T02:00:00Z"}, "sessions[2].started_at"),
        ({"started_at": "2026-11-03T25:00:00Z"}, "sessions[2].started_at"),
        (
            {"started_at": "1999-12-31T23:59:59Z", "ended_at": "2000-01-01T00:00:00Z"},
            "sessions[2].started_at",
        ),
        ({"ended_at": 1_762_138_800}, "sessions[2].ended_at"),
        ({"ended_at": "2026-11-03T01:59:59Z"}, "sessions[2].ended_at"),  # before the start
        ({"ended_at": "2099-01-01T00:00:00Z"}, "sessions[2].ended_at"),  # in the future
        ({"serial_number": "SN-TEST-1234"}, "sessions[2].serial_number"),
        ({"cost": "RM 3.70"}, "sessions[2].cost"),
        ({"duration": "1h42min"}, "sessions[2].duration"),
        ({"card": "x"}, "sessions[2].card"),
        ({"email": "owner@example.invalid"}, "sessions[2].email"),
    ],
)
def test_ac115_one_bad_row_saves_nothing_and_names_the_row_and_field(
    client: TestClient, auth_headers: dict[str, str], change: dict[str, Any], field: str
) -> None:
    rows = [sess(BASE + dt.timedelta(days=n)) for n in range(3)]
    rows[2].update(change)
    r = imp(client, auth_headers, rows)
    assert r.status_code == 400, r.text
    assert r.json()["error"]["code"] == "validation_error"
    assert fields(r)[0] == field
    assert count(client) == 0  # the two good rows before the bad one are not saved either


def test_every_bad_row_is_reported(client: TestClient, auth_headers: dict[str, str]) -> None:
    rows = [sess(BASE + dt.timedelta(days=n)) for n in range(4)]
    rows[1]["energy_wh"] = 0
    rows[3]["energy_wh"] = 1_000_001
    r = imp(client, auth_headers, rows)
    assert fields(r) == ["sessions[1].energy_wh", "sessions[3].energy_wh"]


def test_a_missing_row_key_is_named(client: TestClient, auth_headers: dict[str, str]) -> None:
    for missing in ("started_at", "ended_at", "energy_wh"):
        row = sess(BASE)
        del row[missing]
        assert fields(imp(client, auth_headers, [row])) == [f"sessions[0].{missing}"]


def test_the_second_session_with_the_same_start_is_the_error(
    client: TestClient, auth_headers: dict[str, str]
) -> None:
    other = sess(BASE + dt.timedelta(days=1))
    rows = [sess(BASE), other, sess(BASE, 30, 5), sess(BASE)]
    r = imp(client, auth_headers, rows)
    assert r.status_code == 400
    assert r.json()["error"]["code"] == "validation_error"
    assert fields(r) == ["sessions[2].started_at", "sessions[3].started_at"]
    assert count(client) == 0
    # The same instant spelled with a fraction is still the same start.
    dup = sess(BASE)
    dup["started_at"] = "2026-11-03T02:00:00.000Z"
    assert fields(imp(client, auth_headers, [sess(BASE), dup])) == ["sessions[1].started_at"]


@pytest.mark.parametrize(
    "extra", ["serial_number", "charger_serial", "serial", "cost", "duration", "email", "user"]
)
def test_ac116_an_unknown_top_level_key_is_400(
    client: TestClient, auth_headers: dict[str, str], extra: str
) -> None:
    payload = {"charger_label": "Home", "sessions": [sess(BASE)], extra: "SN-TEST-1234"}
    r = client.post(IMPORT, json=payload, headers=auth_headers)
    assert r.status_code == 400
    assert fields(r) == [extra]
    assert count(client) == 0


@pytest.mark.parametrize(
    ("label", "field"),
    [
        ("", "charger_label"),
        ("   ", "charger_label"),
        ("x" * 41, "charger_label"),
        ("Ho\x00me", "charger_label"),
        (5, "charger_label"),
        (None, "charger_label"),
    ],
)
def test_a_bad_charger_label_is_400(
    client: TestClient, auth_headers: dict[str, str], label: Any, field: str
) -> None:
    r = client.post(
        IMPORT, json={"charger_label": label, "sessions": [sess(BASE)]}, headers=auth_headers
    )
    assert r.status_code == 400
    assert fields(r) == [field]


def test_a_label_of_40_characters_and_the_row_bounds_are_accepted(
    client: TestClient, auth_headers: dict[str, str]
) -> None:
    rows = [
        {
            "started_at": "2000-01-01T00:00:00Z",
            "ended_at": "2000-01-01T00:00:00Z",
            "energy_wh": 1,
        },
        sess(BASE, 0, 1_000_000),
    ]
    r = imp(client, auth_headers, rows, label="x" * 40)
    assert r.status_code == 200
    assert r.json()["created"] == 2


@pytest.mark.parametrize(
    "payload",
    [
        {"charger_label": "Home", "sessions": []},
        {"charger_label": "Home"},
        {"sessions": [{"started_at": "2026-11-03T02:00:00Z"}]},
        {"charger_label": "Home", "sessions": {}},
        {"charger_label": "Home", "sessions": ["2026-11-03T02:00:00Z"]},
        [],
        "x",
    ],
)
def test_malformed_import_bodies_are_400(
    client: TestClient, auth_headers: dict[str, str], payload: Any
) -> None:
    r = client.post(IMPORT, json=payload, headers=auth_headers)
    assert r.status_code == 400
    assert r.json()["error"]["code"] == "validation_error"


def test_more_than_200_sessions_in_a_request_is_400(
    client: TestClient, auth_headers: dict[str, str]
) -> None:
    rows = [sess(BASE + dt.timedelta(hours=3 * n)) for n in range(201)]
    r = imp(client, auth_headers, rows)
    assert r.status_code == 400
    assert fields(r) == ["sessions"]
    assert count(client) == 0


def test_a_request_body_over_64_kib_is_400(
    client: TestClient, auth_headers: dict[str, str]
) -> None:
    r = imp(client, auth_headers, [sess(BASE)], label="x" * 70_000)
    assert r.status_code == 400
    assert r.json()["error"]["details"][0]["field"] == "body"


def test_ac116_a_time_up_to_5_minutes_after_the_clock_is_accepted_and_later_is_not(
    client: TestClient, auth_headers: dict[str, str], monkeypatch: pytest.MonkeyPatch
) -> None:
    fixed = utc(2026, 12, 17, 10, 0, 0)
    monkeypatch.setattr(schemas, "now_utc", lambda: fixed)
    at_limit = utc(2026, 12, 17, 10, 5, 0)
    assert imp(client, auth_headers, [sess(at_limit, 0)]).status_code == 200
    late = imp(client, auth_headers, [sess(fixed, 0), sess(at_limit + dt.timedelta(seconds=1), 0)])
    assert fields(late) == ["sessions[1].started_at", "sessions[1].ended_at"]
    ends_late = sess(fixed, 0)
    ends_late["ended_at"] = "2026-12-17T10:05:01Z"
    assert fields(imp(client, auth_headers, [ends_late])) == ["sessions[0].ended_at"]
    assert count(client) == 1


def test_a_time_10_minutes_ahead_of_the_real_clock_is_400(
    client: TestClient, auth_headers: dict[str, str]
) -> None:
    ahead = dt.datetime.now(dt.UTC) + dt.timedelta(minutes=10)
    r = imp(client, auth_headers, [sess(ahead, 0)])
    assert r.status_code == 400
    assert fields(r)[0] == "sessions[0].started_at"


# --- concurrency and the import lock --------------------------------------------------------


def test_two_simultaneous_identical_imports_create_each_session_once(
    client: TestClient, auth_headers: dict[str, str]
) -> None:
    rows = [sess(BASE + dt.timedelta(days=n)) for n in range(20)]
    results: list[dict[str, Any]] = []

    def go() -> None:
        r = imp(client, auth_headers, rows)
        assert r.status_code == 200, r.text
        results.append(r.json())

    threads = [threading.Thread(target=go) for _ in range(4)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert sum(r["created"] for r in results) == 20
    assert sum(r["unchanged"] for r in results) == 60
    assert count(client) == 20


def test_one_import_runs_at_a_time(client: TestClient, auth_headers: dict[str, str]) -> None:
    key = sessions_repo._IMPORT_LOCK_KEY
    outcome: list[int] = []
    with client.app.state.engine.connect() as holder:  # type: ignore[attr-defined]
        holder.execute(text("SELECT pg_advisory_lock(:k)"), {"k": key})
        try:
            t = threading.Thread(
                target=lambda: outcome.append(imp(client, auth_headers, [sess(BASE)]).status_code)
            )
            t.start()
            t.join(timeout=1.0)
            assert t.is_alive()  # waiting for the running import
            assert count(client) == 0
        finally:
            holder.execute(text("SELECT pg_advisory_unlock(:k)"), {"k": key})
            holder.commit()
    t.join(timeout=10)
    assert outcome == [200]
    assert count(client) == 1


def test_the_advisory_lock_keys_of_the_repositories_are_all_different() -> None:
    keys: list[int] = []
    for info in pkgutil.iter_modules(repositories.__path__):
        module = importlib.import_module(f"app.repositories.{info.name}")
        keys += [
            v for n, v in vars(module).items() if n.endswith("LOCK_KEY") and isinstance(v, int)
        ]
    assert sessions_repo._IMPORT_LOCK_KEY in keys
    assert len(keys) == len(set(keys))
    assert len(keys) >= 8  # reminders, expenses, warranty x2, advisory, tyres, sessions, rates


# --- AC-120 cap -----------------------------------------------------------------------------


def test_at_most_20000_sessions_in_total_existing_ones_do_not_count(
    client: TestClient, auth_headers: dict[str, str]
) -> None:
    assert MAX_CHARGE_SESSIONS == 20_000
    bulk_sessions(client, MAX_CHARGE_SESSIONS - 1)
    too_many = imp(client, auth_headers, [sess(BASE), sess(BASE + dt.timedelta(days=1))])
    assert too_many.status_code == 400
    assert too_many.json()["error"]["code"] == "validation_error"
    assert fields(too_many) == ["body"]
    assert count(client) == MAX_CHARGE_SESSIONS - 1  # nothing from the request is saved
    assert imp(client, auth_headers, [sess(BASE)]).json()["created"] == 1
    assert count(client) == MAX_CHARGE_SESSIONS
    # At the cap: sessions already stored still import as unchanged or changed ...
    assert imp(client, auth_headers, [sess(BASE)]).json()["unchanged"] == 1
    assert len(imp(client, auth_headers, [sess(BASE, 30)]).json()["changed"]) == 1
    # ... but a new one is refused, even with stored ones in the same request.
    over = imp(client, auth_headers, [sess(BASE), sess(BASE + dt.timedelta(days=1))])
    assert over.status_code == 400
    assert fields(over) == ["body"]
    assert count(client) == MAX_CHARGE_SESSIONS


# --- AC-117: the odometer anchor ------------------------------------------------------------

START = utc(2026, 11, 3, 13, 30)
HOUR = 3600


@pytest.mark.parametrize(
    ("minutes", "readings", "expected"),
    [
        pytest.param(15, [(0, 100)], 100, id="a reading at the start counts"),
        pytest.param(15, [(15 * 60, 200)], 200, id="a reading at the end counts"),
        pytest.param(
            15, [(5 * 60, 300), (10 * 60, 400)], 300, id="the earliest during the session"
        ),
        pytest.param(
            15, [(10 * 60, 400), (5 * 60, 300), (-60, 111)], 300, id="during beats a nearer one"
        ),
        pytest.param(180, [(150 * 60, 1400)], 1400, id="during is not limited to 2 hours"),
        pytest.param(15, [(5 * 60, None), (-30 * 60, 500)], 500, id="a reading without odometer"),
        pytest.param(15, [(5 * 60, 0)], 0, id="an odometer of 0 is a reading"),
        pytest.param(15, [(-30 * 60, 500), (60 * 60, 600)], 500, id="nearest is before"),
        pytest.param(15, [(-60 * 60, 700), (30 * 60, 800)], 800, id="nearest is after the end"),
        pytest.param(15, [(-60 * 60, 900), (60 * 60, 950)], 900, id="a tie takes the earlier"),
        pytest.param(15, [(-2 * HOUR, 1000)], 1000, id="exactly 2 hours before counts"),
        pytest.param(15, [(2 * HOUR, 1100)], 1100, id="exactly 2 hours after counts"),
        pytest.param(15, [(-2 * HOUR - 1, 1200)], None, id="2 hours and 1 second before is out"),
        pytest.param(15, [(2 * HOUR + 1, 1300)], None, id="2 hours and 1 second after is out"),
        pytest.param(15, [(-2 * HOUR - 1, 1200), (2 * HOUR + 1, 1300)], None, id="both out"),
        pytest.param(60, [(-50 * 60, 500), (80 * 60, 600)], 500, id="nearest to the start"),
        pytest.param(15, [(5 * 60, None)], None, id="the only reading has no odometer"),
        pytest.param(15, [], None, id="no readings"),
    ],
)
def test_ac117_odometer_anchor_rules(
    client: TestClient,
    auth_headers: dict[str, str],
    minutes: int,
    readings: list[tuple[int, int | None]],
    expected: int | None,
) -> None:
    live_on(client)
    for offset, km in readings:
        live_row(client, START + dt.timedelta(seconds=offset), km)
    r = imp(client, auth_headers, [sess(START, minutes)])
    assert r.status_code == 200
    assert items(client, auth_headers)[0]["odometer_km_at_start"] == expected
    assert r.json()["without_odometer"] == (1 if expected is None else 0)


def test_ac117_with_live_readings_off_the_odometer_is_null(
    client: TestClient, auth_headers: dict[str, str]
) -> None:
    assert client.app.state.live_telemetry is None  # type: ignore[attr-defined]
    live_row(client, START + dt.timedelta(minutes=5), 123)
    r = imp(client, auth_headers, [sess(START, 15)])
    assert r.json()["without_odometer"] == 1
    assert items(client, auth_headers)[0]["odometer_km_at_start"] is None


def test_ac117_the_import_never_calls_the_car(
    client: TestClient, auth_headers: dict[str, str]
) -> None:
    calls = live_on(client)
    live_row(client, START, 123)
    assert imp(client, auth_headers, [sess(START, 15)]).status_code == 200
    assert imp(client, auth_headers, [sess(START, 15)]).status_code == 200
    client.get(URL, headers=auth_headers)
    client.get(SUMMARY, headers=auth_headers)
    assert calls == []


def test_ac117_the_odometer_is_taken_at_import_and_without_odometer_counts_created_only(
    client: TestClient, auth_headers: dict[str, str]
) -> None:
    live_on(client)
    live_row(client, START, 321)
    second = START + dt.timedelta(days=1)
    first_run = imp(client, auth_headers, [sess(START, 15), sess(second, 15)])
    assert first_run.json()["without_odometer"] == 1
    live_row(client, second, 654)  # a reading stored after the import changes nothing
    again = imp(client, auth_headers, [sess(START, 15), sess(second, 15)])
    assert (again.json()["created"], again.json()["unchanged"]) == (0, 2)
    assert again.json()["without_odometer"] == 0
    got = {i["started_at"]: i["odometer_km_at_start"] for i in items(client, auth_headers)}
    assert got == {iso(START): 321, iso(second): None}


# --- AC-118: Kuala Lumpur months, list order and paging -------------------------------------


def test_ac118_a_session_just_after_kuala_lumpur_midnight_belongs_to_the_next_month(
    client: TestClient, auth_headers: dict[str, str], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(schemas, "now_utc", lambda: utc(2027, 2, 1))  # after both sessions
    january = utc(2026, 12, 31, 16, 30, 0)  # 00:30 on 1 January in Kuala Lumpur
    december = utc(2026, 12, 31, 15, 59, 59)  # 23:59:59 on 31 December
    imp(client, auth_headers, [sess(january, 30), sess(december, 1)])
    assert [i["started_at"] for i in items(client, auth_headers, "&month=2027-01")] == [
        "2026-12-31T16:30:00Z"
    ]
    assert [i["started_at"] for i in items(client, auth_headers, "&month=2026-12")] == [
        "2026-12-31T15:59:59Z"
    ]
    assert [m["month"] for m in months(client, auth_headers)] == ["2027-01", "2026-12"]
    assert [m["sessions"] for m in months(client, auth_headers)] == [1, 1]
    assert months(client, auth_headers, "?from_month=2027-01")[0]["month"] == "2027-01"
    assert [m["month"] for m in months(client, auth_headers, "?to_month=2026-12")] == ["2026-12"]


def test_the_list_is_newest_first_by_start_then_id(
    client: TestClient, auth_headers: dict[str, str]
) -> None:
    low, high = "00000000-0000-4000-8000-000000000001", "00000000-0000-4000-8000-000000000002"
    seed(client, BASE, session_id=low, label="A")
    seed(client, BASE, session_id=high, label="B")
    seed(client, BASE + dt.timedelta(days=1))
    seed(client, BASE - dt.timedelta(days=1))
    got = items(client, auth_headers)
    assert [g["started_at"] for g in got] == [
        "2026-11-04T02:00:00Z",
        "2026-11-03T02:00:00Z",
        "2026-11-03T02:00:00Z",
        "2026-11-02T02:00:00Z",
    ]
    assert [g["id"] for g in got[1:3]] == [high, low]


def test_cursor_paging_walks_every_session_once_with_the_service_record_cursor(
    client: TestClient, auth_headers: dict[str, str]
) -> None:
    ids = [f"00000000-0000-4000-8000-00000000000{n}" for n in range(1, 4)]
    for n, session_id in enumerate(ids):
        seed(client, BASE, session_id=session_id, label=f"L{n}")  # three with one start time
    for n in range(1, 4):
        seed(client, BASE + dt.timedelta(days=n))
    seen: list[str] = []
    cursor: str | None = None
    pages = 0
    while True:
        query = f"?limit=2&cursor={cursor}" if cursor else "?limit=2"
        r = client.get(f"{URL}{query}", headers=auth_headers)
        assert r.status_code == 200
        body = r.json()
        assert set(body) == {"items", "next_cursor"}
        seen += [i["id"] for i in body["items"]]
        pages += 1
        cursor = body["next_cursor"]
        if cursor is None:
            break
        raw = json.loads(base64.urlsafe_b64decode(cursor + "=" * (-len(cursor) % 4)))
        assert set(raw) == {"d", "c", "i"}  # the cursor format of service records
        key = decode_cursor(cursor)
        last = body["items"][-1]
        assert key.id == uuid.UUID(last["id"])
        assert iso(key.created_at) == last["started_at"]
    assert pages == 3
    assert len(seen) == len(set(seen)) == 6
    assert seen[-3:] == [ids[2], ids[1], ids[0]]  # the ties end the list, higher id first


def test_cursor_paging_inside_a_month(client: TestClient, auth_headers: dict[str, str]) -> None:
    for n in range(5):
        seed(client, utc(2026, 11, 1 + n, 2))
    seed(client, utc(2026, 10, 15, 2))
    first = client.get(f"{URL}?limit=3&month=2026-11", headers=auth_headers).json()
    assert len(first["items"]) == 3
    second = client.get(
        f"{URL}?limit=3&month=2026-11&cursor={first['next_cursor']}", headers=auth_headers
    ).json()
    assert [i["started_at"] for i in second["items"]] == [
        "2026-11-02T02:00:00Z",
        "2026-11-01T02:00:00Z",
    ]
    assert second["next_cursor"] is None


def test_limit_defaults_to_50_and_100_is_the_most(
    client: TestClient, auth_headers: dict[str, str]
) -> None:
    bulk_sessions(client, 101)
    default = client.get(URL, headers=auth_headers).json()
    assert (len(default["items"]), default["next_cursor"] is not None) == (50, True)
    most = client.get(f"{URL}?limit=100", headers=auth_headers).json()
    assert (len(most["items"]), most["next_cursor"] is not None) == (100, True)
    assert len(client.get(f"{URL}?limit=1", headers=auth_headers).json()["items"]) == 1


@pytest.mark.parametrize("limit", ["0", "101", "-1", "abc", "1.0", "", " 5", "+5", "1e1", "0x5"])
def test_a_bad_limit_is_400(client: TestClient, auth_headers: dict[str, str], limit: str) -> None:
    r = client.get(f"{URL}?limit={limit}", headers=auth_headers)
    assert r.status_code == 400
    assert fields(r) == ["limit"]


@pytest.mark.parametrize("cursor", ["!!!", "e30", "bm90IGpzb24", "x" * 600])
def test_a_bad_cursor_is_400(client: TestClient, auth_headers: dict[str, str], cursor: str) -> None:
    r = client.get(f"{URL}?cursor={cursor}", headers=auth_headers)
    assert r.status_code == 400
    assert fields(r) == ["cursor"]


@pytest.mark.parametrize(
    "month",
    ["2026-13", "2026-00", "2026-1", "202612", "2026-12-01", "abc", " 2026-12", "2026-12 ", ""],
)
def test_a_malformed_month_is_400_everywhere(
    client: TestClient, auth_headers: dict[str, str], month: str
) -> None:
    assert fields(client.get(f"{URL}?month={month}", headers=auth_headers)) == ["month"]
    assert fields(client.get(f"{SUMMARY}?from_month={month}", headers=auth_headers)) == [
        "from_month"
    ]
    assert fields(client.get(f"{SUMMARY}?to_month={month}", headers=auth_headers)) == ["to_month"]


def test_months_outside_2000_01_to_2200_12_are_refused(
    client: TestClient, auth_headers: dict[str, str]
) -> None:
    for month in ("1999-12", "2201-01"):
        assert client.get(f"{URL}?month={month}", headers=auth_headers).status_code == 400
    for month in ("2000-01", "2200-12"):
        assert client.get(f"{URL}?month={month}", headers=auth_headers).json()["items"] == []


def test_from_month_after_to_month_is_400(client: TestClient, auth_headers: dict[str, str]) -> None:
    r = client.get(f"{SUMMARY}?from_month=2026-12&to_month=2026-11", headers=auth_headers)
    assert r.status_code == 400
    assert fields(r) == ["from_month"]
    assert (
        client.get(
            f"{SUMMARY}?from_month=2026-11&to_month=2026-11", headers=auth_headers
        ).status_code
        == 200
    )


# --- AC-119: rate and cost ------------------------------------------------------------------


def test_ac119_with_no_rate_the_rate_and_cost_are_null_and_the_month_is_uncosted(
    client: TestClient, auth_headers: dict[str, str]
) -> None:
    imp(client, auth_headers, [sess(BASE), sess(BASE + dt.timedelta(days=1))])
    for item in items(client, auth_headers):
        assert item["rate_centisen_per_kwh"] is None
        assert item["estimated_cost_minor"] is None
    november = months(client, auth_headers)[0]
    assert november["estimated_cost_minor"] is None
    assert november["uncosted_sessions"] == 2


@pytest.mark.parametrize(
    ("wh", "rate", "sen"),
    [(12_345, 3_000, 370), (10, 5_000, 1), (9, 5_000, 0), (1_000_000, 100_000, 1_000_000)],
)
def test_ac119_cost_vectors_on_every_read(
    client: TestClient, auth_headers: dict[str, str], wh: int, rate: int, sen: int
) -> None:
    set_rate(client, auth_headers, "2026-01-01", rate)
    imp(client, auth_headers, [sess(BASE, 60, wh)])
    item = items(client, auth_headers)[0]
    assert (item["rate_centisen_per_kwh"], item["estimated_cost_minor"]) == (rate, sen)
    november = months(client, auth_headers)[0]
    assert (november["estimated_cost_minor"], november["uncosted_sessions"]) == (sen, 0)
    assert november["energy_wh"] == wh


def test_ac119_the_rate_in_force_is_judged_on_the_kuala_lumpur_date_of_the_start(
    client: TestClient, auth_headers: dict[str, str]
) -> None:
    set_rate(client, auth_headers, "2026-11-01", 3_000)
    set_rate(client, auth_headers, "2026-12-17", 5_000)
    before_rates = utc(2026, 10, 31, 15, 59, 59)  # 31 October in Kuala Lumpur
    first_day = utc(2026, 10, 31, 16, 0, 0)  # 1 November 00:00: the first rate
    last_old = utc(2026, 12, 16, 15, 59, 59)  # 16 December 23:59:59: still the first rate
    first_new = utc(2026, 12, 16, 16, 0, 0)  # 17 December 00:00: the second rate
    imp(
        client,
        auth_headers,
        [sess(t, 1, 12_345) for t in (before_rates, first_day, last_old, first_new)],
    )
    got = {
        i["started_at"]: (i["rate_centisen_per_kwh"], i["estimated_cost_minor"])
        for i in items(client, auth_headers)
    }
    assert got == {
        iso(before_rates): (None, None),
        iso(first_day): (3_000, 370),
        iso(last_old): (3_000, 370),
        iso(first_new): (5_000, 617),
    }
    by_month = {m["month"]: m for m in months(client, auth_headers)}
    assert by_month["2026-12"]["estimated_cost_minor"] == 370 + 617
    assert by_month["2026-12"]["uncosted_sessions"] == 0
    assert by_month["2026-10"]["estimated_cost_minor"] is None
    assert by_month["2026-10"]["uncosted_sessions"] == 1
    assert by_month["2026-11"]["estimated_cost_minor"] == 370


def test_ac119_deleting_a_rate_changes_the_computed_costs(
    client: TestClient, auth_headers: dict[str, str]
) -> None:
    old = set_rate(client, auth_headers, "2026-11-01", 3_000)
    new = set_rate(client, auth_headers, "2026-11-20", 5_000)
    imp(client, auth_headers, [sess(utc(2026, 11, 25, 2), 60, 12_345)])
    assert items(client, auth_headers)[0]["estimated_cost_minor"] == 617
    assert client.delete(f"{RATES}/{new}", headers=auth_headers).status_code == 204
    assert items(client, auth_headers)[0]["estimated_cost_minor"] == 370
    assert months(client, auth_headers)[0]["estimated_cost_minor"] == 370
    assert client.delete(f"{RATES}/{old}", headers=auth_headers).status_code == 204
    item = items(client, auth_headers)[0]
    assert (item["rate_centisen_per_kwh"], item["estimated_cost_minor"]) == (None, None)
    assert months(client, auth_headers)[0]["estimated_cost_minor"] is None
    # Adding it back restores the cost: nothing was stored on the session.
    set_rate(client, auth_headers, "2026-11-01", 3_000)
    assert items(client, auth_headers)[0]["estimated_cost_minor"] == 370


def test_ac119_a_future_rate_does_not_reach_back(
    client: TestClient, auth_headers: dict[str, str]
) -> None:
    set_rate(client, auth_headers, "2027-01-01", 3_000)
    imp(client, auth_headers, [sess(BASE)])
    assert items(client, auth_headers)[0]["estimated_cost_minor"] is None


def test_ac119_the_month_cost_adds_the_rounded_session_costs(
    client: TestClient, auth_headers: dict[str, str]
) -> None:
    set_rate(client, auth_headers, "2026-01-01", 5_000)
    imp(client, auth_headers, [sess(BASE + dt.timedelta(days=d), 1, 10) for d in (0, 1)])
    # 10 Wh at 5,000 is half a sen: 1 sen each, 2 in all (20 Wh would be 1).
    assert months(client, auth_headers)[0]["estimated_cost_minor"] == 2


# --- AC-118, AC-120: the monthly summary and efficiency -------------------------------------


def test_the_summary_is_empty_without_sessions(
    client: TestClient, auth_headers: dict[str, str]
) -> None:
    assert client.get(SUMMARY, headers=auth_headers).json() == {"currency": "MYR", "months": []}


def test_ac118_the_summary_is_newest_first_omits_empty_months_and_sums_integer_wh(
    client: TestClient, auth_headers: dict[str, str]
) -> None:
    imp(
        client,
        auth_headers,
        [
            sess(utc(2026, 9, 5, 2), 60, 12_345),
            sess(utc(2026, 9, 9, 2), 60, 1),
            sess(utc(2026, 11, 7, 2), 60, 999_999),
        ],
    )
    got = months(client, auth_headers)
    assert [m["month"] for m in got] == ["2026-11", "2026-09"]  # none for October
    assert [(m["sessions"], m["energy_wh"]) for m in got] == [(1, 999_999), (2, 12_346)]
    assert set(got[0]) == {
        "month",
        "sessions",
        "energy_wh",
        "estimated_cost_minor",
        "uncosted_sessions",
        "efficiency",
    }
    assert all(type(m["energy_wh"]) is int for m in got)


def efficiency_of(
    client: TestClient, headers: dict[str, str], wh: int, km_a: int, km_b: int
) -> Any:
    seed(client, utc(2026, 10, 5, 2), wh=wh, km=km_a)
    seed(client, utc(2026, 11, 3, 2), wh=1_000, km=km_b)
    return months(client, headers)[-1]["efficiency"]


@pytest.mark.parametrize(
    ("wh", "km", "per_100"),
    [
        (420_000, 2_000, 21_000),
        (123_450, 610, 20_238),
        (82_002, 400, 20_501),
        (63_000, 300, 21_000),
    ],
)
def test_ac120_efficiency_vectors(
    client: TestClient, auth_headers: dict[str, str], wh: int, km: int, per_100: int
) -> None:
    e = efficiency_of(client, auth_headers, wh, 10_000, 10_000 + km)
    assert e == {
        "status": "ok",
        "wh_per_100_km": per_100,
        "distance_km": km,
        "energy_wh": wh,
        "coverage": {"charging_expenses": 0, "charging_expenses_energy_wh": 0},
    }


@pytest.mark.parametrize("wh", [1, 63_000, 1_000_000])
def test_ac120_below_300_km_is_not_enough_odometer_data_for_any_energy(
    client: TestClient, auth_headers: dict[str, str], wh: int
) -> None:
    assert efficiency_of(client, auth_headers, wh, 10_000, 10_299) == {
        "status": "not_enough_odometer_data",
        "wh_per_100_km": None,
        "distance_km": None,
        "energy_wh": None,
        "coverage": None,
    }


@pytest.mark.parametrize(
    ("km_a", "km_b"), [(None, 10_500), (10_000, None), (None, None), (10_500, 10_000)]
)
def test_ac120_both_odometers_are_needed_and_the_next_must_be_higher(
    client: TestClient, auth_headers: dict[str, str], km_a: int | None, km_b: int | None
) -> None:
    seed(client, utc(2026, 10, 5, 2), wh=60_000, km=km_a)
    seed(client, utc(2026, 11, 3, 2), wh=1_000, km=km_b)
    assert months(client, auth_headers)[1]["efficiency"]["status"] == "not_enough_odometer_data"


def test_ac120_the_current_unfinished_month_has_no_efficiency(
    client: TestClient, auth_headers: dict[str, str]
) -> None:
    seed(client, utc(2026, 11, 3, 2), wh=60_000, km=10_000)
    seed(client, utc(2026, 11, 20, 2), wh=60_000, km=12_000)
    only = months(client, auth_headers)
    assert [m["month"] for m in only] == ["2026-11"]
    assert only[0]["efficiency"]["status"] == "not_enough_odometer_data"


def test_ac120_a_month_is_measured_against_the_first_session_of_the_next_month_that_has_one(
    client: TestClient, auth_headers: dict[str, str]
) -> None:
    seed(client, utc(2026, 9, 5, 2), wh=30_000, km=10_000)
    seed(client, utc(2026, 9, 20, 2), wh=33_000, km=10_300)
    seed(client, utc(2026, 11, 7, 2), wh=5_000, km=10_500)  # nothing in October
    seed(client, utc(2026, 11, 9, 2), wh=5_000, km=10_550)
    got = {m["month"]: m for m in months(client, auth_headers)}
    assert sorted(got) == ["2026-09", "2026-11"]
    assert got["2026-09"]["efficiency"] == {
        "status": "ok",
        "wh_per_100_km": 12_600,  # 63,000 Wh over 500 km
        "distance_km": 500,
        "energy_wh": 63_000,  # September's two sessions, not November's
        "coverage": {"charging_expenses": 0, "charging_expenses_energy_wh": 0},
    }
    assert got["2026-11"]["efficiency"]["status"] == "not_enough_odometer_data"


def test_ac120_the_first_session_by_start_then_id_is_the_anchor(
    client: TestClient, auth_headers: dict[str, str]
) -> None:
    low, high = "00000000-0000-4000-8000-000000000001", "00000000-0000-4000-8000-000000000002"
    seed(client, utc(2026, 10, 5, 2), wh=30_000, km=99_999, label="B", session_id=high)
    seed(client, utc(2026, 10, 5, 2), wh=30_000, km=10_000, label="A", session_id=low)
    seed(client, utc(2026, 10, 9, 2), wh=30_000, km=11_000)  # later, so never the anchor
    seed(client, utc(2026, 11, 3, 2), wh=1, km=10_500)
    october = months(client, auth_headers)[1]
    assert october["sessions"] == 3
    assert october["efficiency"]["distance_km"] == 500
    assert october["efficiency"]["energy_wh"] == 90_000


def test_ac120_a_summary_range_still_measures_its_last_month_against_the_next_session(
    client: TestClient, auth_headers: dict[str, str]
) -> None:
    for month, km in ((9, 10_000), (10, 10_500), (11, 11_000), (12, 11_200)):
        seed(client, utc(2026, month, 5, 2), wh=63_000, km=km)
    only_october = months(client, auth_headers, "?from_month=2026-10&to_month=2026-10")
    assert [m["month"] for m in only_october] == ["2026-10"]
    assert only_october[0]["efficiency"]["status"] == "ok"
    assert only_october[0]["efficiency"]["distance_km"] == 500
    to_november = months(client, auth_headers, "?to_month=2026-11")
    assert [m["month"] for m in to_november] == ["2026-11", "2026-10", "2026-09"]
    assert to_november[0]["efficiency"]["status"] == "not_enough_odometer_data"  # 200 km
    from_november = months(client, auth_headers, "?from_month=2026-11")
    assert [m["month"] for m in from_november] == ["2026-12", "2026-11"]
    assert months(client, auth_headers, "?from_month=2027-01") == []
    assert months(client, auth_headers, "?to_month=2026-08") == []


def test_ac120_coverage_counts_charging_expenses_with_energy_by_kuala_lumpur_date(
    client: TestClient, auth_headers: dict[str, str]
) -> None:
    # A starts at 01:00 on 1 October in Kuala Lumpur (30 September UTC), B at 00:30 on 3 November.
    seed(client, utc(2026, 9, 30, 17, 0), wh=63_000, km=10_000)
    seed(client, utc(2026, 11, 2, 16, 30), wh=1_000, km=10_600)
    charging_expense(client, auth_headers, "2026-09-30", 99)  # before A's date
    charging_expense(client, auth_headers, "2026-10-01", 1_000)  # on A's date
    charging_expense(client, auth_headers, "2026-10-20", 2_000)
    charging_expense(client, auth_headers, "2026-11-02", 4_000)  # the day before B's date
    charging_expense(client, auth_headers, "2026-11-03", 77)  # on B's date: not before it
    charging_expense(client, auth_headers, "2026-10-10", None)  # no energy figure: not counted
    charging_expense(client, auth_headers, "2026-10-12", None, category="parking")
    october = months(client, auth_headers)[1]
    assert october["month"] == "2026-10"
    assert october["efficiency"]["coverage"] == {
        "charging_expenses": 3,
        "charging_expenses_energy_wh": 7_000,
    }
    # Reported, not added: the efficiency is of the recorded sessions alone.
    assert october["efficiency"]["energy_wh"] == 63_000
    assert october["efficiency"]["wh_per_100_km"] == 10_500


def test_ac120_there_is_no_coverage_when_the_figure_is_not_shown(
    client: TestClient, auth_headers: dict[str, str]
) -> None:
    seed(client, utc(2026, 10, 5, 2), wh=63_000, km=10_000)
    seed(client, utc(2026, 11, 3, 2), wh=1_000, km=10_100)
    charging_expense(client, auth_headers, "2026-10-20", 2_000)
    assert months(client, auth_headers)[1]["efficiency"]["coverage"] is None


# --- delete ---------------------------------------------------------------------------------


def test_delete_one_is_204_then_404(client: TestClient, auth_headers: dict[str, str]) -> None:
    imp(client, auth_headers, [sess(BASE), sess(BASE + dt.timedelta(days=1))])
    victim = items(client, auth_headers)[0]
    gone = client.delete(f"{URL}/{victim['id']}", headers=auth_headers)
    assert gone.status_code == 204
    assert gone.content == b""
    assert victim["id"] not in [i["id"] for i in items(client, auth_headers)]
    assert count(client) == 1
    again = client.delete(f"{URL}/{victim['id']}", headers=auth_headers)
    assert again.status_code == 404
    assert again.json()["error"]["code"] == "not_found"
    assert client.delete(f"{URL}/{uuid.uuid4()}", headers=auth_headers).status_code == 404


def test_a_deleted_session_can_be_imported_again(
    client: TestClient, auth_headers: dict[str, str]
) -> None:
    imp(client, auth_headers, [sess(BASE)])
    client.delete(f"{URL}/{items(client, auth_headers)[0]['id']}", headers=auth_headers)
    assert imp(client, auth_headers, [sess(BASE)]).json()["created"] == 1


def test_a_bad_uuid_in_the_path_is_400(client: TestClient, auth_headers: dict[str, str]) -> None:
    r = client.delete(f"{URL}/not-a-uuid", headers=auth_headers)
    assert r.status_code == 400
    assert r.json()["error"]["code"] == "validation_error"


@pytest.mark.parametrize(
    "query", ["", "?confirm=", "?confirm=yes", "?confirm=DELETE_ALL", "?confirm=delete_all,x"]
)
def test_delete_all_needs_the_confirmation(
    client: TestClient, auth_headers: dict[str, str], query: str
) -> None:
    seed(client, BASE)
    r = client.delete(f"{URL}{query}", headers=auth_headers)
    assert r.status_code == 400
    assert r.json()["error"]["code"] == "validation_error"
    assert fields(r) == ["confirm"]
    assert count(client) == 1


def test_delete_all_returns_the_count_and_keeps_the_rates(
    client: TestClient, auth_headers: dict[str, str]
) -> None:
    set_rate(client, auth_headers, "2026-01-01", 3_000)
    imp(client, auth_headers, [sess(BASE + dt.timedelta(days=n)) for n in range(3)])
    r = client.delete(f"{URL}?confirm=delete_all", headers=auth_headers)
    assert r.status_code == 200
    assert r.json() == {"deleted": 3}
    assert count(client) == 0
    assert client.delete(f"{URL}?confirm=delete_all", headers=auth_headers).json() == {"deleted": 0}
    assert len(client.get(RATES, headers=auth_headers).json()["items"]) == 1
    assert months(client, auth_headers) == []


# --- AC-116: nothing else is stored or returned ---------------------------------------------

ALLOWED_COLUMNS = {
    "id",
    "charger_label",
    "started_at",
    "ended_at",
    "energy_wh",
    "odometer_km_at_start",
    "created_at",
}


def _bad_names(names: set[str]) -> list[str]:
    """Field names that would carry a serial number, cost, duration, card, user or email. The
    computed `estimated_cost_minor` is the one cost the contract allows."""
    bad = []
    for n in sorted(names):
        if n == "estimated_cost_minor":
            continue
        if set(n.split("_")) & {"cost", "card", "user", "sn"} or any(
            word in n for word in ("serial", "duration", "email")
        ):
            bad.append(n)
    return bad


def test_ac116_the_tables_hold_only_the_contract_columns(client: TestClient) -> None:
    insp = inspect(client.app.state.engine)  # type: ignore[attr-defined]
    cols = {c["name"] for c in insp.get_columns("charge_session")}
    assert cols == ALLOWED_COLUMNS
    assert _bad_names(cols) == []
    rate_cols = {c["name"] for c in insp.get_columns("charging_rate")}
    assert rate_cols == {"id", "effective_from", "rate_centisen_per_kwh", "created_at"}
    assert _bad_names(rate_cols) == []


def test_ac116_no_schema_gains_a_serial_cost_duration_card_user_or_email_field() -> None:
    schema = build_schema()["components"]["schemas"]
    names = [n for n in schema if n.startswith(("ChargeSession", "ChargingRate"))]
    assert len(names) >= 12
    for name in names:
        props = set(schema[name].get("properties", {}))
        assert _bad_names(props) == [], name
    assert set(schema["ChargeSessionOut"]["properties"]) == ALLOWED_COLUMNS | {
        "rate_centisen_per_kwh",
        "estimated_cost_minor",
    }
    assert set(schema["ChargeSessionImportRow"]["properties"]) == {
        "started_at",
        "ended_at",
        "energy_wh",
    }
    assert set(schema["ChargeSessionImport"]["properties"]) == {"charger_label", "sessions"}
    # The check itself catches what it is for.
    assert _bad_names({"serial_number", "cost", "duration", "card_name", "user", "email"}) == [
        "card_name",
        "cost",
        "duration",
        "email",
        "serial_number",
        "user",
    ]


def test_ac116_no_response_carries_such_a_field(
    client: TestClient, auth_headers: dict[str, str]
) -> None:
    seed(client, utc(2026, 10, 5, 2), wh=63_000, km=10_000)
    seed(client, utc(2026, 11, 8, 2), wh=1_000, km=10_600)
    set_rate(client, auth_headers, "2026-01-01", 3_000)
    seen: set[str] = set()

    def walk(value: Any) -> None:
        if isinstance(value, dict):
            seen.update(value)
            for v in value.values():
                walk(v)
        elif isinstance(value, list):
            for v in value:
                walk(v)

    walk(imp(client, auth_headers, [sess(BASE)]).json())
    walk(imp(client, auth_headers, [sess(BASE, 5, 1)]).json())  # a changed one
    walk(client.get(URL, headers=auth_headers).json())
    walk(client.get(SUMMARY, headers=auth_headers).json())
    walk(client.get(RATES, headers=auth_headers).json())
    assert "estimated_cost_minor" in seen
    assert _bad_names(seen) == []


# --- AC-121 and AC-122: no expense, no model, no outside call, no session data in a log ----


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


def days_ago(n: int) -> str:
    return (today_kl() - dt.timedelta(days=n)).isoformat()


def drift_expenses(client: TestClient, headers: dict[str, str]) -> None:
    """Seven priced charges, the last one dearer: the charging-cost check has something to say."""
    for n in range(6):
        charging_expense(client, headers, days_ago(30 - n), 10_000)
    assert (
        client.post(
            EXPENSES,
            json={
                "id": new_id(),
                "date": days_ago(1),
                "category": "charging",
                "amount_minor": 6_000,
                "currency": "MYR",
                "energy_wh": 10_000,
            },
            headers=headers,
        ).status_code
        == 201
    )


def expense_rows(client: TestClient) -> list[Any]:
    return list(run_sql(client, "SELECT * FROM expense ORDER BY id"))


def test_ac121_import_rates_and_deletion_never_read_or_write_an_expense(
    client: TestClient, auth_headers: dict[str, str]
) -> None:
    charging_expense(client, auth_headers, "2026-11-01", 10_000)
    before = expense_rows(client)
    live_on(client)
    live_row(client, BASE, 100)
    with recorded_statements(client) as statements:
        rate = set_rate(client, auth_headers, "2026-01-01", 3_000)
        imp(client, auth_headers, [sess(BASE), sess(BASE + dt.timedelta(days=1))])
        imp(client, auth_headers, [sess(BASE, 5, 7)])  # a changed one
        imp(client, auth_headers, [sess(BASE, 5, 7), {"bad": 1}])  # a refused one
        client.get(URL, headers=auth_headers)
        client.get(f"{URL}?month=2026-11&limit=1", headers=auth_headers)
        client.delete(f"{URL}/{items(client, auth_headers)[0]['id']}", headers=auth_headers)
        client.delete(f"{RATES}/{rate}", headers=auth_headers)
        client.delete(f"{URL}?confirm=delete_all", headers=auth_headers)
    assert statements
    assert not [s for s in statements if re.search(r"\bexpense\b", s)]
    assert expense_rows(client) == before


def test_ac121_the_summary_only_reads_expenses_for_the_coverage_note(
    client: TestClient, auth_headers: dict[str, str]
) -> None:
    seed(client, utc(2026, 10, 5, 2), wh=63_000, km=10_000)
    seed(client, utc(2026, 11, 3, 2), wh=1_000, km=10_600)
    charging_expense(client, auth_headers, "2026-10-20", 2_000)
    before = expense_rows(client)
    with recorded_statements(client) as statements:
        client.get(SUMMARY, headers=auth_headers)
    touching = [s for s in statements if re.search(r"\bexpense\b", s)]
    assert len(touching) == 1
    assert touching[0].lstrip().upper().startswith("SELECT")
    assert expense_rows(client) == before


def test_ac121_the_advisory_charging_cost_check_gets_the_same_inputs_after_an_import(
    client: TestClient, auth_headers: dict[str, str], monkeypatch: pytest.MonkeyPatch
) -> None:
    drift_expenses(client, auth_headers)
    seen: list[list[advisory_checks.ChargeSample]] = []
    real = advisory_checks.check_charging_cost_drift

    def spy(samples: Any) -> Any:
        seen.append(list(samples))
        return real(samples)

    monkeypatch.setattr(advisory_checks, "check_charging_cost_drift", spy)
    checks = "/api/v1/advisory/checks"
    assert client.post(checks, headers=auth_headers).status_code == 200
    rate = set_rate(client, auth_headers, "2026-01-01", 3_000)
    imp(client, auth_headers, [sess(BASE + dt.timedelta(days=n), 60, 7_000 + n) for n in range(5)])
    assert client.post(checks, headers=auth_headers).status_code == 200
    client.delete(f"{RATES}/{rate}", headers=auth_headers)
    client.delete(f"{URL}?confirm=delete_all", headers=auth_headers)
    assert client.post(checks, headers=auth_headers).status_code == 200
    assert len(seen) == 3
    assert len(seen[0]) == 7
    assert seen[0] == seen[1] == seen[2]


def test_ac121_session_data_is_never_sent_to_the_model(
    client: TestClient, auth_headers: dict[str, str], database_url: str
) -> None:
    class RecordingModel:
        model_id = "test-model"

        def __init__(self) -> None:
            self.calls: list[tuple[str, dict[str, int | str]]] = []

        def explain(self, condition: str, inputs: dict[str, int | str]) -> ModelResult:
            self.calls.append((condition, dict(inputs)))
            return ModelResult(
                request_text=build_prompt(condition, inputs),
                response_text='{"explanation": "ok", "urgency": "low"}',
                input_tokens=1,
                output_tokens=1,
                outcome="ok",
                explanation=Explanation("ok", "low"),
            )

        def flush(self) -> bool:
            return True

    model = RecordingModel()
    client.app.state.settings = make_settings(database_url, advisory_model_enabled=True)  # type: ignore[attr-defined]
    client.app.state.reasoning_model = model  # type: ignore[attr-defined]
    drift_expenses(client, auth_headers)
    set_rate(client, auth_headers, "2026-01-01", 3_000)
    imp(client, auth_headers, [sess(BASE, 60, 98_765)], label="CANARY-LABEL")
    run = client.post("/api/v1/advisory/checks", headers=auth_headers)
    assert run.status_code == 200
    assert [c for c, _ in model.calls] == ["charging_cost_drift"]  # expenses alone fed the model
    calls = client.get("/api/v1/advisory/model-calls", headers=auth_headers).json()["items"]
    assert len(calls) == 1
    sent = calls[0]["request_text"] + json.dumps(model.calls)
    for session_data in ("CANARY-LABEL", "98765", iso(BASE), "2026-11-03"):
        assert session_data not in sent


@pytest.fixture
def no_outbound(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """Records, and refuses, every way this process could open a connection to somewhere else."""
    attempts: list[str] = []

    def refuse(name: str) -> Any:
        def _(*args: Any, **kwargs: Any) -> Any:
            attempts.append(name)
            raise AssertionError(f"outbound call: {name}")

        return _

    monkeypatch.setattr(socket.socket, "connect", refuse("socket.connect"))
    monkeypatch.setattr(socket.socket, "connect_ex", refuse("socket.connect_ex"))
    monkeypatch.setattr(socket, "create_connection", refuse("socket.create_connection"))
    monkeypatch.setattr(socket, "getaddrinfo", refuse("socket.getaddrinfo"))
    monkeypatch.setattr(urllib.request, "urlopen", refuse("urllib.request.urlopen"))
    monkeypatch.setattr(http.client.HTTPConnection, "connect", refuse("http.client.connect"))
    monkeypatch.setattr(httpx.HTTPTransport, "handle_request", refuse("httpx"))
    monkeypatch.setattr(httpx.AsyncHTTPTransport, "handle_async_request", refuse("httpx async"))
    return attempts


def test_ac122_the_api_makes_no_outside_request_for_any_of_these_calls(
    client: TestClient, auth_headers: dict[str, str], no_outbound: list[str]
) -> None:
    car_calls = live_on(client)
    live_row(client, BASE, 100)
    rate = set_rate(client, auth_headers, "2026-01-01", 3_000)
    assert (
        imp(client, auth_headers, [sess(BASE), sess(BASE + dt.timedelta(days=1))]).status_code
        == 200
    )
    assert imp(client, auth_headers, [sess(BASE, 5, 7)]).status_code == 200
    assert client.get(URL, headers=auth_headers).status_code == 200
    assert client.get(SUMMARY, headers=auth_headers).status_code == 200
    first = items(client, auth_headers)[0]["id"]
    assert client.delete(f"{URL}/{first}", headers=auth_headers).status_code == 204
    assert client.delete(f"{RATES}/{rate}", headers=auth_headers).status_code == 204
    assert client.delete(f"{URL}?confirm=delete_all", headers=auth_headers).status_code == 200
    assert no_outbound == []
    assert car_calls == []


def test_import_log_lines_carry_counts_only(
    client: TestClient, auth_headers: dict[str, str], caplog: pytest.LogCaptureFixture
) -> None:
    secret_label = "CANARY-LABEL-77"
    row = sess(utc(2026, 11, 3, 5, 6, 7), 61, 98_765)
    with caplog.at_level(logging.DEBUG):
        assert imp(client, auth_headers, [row], label=secret_label).status_code == 200
        assert (
            imp(
                client, auth_headers, [{**row, "energy_wh": 98_766}], label=secret_label
            ).status_code
            == 200
        )
        assert imp(client, auth_headers, [row, row], label=secret_label).status_code == 400
        assert (
            imp(
                client, auth_headers, [{**row, "serial_number": "SN-TEST-1234"}], label=secret_label
            ).status_code
            == 400
        )
        client.get(URL, headers=auth_headers)
        client.get(SUMMARY, headers=auth_headers)
    logged = "\n".join(r.getMessage() for r in caplog.records)
    assert "created=1 unchanged=0 changed=0 without_odometer=1" in logged
    assert "created=0 unchanged=0 changed=1 without_odometer=0" in logged
    for session_data in (
        secret_label,
        "98765",
        "98766",
        "2026-11-03",
        "05:06:07",
        "SN-TEST-1234",
    ):
        assert session_data not in logged
