"""Home charger sessions (FR-13 Phase A): import, list, monthly figures and delete.

Sessions are created only by import, and nothing here creates, changes or reads an expense except
the coverage note of an efficiency figure. The import never calls the car: the odometer comes from
a stored live reading. Cost and efficiency are computed on every read, in integers.
"""

from __future__ import annotations

import datetime as dt
import logging
import uuid

from app.errors import FieldIssue, InvalidInput, NotFound
from app.models import ChargeSession
from app.repositories.charge_sessions import ChargeSessionRepository, SessionPoint
from app.repositories.charging_rates import ChargingRateRepository
from app.repositories.live_readings import LiveReadingRepository
from app.repositories.service_records import HistoryKey
from app.schemas import (
    MAX_CHARGE_SESSIONS,
    ChargeSessionChanged,
    ChargeSessionCoverage,
    ChargeSessionDeleted,
    ChargeSessionEfficiency,
    ChargeSessionImport,
    ChargeSessionImportResult,
    ChargeSessionMonth,
    ChargeSessionOut,
    ChargeSessionPage,
    ChargeSessionSummary,
)
from app.services.charging_math import (
    ODOMETER_WINDOW,
    MonthFigures,
    RateTable,
    kl_date,
    month_bounds,
    session_cost_minor,
    summarize_months,
)
from app.services.service_records import decode_cursor, encode_cursor

log = logging.getLogger("app.charge_sessions")


def _duplicate_starts(data: ChargeSessionImport) -> list[FieldIssue]:
    """A start time may appear once in a request; each later one is the error."""
    first_seen: dict[dt.datetime, int] = {}
    issues: list[FieldIssue] = []
    for index, row in enumerate(data.sessions):
        earlier = first_seen.setdefault(row.started_at, index)
        if earlier != index:
            issues.append(
                FieldIssue(
                    f"sessions[{index}].started_at",
                    f"is the same start time as sessions[{earlier}]",
                )
            )
    return issues


def _month_out(figures: MonthFigures, coverage: tuple[int, int] | None) -> ChargeSessionMonth:
    if figures.wh_per_100_km is None or coverage is None:
        efficiency = ChargeSessionEfficiency(
            status="not_enough_odometer_data",
            wh_per_100_km=None,
            distance_km=None,
            energy_wh=None,
            coverage=None,
        )
    else:
        efficiency = ChargeSessionEfficiency(
            status="ok",
            wh_per_100_km=figures.wh_per_100_km,
            distance_km=figures.distance_km,
            energy_wh=figures.energy_wh,
            coverage=ChargeSessionCoverage(
                charging_expenses=coverage[0], charging_expenses_energy_wh=coverage[1]
            ),
        )
    return ChargeSessionMonth(
        month=figures.month,
        sessions=figures.sessions,
        energy_wh=figures.energy_wh,
        estimated_cost_minor=figures.cost_minor,
        uncosted_sessions=figures.uncosted_sessions,
        efficiency=efficiency,
    )


