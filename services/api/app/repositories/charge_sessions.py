from __future__ import annotations

import datetime as dt
import uuid
from typing import Any, NamedTuple, cast

from sqlalchemy import CursorResult, delete, desc, func, insert, select, tuple_
from sqlalchemy.orm import Session

from app.models import ChargeSession, Expense
from app.repositories.service_records import HistoryKey

_IMPORT_LOCK_KEY = (
    726_007  # arbitrary app-level advisory lock id: one import at a time, and the cap
)


class StoredSession(NamedTuple):
    """What an import compares a received session with."""

    started_at: dt.datetime
    ended_at: dt.datetime
    energy_wh: int


class SessionPoint(NamedTuple):
    """What the monthly figures need of a session."""

    started_at: dt.datetime
    energy_wh: int
    odometer_km_at_start: int | None


class ChargeSessionRepository:
    def __init__(self, session: Session) -> None:
        self._session = session

    # --- import: one transaction from the lock to commit() ----------------------------------

    def lock_import(self) -> None:
        """Serialise imports for the rest of this transaction."""
        self._session.execute(select(func.pg_advisory_xact_lock(_IMPORT_LOCK_KEY)))

    def count(self) -> int:
        """All sessions. Keeps the transaction (and the import lock) open."""
        return int(
            self._session.execute(select(func.count()).select_from(ChargeSession)).scalar_one()
        )

    def stored_by_start(
        self, charger_label: str, starts: list[dt.datetime]
    ) -> dict[dt.datetime, StoredSession]:
        """The stored sessions of one charger label with one of these start times. Keeps the
        transaction open."""
        rows = self._session.execute(
            select(ChargeSession.started_at, ChargeSession.ended_at, ChargeSession.energy_wh).where(
                ChargeSession.charger_label == charger_label, ChargeSession.started_at.in_(starts)
            )
        )
        return {s: StoredSession(s, e, wh) for s, e, wh in rows}

    def insert_many(self, values: list[dict[str, Any]]) -> None:
        """Part of the import transaction; the caller commits."""
        self._session.execute(insert(ChargeSession).values(values))

    def commit(self) -> None:
        self._session.commit()

    def rollback(self) -> None:
        self._session.rollback()

    # --- reads --------------------------------------------------------------------------------

    def list_page(
        self,
        limit: int,
        after: HistoryKey | None,
        bounds: tuple[dt.datetime, dt.datetime] | None,
    ) -> list[ChargeSession]:
        """Up to `limit` sessions strictly after `after` in newest-first order (`started_at`, then
        `id`). `after.created_at` holds the start time of the last session of the previous page.
        `bounds` is a half-open range of start times."""
        stmt = select(ChargeSession).order_by(
            desc(ChargeSession.started_at), desc(ChargeSession.id)
        )
        if bounds is not None:
            stmt = stmt.where(
                ChargeSession.started_at >= bounds[0], ChargeSession.started_at < bounds[1]
            )
        if after is not None:
            stmt = stmt.where(
                tuple_(ChargeSession.started_at, ChargeSession.id)
                < tuple_(after.created_at, after.id)
            )
        rows = list(self._session.scalars(stmt.limit(limit)))
        self._session.expunge_all()
        self._session.rollback()
        return rows

    def points(self, start: dt.datetime | None, end: dt.datetime | None) -> list[SessionPoint]:
        """The sessions that started from `start` (inclusive) to `end` (exclusive), oldest first.
        Either bound may be None."""
        stmt = select(
            ChargeSession.started_at, ChargeSession.energy_wh, ChargeSession.odometer_km_at_start
        ).order_by(ChargeSession.started_at, ChargeSession.id)
        if start is not None:
            stmt = stmt.where(ChargeSession.started_at >= start)
        if end is not None:
            stmt = stmt.where(ChargeSession.started_at < end)
        out = [SessionPoint(s, wh, km) for s, wh, km in self._session.execute(stmt)]
        self._session.rollback()
        return out

    def first_point_from(self, instant: dt.datetime) -> SessionPoint | None:
        """The first session that started at or after `instant`."""
        row = self._session.execute(
            select(
                ChargeSession.started_at,
                ChargeSession.energy_wh,
                ChargeSession.odometer_km_at_start,
            )
            .where(ChargeSession.started_at >= instant)
            .order_by(ChargeSession.started_at, ChargeSession.id)
            .limit(1)
        ).first()
        self._session.rollback()
        return None if row is None else SessionPoint(row[0], row[1], row[2])

    def charging_coverage(self, first_day: dt.date, next_day: dt.date) -> tuple[int, int]:
        """The count and the energy sum of the charging expenses with an energy figure dated on or
        after `first_day` and before `next_day`. The only read of an expense in this feature."""
        row = self._session.execute(
            select(func.count(), func.coalesce(func.sum(Expense.energy_wh), 0)).where(
                Expense.category == "charging",
                Expense.energy_wh.is_not(None),
                Expense.date >= first_day,
                Expense.date < next_day,
            )
        ).one()
        self._session.rollback()
        return int(row[0]), int(row[1])

    # --- delete -------------------------------------------------------------------------------

    def delete(self, session_id: uuid.UUID) -> bool:
        result = self._session.execute(
            delete(ChargeSession).where(ChargeSession.id == session_id).returning(ChargeSession.id)
        )
        deleted = result.first() is not None
        self._session.commit()
        return deleted

    def delete_all(self) -> int:
        result = cast("CursorResult[Any]", self._session.execute(delete(ChargeSession)))
        self._session.commit()
        return int(result.rowcount)
