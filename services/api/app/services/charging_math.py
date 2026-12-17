"""Home charging arithmetic (FR-13). Integers only: no float anywhere, so a figure never depends on
rounding of a binary fraction. Dates and months are Asia/Kuala_Lumpur (UTC+8, no DST)."""

from __future__ import annotations

import bisect
import datetime as dt
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Protocol

from app.clock import KUALA_LUMPUR

# The rate is in hundredths of a sen per kWh: sen = Wh / 1000 * rate / 100.
RATE_DIVISOR = 100_000
# Efficiency needs at least this many km between the two anchoring sessions (owner, 2026-12-16).
MIN_EFFICIENCY_KM = 300
# A stored live reading this close to a session start can anchor its odometer (owner, 2026-12-16).
ODOMETER_WINDOW = dt.timedelta(hours=2)


class SessionFigures(Protocol):
    @property
    def started_at(self) -> dt.datetime: ...
    @property
    def energy_wh(self) -> int: ...
    @property
    def odometer_km_at_start(self) -> int | None: ...


def session_cost_minor(energy_wh: int, rate_centisen_per_kwh: int) -> int:
    """The estimated cost in sen, rounded half up: floor((Wh x rate + 50,000) / 100,000)."""
    return (energy_wh * rate_centisen_per_kwh + RATE_DIVISOR // 2) // RATE_DIVISOR


def wh_per_100_km(energy_wh: int, distance_km: int) -> int:
    """Wh per 100 km, rounded half up. `distance_km` must be above 0."""
    return (2 * energy_wh * 100 + distance_km) // (2 * distance_km)


def kl_date(instant: dt.datetime) -> dt.date:
    return instant.astimezone(KUALA_LUMPUR).date()


def month_key(day: dt.date) -> str:
    return f"{day.year:04d}-{day.month:02d}"


def month_bounds(month: str) -> tuple[dt.datetime, dt.datetime]:
    """The first instant of an Asia/Kuala_Lumpur month and of the next one, in UTC."""
    year, mon = int(month[:4]), int(month[5:7])
    start = dt.datetime(year, mon, 1, tzinfo=KUALA_LUMPUR)
    end = dt.datetime(year + (mon == 12), mon % 12 + 1, 1, tzinfo=KUALA_LUMPUR)
    return start.astimezone(dt.UTC), end.astimezone(dt.UTC)


class RateTable:
    """The rate history: a session uses the rate with the latest `effective_from` on or before the
    Kuala Lumpur date of its start."""

    def __init__(self, rows: Sequence[tuple[dt.date, int]]) -> None:
        """`rows` are (effective_from, rate_centisen_per_kwh), oldest first, one per date."""
        self._days = [d for d, _ in rows]
        self._rates = [r for _, r in rows]

    def rate_on(self, day: dt.date) -> int | None:
        i = bisect.bisect_right(self._days, day)
        return self._rates[i - 1] if i else None


@dataclass(frozen=True)
class MonthFigures:
    month: str
    sessions: int
    energy_wh: int
    cost_minor: int | None  # None when no session of the month has a rate
    uncosted_sessions: int
    # `ok` efficiency, or None for not_enough_odometer_data.
    wh_per_100_km: int | None
    distance_km: int | None
    # The Kuala Lumpur dates of the month's first session and of the first session of the next
    # later month; the span in which charging expenses are counted. Set when efficiency is ok.
    span_start: dt.date | None
    span_end: dt.date | None


def summarize_months(points: Sequence[SessionFigures], rates: RateTable) -> list[MonthFigures]:
    """Figures for every month that has a session, oldest first. `points` are ordered by start
    time (then id). The last month has no later session in `points`, so it has no efficiency."""
    out: list[MonthFigures] = []
    n = len(points)
    i = 0
    while i < n:
        first = points[i]
        first_day = kl_date(first.started_at)
        key = (first_day.year, first_day.month)
        energy = 0
        cost = 0
        costed = 0
        j = i
        while j < n:
            p = points[j]
            day = first_day if j == i else kl_date(p.started_at)
            if (day.year, day.month) != key:
                break
            energy += p.energy_wh
            rate = rates.rate_on(day)
            if rate is not None:
                cost += session_cost_minor(p.energy_wh, rate)
                costed += 1
            j += 1
        efficiency_wh: int | None = None
        distance: int | None = None
        span_start: dt.date | None = None
        span_end: dt.date | None = None
        if j < n:
            nxt = points[j]
            a_km, b_km = first.odometer_km_at_start, nxt.odometer_km_at_start
            if a_km is not None and b_km is not None and b_km - a_km >= MIN_EFFICIENCY_KM:
                distance = b_km - a_km
                efficiency_wh = wh_per_100_km(energy, distance)
                span_start, span_end = first_day, kl_date(nxt.started_at)
        out.append(
            MonthFigures(
                month=month_key(first_day),
                sessions=j - i,
                energy_wh=energy,
                cost_minor=cost if costed else None,
                uncosted_sessions=(j - i) - costed,
                wh_per_100_km=efficiency_wh,
                distance_km=distance,
                span_start=span_start,
                span_end=span_end,
            )
        )
        i = j
    return out