class ChargeSessionService:
    def __init__(
        self,
        repo: ChargeSessionRepository,
        rates: ChargingRateRepository,
        live: LiveReadingRepository | None,
    ) -> None:
        self._repo = repo
        self._rates = rates
        self._live = live

    def import_sessions(self, data: ChargeSessionImport) -> ChargeSessionImportResult:
        """All or nothing. A session is identified by charger label and start time: a new one is
        created, an identical one is unchanged, and one with other values is reported and kept as
        stored. One import runs at a time."""
        issues = _duplicate_starts(data)
        if issues:
            raise InvalidInput("Request failed validation.", issues)
        label = data.charger_label
        try:
            self._repo.lock_import()
            stored = self._repo.stored_by_start(label, [row.started_at for row in data.sessions])
            unchanged = 0
            changed: list[ChargeSessionChanged] = []
            values: list[dict[str, object]] = []
            for row in data.sessions:
                current = stored.get(row.started_at)
                if current is None:
                    values.append(
                        {
                            "id": uuid.uuid4(),
                            "charger_label": label,
                            "started_at": row.started_at,
                            "ended_at": row.ended_at,
                            "energy_wh": row.energy_wh,
                            "odometer_km_at_start": self._odometer(row.started_at, row.ended_at),
                        }
                    )
                elif current.ended_at == row.ended_at and current.energy_wh == row.energy_wh:
                    unchanged += 1
                else:
                    changed.append(
                        ChargeSessionChanged(
                            started_at=row.started_at,
                            stored_ended_at=current.ended_at,
                            received_ended_at=row.ended_at,
                            stored_energy_wh=current.energy_wh,
                            received_energy_wh=row.energy_wh,
                        )
                    )
            if values:
                if self._repo.count() + len(values) > MAX_CHARGE_SESSIONS:
                    raise InvalidInput(
                        "Request failed validation.",
                        [FieldIssue("body", f"at most {MAX_CHARGE_SESSIONS} sessions are allowed")],
                    )
                self._repo.insert_many(values)
            self._repo.commit()
        except Exception:
            self._repo.rollback()
            raise
        without_odometer = sum(1 for v in values if v["odometer_km_at_start"] is None)
        # Counts only: never the serial, the label or any session value.
        log.info(
            "charge session import: created=%d unchanged=%d changed=%d without_odometer=%d",
            len(values),
            unchanged,
            len(changed),
            without_odometer,
        )
        return ChargeSessionImportResult(
            created=len(values),
            unchanged=unchanged,
            changed=changed,
            without_odometer=without_odometer,
        )

    def _odometer(self, started_at: dt.datetime, ended_at: dt.datetime) -> int | None:
        if self._live is None:
            return None
        return self._live.odometer_anchor(started_at, ended_at, ODOMETER_WINDOW)

    def list(self, limit: int, cursor: str | None, month: str | None) -> ChargeSessionPage:
        after = decode_cursor(cursor) if cursor else None
        rows = self._repo.list_page(limit + 1, after, month_bounds(month) if month else None)
        page = rows[:limit]
        if not page:
            return ChargeSessionPage(items=[], next_cursor=None)
        table = RateTable(self._rates.table_rows())
        next_cursor = None
        if len(rows) > limit:
            last = page[-1]
            # The cursor format of service records, with the start time in the second slot.
            next_cursor = encode_cursor(
                HistoryKey(date=kl_date(last.started_at), created_at=last.started_at, id=last.id)
            )
        return ChargeSessionPage(items=[self._out(r, table) for r in page], next_cursor=next_cursor)

    @staticmethod
    def _out(row: ChargeSession, table: RateTable) -> ChargeSessionOut:
        rate = table.rate_on(kl_date(row.started_at))
        return ChargeSessionOut(
            id=row.id,
            charger_label=row.charger_label,
            started_at=row.started_at,
            ended_at=row.ended_at,
            energy_wh=row.energy_wh,
            odometer_km_at_start=row.odometer_km_at_start,
            rate_centisen_per_kwh=rate,
            estimated_cost_minor=None if rate is None else session_cost_minor(row.energy_wh, rate),
            created_at=row.created_at,
        )

    def summary(self, from_month: str | None, to_month: str | None) -> ChargeSessionSummary:
        if from_month is not None and to_month is not None and from_month > to_month:
            raise InvalidInput(
                "Request failed validation.",
                [FieldIssue("from_month", "must not be later than to_month")],
            )
        start = month_bounds(from_month)[0] if from_month else None
        end = month_bounds(to_month)[1] if to_month else None
        points: list[SessionPoint] = self._repo.points(start, end)
        if not points:
            return ChargeSessionSummary(currency="MYR", months=[])
        if end is not None:
            # The last month in range is measured against the first session after it.
            later = self._repo.first_point_from(end)
            if later is not None:
                points.append(later)
        figures = [
            f
            for f in summarize_months(points, RateTable(self._rates.table_rows()))
            if (from_month is None or f.month >= from_month)
            and (to_month is None or f.month <= to_month)
        ]
        months: list[ChargeSessionMonth] = []
        for f in reversed(figures):
            coverage = None
            if f.span_start is not None and f.span_end is not None:
                coverage = self._repo.charging_coverage(f.span_start, f.span_end)
            months.append(_month_out(f, coverage))
        return ChargeSessionSummary(currency="MYR", months=months)

    def delete(self, session_id: uuid.UUID) -> None:
        if not self._repo.delete(session_id):
            raise NotFound("Charge session not found.")

    def delete_all(self) -> ChargeSessionDeleted:
        return ChargeSessionDeleted(deleted=self._repo.delete_all())
