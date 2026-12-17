"""Home charger sessions (FR-13 Phase A, AC-118 to AC-120): the pure arithmetic. No database, no
clock. The vectors are the contract's test-vector table."""

from __future__ import annotations

import datetime as dt
from typing import NamedTuple

import pytest

from app.services.charging_math import (
    MIN_EFFICIENCY_KM,
    RateTable,
    month_bounds,
    month_key,
    session_cost_minor,
    summarize_months,
    wh_per_100_km,
)


class Point(NamedTuple):
    started_at: dt.datetime
    energy_wh: int
    odometer_km_at_start: int | None


def utc(y: int, m: int, d: int, h: int = 0, mi: int = 0, s: int = 0) -> dt.datetime:
    return dt.datetime(y, m, d, h, mi, s, tzinfo=dt.UTC)


NO_RATES = RateTable([])


# --- cost -----------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("energy_wh", "rate", "sen"),
    [
        (12_345, 3_000, 370),  # 370.35
        (10, 5_000, 1),  # exactly half a sen rounds up
        (9, 5_000, 0),  # 0.45
        (1_000_000, 100_000, 1_000_000),  # the upper bounds
    ],
)
def test_cost_vectors(energy_wh: int, rate: int, sen: int) -> None:
    assert session_cost_minor(energy_wh, rate) == sen


@pytest.mark.parametrize(("energy_wh", "sen"), [(1, 1), (3, 2), (5, 3), (7, 4)])
def test_cost_half_always_rounds_up_never_to_even(energy_wh: int, sen: int) -> None:
    # At 50,000 each Wh is half a sen: the cost is a half or a whole sen (round() gives 0, 2, 2, 4).
    assert session_cost_minor(energy_wh, 50_000) == sen


def test_cost_is_an_integer() -> None:
    assert type(session_cost_minor(12_345, 3_000)) is int


# --- efficiency -----------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("energy_wh", "km", "expected"),
    [
        (420_000, 2_000, 21_000),
        (123_450, 610, 20_238),  # 20,237.7
        (82_002, 400, 20_501),  # exactly 20,500.5
        (1, 200, 1),  # 0.5
        (3, 200, 2),  # 1.5
        (5, 200, 3),  # 2.5: half up, not to even
    ],
)
def test_wh_per_100_km_rounds_half_up(energy_wh: int, km: int, expected: int) -> None:
    assert wh_per_100_km(energy_wh, km) == expected


def test_the_efficiency_minimum_is_300_km() -> None:
    assert MIN_EFFICIENCY_KM == 300


def _two_months(first_km: int | None, next_km: int | None, wh: int = 63_000) -> list[Point]:
    return [
        Point(utc(2026, 11, 3, 2), wh, first_km),
        Point(utc(2026, 12, 2, 2), 1_000, next_km),
    ]


def test_efficiency_at_exactly_300_km_is_ok() -> None:
    november = summarize_months(_two_months(10_000, 10_300), NO_RATES)[0]
    assert (november.wh_per_100_km, november.distance_km) == (21_000, 300)


@pytest.mark.parametrize("energy_wh", [1, 63_000, 1_000_000])
def test_efficiency_at_299_km_is_not_enough_for_any_energy(energy_wh: int) -> None:
    november = summarize_months(_two_months(10_000, 10_299, energy_wh), NO_RATES)[0]
    assert november.wh_per_100_km is None
    assert november.distance_km is None
    assert november.span_start is None


@pytest.mark.parametrize(("first_km", "next_km"), [(None, 10_500), (10_000, None), (None, None)])
def test_efficiency_needs_both_odometers(first_km: int | None, next_km: int | None) -> None:
    assert summarize_months(_two_months(first_km, next_km), NO_RATES)[0].wh_per_100_km is None


def test_efficiency_needs_the_next_odometer_to_be_later() -> None:
    assert summarize_months(_two_months(10_500, 10_000), NO_RATES)[0].wh_per_100_km is None


def test_the_last_month_has_no_next_session_so_no_efficiency() -> None:
    december = summarize_months(_two_months(10_000, 20_000), NO_RATES)[-1]
    assert december.month == "2026-12"
    assert december.wh_per_100_km is None


def test_efficiency_measures_up_to_the_first_session_of_the_next_month_with_one() -> None:
    # Nothing in October: September is measured against November's first session.
    points = [
        Point(utc(2026, 9, 5, 2), 30_000, 10_000),
        Point(utc(2026, 9, 20, 2), 33_000, 10_300),
        Point(utc(2026, 11, 7, 2), 1_000, 10_500),
    ]
    months = summarize_months(points, NO_RATES)
    assert [m.month for m in months] == ["2026-09", "2026-11"]
    september = months[0]
    assert september.energy_wh == 63_000  # both September sessions, not November's
    assert (september.distance_km, september.wh_per_100_km) == (500, 12_600)
    assert (september.span_start, september.span_end) == (dt.date(2026, 9, 5), dt.date(2026, 11, 7))


def test_the_first_session_of_a_month_anchors_it_not_a_later_one() -> None:
    points = [
        Point(utc(2026, 11, 3, 2), 10_000, 10_000),
        Point(utc(2026, 11, 9, 2), 10_000, 10_100),
        Point(utc(2026, 12, 2, 2), 1_000, 10_400),
    ]
    november = summarize_months(points, NO_RATES)[0]
    assert (november.sessions, november.energy_wh, november.distance_km) == (2, 20_000, 400)


# --- months and rates -----------------------------------------------------------------------


def test_a_month_is_the_kuala_lumpur_month_of_the_start() -> None:
    points = [
        Point(utc(2026, 12, 31, 15, 59, 59), 1, None),  # 23:59:59 on 31 December in Kuala Lumpur
        Point(utc(2026, 12, 31, 16, 0, 0), 1, None),  # midnight: January
        Point(utc(2026, 12, 31, 16, 30, 0), 1, None),
    ]
    assert [(m.month, m.sessions) for m in summarize_months(points, NO_RATES)] == [
        ("2026-12", 1),
        ("2027-01", 2),
    ]


def test_the_efficiency_span_uses_kuala_lumpur_dates() -> None:
    points = [
        Point(utc(2026, 10, 31, 17, 0), 63_000, 10_000),  # 1 November 01:00 in Kuala Lumpur
        Point(utc(2026, 11, 30, 16, 30), 1_000, 10_300),  # 1 December 00:30
    ]
    first = summarize_months(points, NO_RATES)[0]
    assert (first.month, first.span_start, first.span_end) == (
        "2026-11",
        dt.date(2026, 11, 1),
        dt.date(2026, 12, 1),
    )


def test_month_key_pads_the_month() -> None:
    assert month_key(dt.date(2026, 3, 9)) == "2026-03"


def test_month_bounds_are_kuala_lumpur_midnights_in_utc() -> None:
    assert month_bounds("2026-12") == (utc(2026, 11, 30, 16), utc(2026, 12, 31, 16))
    assert month_bounds("2027-01") == (utc(2026, 12, 31, 16), utc(2027, 1, 31, 16))
    assert month_bounds("2026-02") == (utc(2026, 1, 31, 16), utc(2026, 2, 28, 16))


def test_rate_in_force_is_the_latest_effective_date_on_or_before_the_day() -> None:
    table = RateTable([(dt.date(2026, 11, 1), 3_000), (dt.date(2026, 12, 17), 4_000)])
    assert table.rate_on(dt.date(2026, 10, 31)) is None
    assert table.rate_on(dt.date(2026, 11, 1)) == 3_000
    assert table.rate_on(dt.date(2026, 12, 16)) == 3_000
    assert table.rate_on(dt.date(2026, 12, 17)) == 4_000
    assert table.rate_on(dt.date(2030, 1, 1)) == 4_000
    assert RateTable([]).rate_on(dt.date(2026, 12, 17)) is None


def test_a_rate_change_on_a_date_boundary_splits_a_month_by_kuala_lumpur_date() -> None:
    table = RateTable([(dt.date(2026, 11, 1), 3_000), (dt.date(2026, 12, 17), 5_000)])
    points = [
        Point(utc(2026, 12, 16, 15, 59, 59), 12_345, None),  # still 16 December: 3,000
        Point(utc(2026, 12, 16, 16, 0, 0), 12_345, None),  # 17 December 00:00: 5,000
    ]
    december = summarize_months(points, table)[0]
    assert december.cost_minor == 370 + 617  # 12,345 Wh at 5,000 is 617.25
    assert december.uncosted_sessions == 0


def test_the_month_cost_is_the_sum_of_rounded_session_costs() -> None:
    table = RateTable([(dt.date(2026, 11, 1), 5_000)])
    points = [Point(utc(2026, 11, d, 2), 10, None) for d in (3, 4)]  # each 0.5 sen: 1 sen each
    assert summarize_months(points, table)[0].cost_minor == 2  # not round(1.0) = 1


def test_sessions_before_the_first_rate_are_uncosted_and_none_costed_means_null() -> None:
    table = RateTable([(dt.date(2026, 11, 10), 3_000)])
    points = [Point(utc(2026, 11, 3, 2), 10_000, None), Point(utc(2026, 11, 12, 2), 10_000, None)]
    mixed = summarize_months(points, table)[0]
    assert (mixed.cost_minor, mixed.uncosted_sessions) == (300, 1)
    none = summarize_months(points, NO_RATES)[0]
    assert (none.cost_minor, none.uncosted_sessions) == (None, 2)
